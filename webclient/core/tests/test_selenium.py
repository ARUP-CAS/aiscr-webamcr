import atexit
import base64
import io
import json
import logging
import os
import os.path
import re
import shutil
import time
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from io import BytesIO
from typing import Optional
from unittest.util import safe_repr
from urllib.parse import urlparse

import pandas
import psycopg2
import requests
from cacheops import invalidate_all
from core.ident_cely import get_record_from_ident
from core.models import Soubor
from core.repository_connector import FedoraError, FedoraRepositoryConnector, FedoraTransaction
from core.tests.custom_server import WerkzeugServerThread
from core.tests.runner import USERS
from core.tests.selenium_distribuce import DistribuceSeleniumMixin
from django.conf import settings
from django.db import connection
from django.http import Http404
from django.test import LiveServerTestCase
from lxml import etree
from pdf2image import convert_from_bytes
from PIL import Image, ImageChops, ImageStat
from rdflib import XSD, Graph, Literal, URIRef
from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    InvalidSessionIdException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.webdriver import WebDriver as ChromeDriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver as RemoteWebDriver
from selenium.webdriver.support.ui import WebDriverWait
from uzivatel.models import User
from xml_generator.generator import DocumentGenerator
from xml_generator.models import ModelWithMetadata

from webclient.settings.base import get_secret

logger = logging.getLogger(__name__)

#: Implicitní čekání WebDriveru na element (v sekundách) při ``find_element``.
IMPLICIT_WAIT = 2

#: Interval dotazování (v sekundách) v čekacích smyčkách ``wait_for``.
POLL_INTERVAL = 0.1


class LocalResolver(etree.Resolver):
    """
    Resolver, který nahradí vzdálené XSD URL lokálním souborem.

    Hodí se, když libxml neumí stahovat přes HTTP a nechcete upravovat XSD.
    """

    def resolve(self, url, id, context):
        """
        Nahradí vzdálené XSD v URL lokálním souborem.

        :param url: Parametr ``url`` ovlivňuje větvení podmínek.
        :param id: Identifikátor zpracovávaného záznamu.
        :param context: Parametr ``context`` se předává do volání ``resolve_filename()``, vstupuje do návratové hodnoty.

            :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``resolve_filename()``, None.
        """
        if url == "http://www.w3.org/2001/03/xml.xsd":
            local_path = "xml_generator/definitions/xml.xsd"
            return self.resolve_filename(local_path, context)
        return None


class WaitForPageLoad:
    """Implementuje komponentu ``WaitForPageLoad`` v rámci aplikace."""

    def __init__(self, browser, wait_time=20):
        """
        Inicializuje instanci třídy.

        :param browser: Kolekce ``browser`` zpracovávaná touto funkcí.
        :param wait_time: Časový údaj ``wait_time`` použitý při filtrování nebo výpočtu.
        """
        self.browser = browser
        self.wait_time = wait_time

    def __enter__(self):
        """Připraví objekt pro použití v kontextovém manageru."""
        self.old_page = self.browser.find_element(By.TAG_NAME, "html")

    def page_has_loaded(self):
        """
        Ověří, že se stránka plně načetla kontrolou elementů.

        :param driver: Selenium WebDriver.
        :return: True pokud je stránka připravena.
        """
        new_page = self.browser.find_element(By.TAG_NAME, "html")
        return new_page.id != self.old_page.id

    def page_is_ready(self):
        """
        Ověří, zda jsou všechny asynchronní operace dokončeny.

        :param driver: Selenium WebDriver.
        :return: True pokud je stránka v klidu.
        """
        page_state = self.browser.execute_script("return document.readyState;")
        return page_state == "complete"

    def __exit__(self, *_):
        """
        Ukončí kontextový manager a provede úklid.

        :param _: Parametr ``_`` slouží jako vstup pro logiku funkce ``__exit__``.
        """
        self.wait_for(self.page_has_loaded)
        self.wait_for(self.page_is_ready)

    def wait_for(self, condition_function):
        """
        Provádí operaci wait for.

        :param condition_function: Filtrační vstup `condition_function` použitý při výběru záznamů.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        start_time = time.monotonic()
        while time.monotonic() < start_time + self.wait_time:
            if condition_function():
                return True
            else:
                time.sleep(POLL_INTERVAL)
        logger.error("SeleniumTest.WaitForPageLoad.timeout")


class PreparedDatabaseClone:
    """
    Klon databáze ze šablony, jehož další kopie se připravuje na pozadí.

    ``CREATE DATABASE ... WITH TEMPLATE`` trvá lokálně několik sekund (checkpoint a fsync),
    proto se během běhu testu vytváří ``<cíl>_next`` a setUp dalšího testu ji jen
    přejmenuje na cílovou databázi. Pokud připravená kopie není k dispozici (první test běhu
    nebo chyba na pozadí), klonuje se přímo do cílové databáze.
    """

    _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="selenium_db_clone")

    def __init__(self, connect_kwargs, target, template, create_options=""):
        """
        Inicializuje instanci třídy.

        :param connect_kwargs: Parametry ``psycopg2.connect()`` pro administrativní spojení
            (nesmí směřovat na cílovou ani šablonovou databázi).
        :param target: Název databáze, kterou používá testovaná aplikace.
        :param template: Název šablonové databáze, ze které se klonuje.
        :param create_options: Doplňující volby ``CREATE DATABASE`` (např. ``STRATEGY FILE_COPY``).
        """
        self.connect_kwargs = connect_kwargs
        self.target = target
        self.template = template
        self.next_name = f"{target}_next"
        self.create_options = create_options
        self._future = None
        atexit.register(self.close)

    def _connect(self):
        """
        Otevře administrativní spojení v režimu autocommit.

        :return: Spojení ``psycopg2``.
        """
        conn = psycopg2.connect(**self.connect_kwargs)
        conn.autocommit = True
        return conn

    @staticmethod
    def _terminate(cursor, db_name):
        """
        Ukončí ostatní sezení připojená k databázi ``db_name``.

        :param cursor: Kurzor administrativního spojení.
        :param db_name: Název databáze.
        """
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid();",
            (db_name,),
        )

    def _drop(self, cursor, db_name):
        """
        Smaže databázi ``db_name``; připojená sezení předtím ukončí.

        Aplikace (např. Fedora s connection poolem) se může mezi ukončením sezení a ``DROP``
        znovu připojit, proto se pokus až 10× opakuje. PostgreSQL 12 u Fedory ještě nezná
        ``DROP DATABASE ... WITH (FORCE)``.

        :param cursor: Kurzor administrativního spojení.
        :param db_name: Název mazané databáze.
        :raises psycopg2.errors.ObjectInUse: Pokud je databáze používána i po 10 pokusech.
        """
        last_err = None
        for attempt in range(1, 11):
            self._terminate(cursor, db_name)
            try:
                cursor.execute(f"DROP DATABASE IF EXISTS {db_name};")
                return
            except psycopg2.errors.ObjectInUse as err:
                last_err = err
                logger.warning(
                    "PreparedDatabaseClone: DROP DATABASE %s selhal (pokus %d/10): %s", db_name, attempt, err
                )
                time.sleep(0.1)
        raise last_err

    def _create(self, cursor, db_name):
        """
        Vytvoří databázi ``db_name`` jako kopii šablony.

        ``CREATE DATABASE ... WITH TEMPLATE`` selže, pokud je k šabloně kdokoli připojen. Sezení se
        proto ukončí a pokus se stejně jako u :func:`_drop` až 10× opakuje, kdyby se někdo mezitím
        znovu připojil.

        :param cursor: Kurzor administrativního spojení.
        :param db_name: Název nové databáze.
        :raises psycopg2.errors.ObjectInUse: Pokud je šablona používána i po 10 pokusech.
        """
        last_err = None
        for attempt in range(1, 11):
            self._terminate(cursor, self.template)
            try:
                cursor.execute(f"CREATE DATABASE {db_name} WITH TEMPLATE {self.template} {self.create_options};")
                return
            except psycopg2.errors.ObjectInUse as err:
                last_err = err
                logger.warning(
                    "PreparedDatabaseClone: CREATE DATABASE %s selhal (pokus %d/10): %s", db_name, attempt, err
                )
                time.sleep(0.1)
        raise last_err

    def _create_next(self):
        """Na pozadí znovu vytvoří připravenou kopii ``<cíl>_next``."""
        with closing(self._connect()) as conn, conn.cursor() as cursor:
            self._drop(cursor, self.next_name)
            self._create(cursor, self.next_name)

    def reset(self):
        """
        Nahradí cílovou databázi čistou kopií šablony a spustí přípravu další kopie.

        Čeká na dokončení přípravy z předchozího volání; pokud selhala nebo se připravenou kopii
        nepodaří přejmenovat na cílovou DB, klonuje přímo, aby cílová DB po smazání nezůstala chybět.
        """
        future, self._future = self._future, None
        prepared = False
        if future is not None:
            try:
                future.result()
                prepared = True
            except Exception as err:
                logger.warning("PreparedDatabaseClone: příprava %s selhala: %s", self.next_name, err)
        with closing(self._connect()) as conn, conn.cursor() as cursor:
            self._drop(cursor, self.target)
            if prepared:
                try:
                    cursor.execute(f"ALTER DATABASE {self.next_name} RENAME TO {self.target};")
                except psycopg2.Error as err:
                    logger.warning(
                        "PreparedDatabaseClone: přejmenování %s na %s selhalo, klonuji přímo: %s",
                        self.next_name,
                        self.target,
                        err,
                    )
                    prepared = False
            if not prepared:
                self._create(cursor, self.target)
        self._future = self._executor.submit(self._create_next)

    def close(self):
        """
        Po skončení běhu počká na rozpracovanou přípravu kopie a kopii ``<cíl>_next`` smaže.

        Registruje se přes ``atexit``; bez toho by na serveru zůstala připravená kopie (řádově GB).
        Chyby se jen zalogují, úklid nesmí shodit konec běhu testů.
        """
        future, self._future = self._future, None
        try:
            if future is not None:
                future.result()
            with closing(self._connect()) as conn, conn.cursor() as cursor:
                self._drop(cursor, self.next_name)
        except Exception as err:
            logger.warning("PreparedDatabaseClone: úklid %s selhal: %s", self.next_name, err)


# @unittest.skipIf(settings.SKIP_SELENIUM_TESTS, "Skipping Selenium tests")
# @override_settings(DEBUG=True)
class BaseSeleniumTestClass(DistribuceSeleniumMixin, LiveServerTestCase):
    # port = 8808
    """Implementuje komponentu ``BaseSeleniumTestClass`` v rámci aplikace."""
    host = "0.0.0.0"
    del settings.DATABASES["test_db"]
    databases = {"default", "urgent"}
    xmlschema = None
    IGNORED_BROWSER_ERRORS = [
        ("/projekt/stav/uzavrit/", 403),
        ("/projekt/stav/archivovat/", 403),
        ("/projekt/stav/navrhnout-ke-zruseni/", 403),
        ("/pas/stav/odeslat/", 403),
        ("/pas/stav/archivovat/", 403),
        ("/arch-z/stav/odeslat/", 403),
        ("/arch-z/stav/archivovat/", 403),
        ("/dokument/stav/odeslat/", 403),
        ("/dokument/stav/archivovat/", 403),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_CONNECTION_RESET"),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_CONNECTION_CLOSED"),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_HTTP2_PROTOCOL_ERROR"),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_FAILED"),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_SOCKET_NOT_CONNECTED"),
        ("/arcgis1/rest/services/ZTM/MapServer/tile/", "net::ERR_CONNECTION_ABORTED"),
        ("", "Framing 'https://www.google.com/' violates the following report-only Content Security Policy"),
    ]

    @classmethod
    def setUpClass(cls):
        """
        Provádí operaci setUpClass.

        :raises RuntimeError: Vyvolá se při splnění podmínky ``cls.server_thread.error``.
        """
        super().setUpClass()
        cls.server_thread.is_ready.wait()
        if cls.server_thread.error:
            raise RuntimeError(f"Chyba při spuštění serveru: {cls.server_thread.error}")

    @classmethod
    def tearDownClass(cls):
        """Provádí operaci tearDownClass."""
        cls.server_thread.terminate()
        super().tearDownClass()

    @classmethod
    def _create_server_thread(cls, connections_override):
        """
        Vytvoření vlastního serverového vlákna

        :param connections_override: Parametr ``connections_override`` slouží jako vstup pro logiku funkce ``_create_server_thread``.
        :return: Vrací výsledek volání ``WerkzeugServerThread()``.
        """
        return WerkzeugServerThread(host=cls.host, port=cls.port)

    @classmethod
    def _terminate_thread(cls):
        """
               Provádí operaci terminate thread.

        :return: Výstup funkce odpovídající implementované logice.
        """
        pass

    @classmethod
    def get_base_test_data(cls):
        """Vrací base test data."""
        pass

    def go_to_form(self):
        """Provádí operaci go to form."""
        pass

    def setUp(self):
        """Připraví databáze, Fedoru a prohlížeč testu.

        Před prvním krokem přípravy zaregistruje úklid, který při chybě setUp
        zapíše do tabulky výsledků řádek ERROR, protože tearDown se pak nespustí.
        """
        logger.debug("core.tests.test_selenium.BaseSeleniumTestClass.setup.start")
        self._teardown_started = False
        self.addCleanup(self._record_setup_error)
        # Pojistku voláme před paralelním blokem — clone_Fedora_database termuje fcrepo DB
        # connections, což může souběžné HEAD volání vrátit 500 místo očekávaného 404.
        self._assert_test_fedora()
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [
                executor.submit(self.reset_Fedora_ocfl),
                executor.submit(self.clone_Database),
                executor.submit(self.clone_Fedora_database),
            ]
            for future in futures:
                future.result()
        # Django connection je thread-local — connection.connect() v worker threadu nestačí,
        # main thread by jinak používal staré spojení na DROPnutou DB.
        connection.close()
        self._invalidate_Fedora_caches()

        # options = webdriver.FirefoxOptions()
        options = webdriver.ChromeOptions()
        options.set_capability("goog:loggingPrefs", {"browser": "ALL"})
        options.set_capability("acceptInsecureCerts", True)
        options.add_argument("--ignore-certificate-errors")
        options.add_argument("--allow-insecure-localhost")
        options.add_argument("--window-size=1760,1020")
        if settings.USE_REMOTE_WEB_BROWSER:
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-gpu")
            options.add_argument("--headless=new")
            # options.add_argument("--disable-dev-shm-usage")
            self.driver = webdriver.Remote(
                command_executor=f"http://{settings.SELENIMUM_ADDRESS}:{settings.SELENIUM_PORT}/wd/hub", options=options
            )
        else:
            # self.driver = webdriver.Firefox()
            self.driver = webdriver.Chrome(options=options)
        self.addCleanup(self._quit_driver)
        self.implicit_wait = IMPLICIT_WAIT
        self.driver.implicitly_wait(self.implicit_wait)
        self.wait_interval = 2
        self.driver.set_page_load_timeout(120)
        self.driver.set_script_timeout(30)
        logger.debug("core.tests.test_selenium.BaseSeleniumTestClass.setup.end")

    def get_container_content(self, container_path):
        """
        Vrací container content.

        :param container_path: Parametr ``container_path`` se předává do volání ``get()``.

            :return: Vrací proměnná ``members``.
        """
        headers = {}
        response = requests.get(container_path, auth=self.auth, headers=headers)
        members = []
        if response.status_code == 200:
            res = response.text.split("\n")
            for n in res:
                if "ldp:contains" in n:
                    start = n.find("<")
                    end = n.find(">", start)
                    if start != -1 and end != -1:
                        result = n[start + 1 : end]
                        members.append(result)
        return members

    # Přípona referenčního souboru podle Content-Type obsahu ve Fedoře (save/check_container_content).
    # application/ld+json mají paradata distribucí.
    FEDORA_CONTENT_EXTENSIONS = {
        "text/turtle": "nt",
        "application/xml": "xml",
        "image/jpeg": "jpg",
        "image/png": "png",
        "application/zip": "zip",
        "application/pdf": "pdf",
        "application/ld+json": "json",
    }
    FILE_UUID_REGEX = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")

    def _build_file_uuid_map(self, fedora_ids):
        """
        Sestaví mapování reálných UUID souborů na stabilní placeholdery použité při tvorbě
        názvu referenčního souboru.

        Pokud záznam (kontejner) obsahuje jediný soubor, placeholder je prázdný řetězec, aby se
        zachovaly názvy stávajících referenčních souborů. Pokud obsahuje souborů víc, jsou
        rozlišeny podle stabilního názvu souboru (``Soubor.nazev``) dohledaného v databázi podle
        reálného UUID, nikoli podle pořadí, ve kterém položky vrátí Fedora ``fcr:search``.

        :param fedora_ids: Seznam ``fedora_id`` položek vrácených z Fedora ``fcr:search``.
        :return: Slovník mapující reálné UUID na placeholder použitý v názvu referenčního souboru.
        """
        prefixes = {}
        for fedora_id in fedora_ids:
            filename = (
                str(fedora_id.split(f"/{settings.FEDORA_SERVER_NAME}/", 1)[1]).replace("/", "__").replace(":", "--")
            )
            if "__file__" not in filename:
                continue
            match = self.FILE_UUID_REGEX.search(filename)
            if not match:
                continue
            prefix = filename.split("__file__", 1)[0]
            uid = match.group(0)
            uids = prefixes.setdefault(prefix, [])
            if uid not in uids:
                uids.append(uid)

        uuid_map = {}
        for uids in prefixes.values():
            if len(uids) == 1:
                uuid_map[uids[0]] = ""
                continue
            used = set()
            for uid in uids:
                soubor = Soubor.objects.filter(path__endswith=f"/{uid}").first()
                placeholder = re.sub(r"[^A-Za-z0-9_.-]", "_", soubor.nazev) if soubor else uid
                if placeholder in used:
                    placeholder = f"{placeholder}-{uid}"
                used.add(placeholder)
                uuid_map[uid] = placeholder
        return uuid_map

    def _apply_file_uuid_map(self, filename, uuid_map):
        """
        Nahradí v názvu referenčního souboru reálné UUID souboru stabilním placeholderem.

        :param filename: Název sestavený z Fedora cesty (před nahrazením UUID).
        :param uuid_map: Mapování reálného UUID na placeholder, viz :func:`_build_file_uuid_map`.
        :return: Název s nahrazeným UUID.
        """
        if "__file__" in filename:
            filename = self.FILE_UUID_REGEX.sub(lambda m: uuid_map.get(m.group(0), ""), filename)
        return filename

    def save_container_content(self, container_path, path, uuid_map=None):
        """
        Uloží container content.

        :param container_path: Parametr ``container_path`` se předává do volání ``get()``, ``str()``, pracuje se s atributy ``split``.
        :param path: Parametr ``path`` se předává do volání ``open()``, ``xml_to_string_bez_ignorovanych_z_textu()``.
        :param uuid_map: Mapování reálného UUID souboru na stabilní placeholder, viz :func:`_build_file_uuid_map`.

            :return: Vrací proměnná ``members``.
        """
        headers = {}
        response = requests.get(container_path, auth=self.auth, headers=headers)
        members = []
        filename = (
            str(container_path.split(f"/{settings.FEDORA_SERVER_NAME}/", 1)[1]).replace("/", "__").replace(":", "--")
        )
        extension = self.FEDORA_CONTENT_EXTENSIONS[response.headers.get("Content-Type", "").split(";")[0].strip()]
        filename = self._apply_file_uuid_map(filename, uuid_map or {})
        if response.status_code == 200:
            f = open(f"{path}/{filename}.{extension}", "wb")
            if extension == "xml":
                xml = self.xml_to_string_bez_ignorovanych_z_textu(
                    response.content,
                    {
                        "amcr:datum_zmeny": "xs:dateTime",
                        "amcr:datum_registrace": "xs:dateTime",
                        "amcr:datum_zverejneni": "xs:date",
                    },
                    f"{path}/{filename}.{extension}",
                )
                f.write(xml)
            elif extension == "nt":
                rdf = self.uprav_rdf_pred_ulozenim(
                    response.content,
                    ignorovat_predikaty={
                        "fedora:created": "xs:dateTime",
                        "fedora:lastModified": "xs:dateTime",
                        "premis:hasMessageDigest": "urn:sha",
                        "premis:hasSize": "xsd:long",
                        "premis3:size": "xsd:nonNegativeInteger",
                    },
                )
                f.write(rdf)
            else:
                f.write(response.content)
            f.close()
        return members

    # Povolený RMS rozdíl pixelů (0-255, nejhorší kanál RGBA) při porovnání obrázků.
    # Jiná verze Pillow zmenšuje náhledy s jiným vyhlazením hran: náhled ikony ZIP z Pillow 13
    # se od náhledu z Pillow 12.3 liší o RMS 1,9, zatímco náhled jiné ikony o více než 100.
    PNG_RMS_TOLERANCE = 5.0

    def porovnej_png_obsah(self, bin1, bin2):
        """
        Porovná dva obrázky zadané jako binární řetězce.

        Obrázky musí mít stejnou velikost a jejich RMS rozdíl v žádném kanálu RGBA nesmí
        překročit ``PNG_RMS_TOLERANCE``. Drobné rozdíly ve vyhlazení, které vzniknou při
        zmenšení obrázku jinou verzí knihovny Pillow, tak test neshodí, ale jiný obsah ano.

        :param bin1: První binární vstup použitý při porovnání.
        :param bin2: Druhý binární vstup použitý při porovnání.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        try:
            img1 = Image.open(BytesIO(bin1)).convert("RGBA")
            img2 = Image.open(BytesIO(bin2)).convert("RGBA")
        except Exception:
            return False

        if img1.size != img2.size:
            logger.error("BaseSeleniumTestClass.porovnej_png_obsah.size", extra={"data": f"{img1.size} != {img2.size}"})
            return False

        rozdil = ImageChops.difference(img1, img2)
        if not rozdil.getbbox():
            return True
        rms = max(ImageStat.Stat(rozdil).rms)
        if rms > self.PNG_RMS_TOLERANCE:
            logger.error("BaseSeleniumTestClass.porovnej_png_obsah.rms", extra={"data": f"rms={rms:.2f}"})
            return False
        return True

    def porovnej_pdf_obsah(self, bin1, bin2):
        """
        Porovná dva PDF dokumenty zadané jako binární řetězce.

        Binární porovnání PDF selhává i u vizuálně totožného dokumentu, pokud se změní generátor
        PDF (např. verze knihovny), proto se každá stránka převede na obrázek a obrázky se porovnají
        stejně jako u PNG (viz :func:`porovnej_png_obsah`).

        :param bin1: První binární vstup použitý při porovnání.
        :param bin2: Druhý binární vstup použitý při porovnání.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        try:
            stranky1 = convert_from_bytes(bin1)
            stranky2 = convert_from_bytes(bin2)
        except Exception:
            # Selhání konverze (chybějící Poppler, nečitelné PDF) není rozdíl obsahu – zaloguj příčinu.
            logger.exception("BaseSeleniumTestClass.porovnej_pdf_obsah.convert_error")
            return False

        if len(stranky1) != len(stranky2):
            return False

        for stranka1, stranka2 in zip(stranky1, stranky2):
            buf1 = BytesIO()
            buf2 = BytesIO()
            stranka1.save(buf1, format="PNG")
            stranka2.save(buf2, format="PNG")
            if not self.porovnej_png_obsah(buf1.getvalue(), buf2.getvalue()):
                return False
        return True

    def check_container_content(self, container_path, path, uuid_map=None):
        """
        Stáhne obsah z URL kontejneru a porovná ho s referenčním souborem na disku.

        :param container_path: URL kontejneru (Fedora) ke stažení obsahu.
        :param path: Adresář s referenčními soubory pro porovnání.
        :param uuid_map: Mapování reálného UUID souboru na stabilní placeholder, viz :func:`_build_file_uuid_map`.
        :return: True pokud se obsah shoduje.
        """
        headers = {}
        response = requests.get(container_path, auth=self.auth, headers=headers)
        members = []
        filename = (
            str(container_path.split(f"/{settings.FEDORA_SERVER_NAME}/", 1)[1]).replace("/", "__").replace(":", "--")
        )
        extension = self.FEDORA_CONTENT_EXTENSIONS[response.headers.get("Content-Type", "").split(";")[0].strip()]
        filename = self._apply_file_uuid_map(filename, uuid_map or {})
        if response.status_code == 200:
            f = open(f"{path}/{filename}.{extension}", "rb")
            sample_file = f.read()
            f.close()
        if extension == "nt":
            assert self.porovnej_rdf_obsah(
                response.content,
                sample_file,
                ignorovat_predikaty={
                    "fedora:created": "xs:dateTime",
                    "fedora:lastModified": "xs:dateTime",
                    "premis:hasMessageDigest": "urn:sha",
                    "premis:hasSize": "xsd:long",
                    "premis3:size": "xsd:nonNegativeInteger",
                },
            )
        elif extension == "xml":
            assert self.porovnej_xml_bez_ignorovanych(
                sample_file,
                response.content,
                ignorovane_tagy={
                    "amcr:datum_zmeny": "xs:dateTime",
                    "amcr:datum_registrace": "xs:dateTime",
                    "amcr:datum_zverejneni": "xs:date",
                },
                filename=f"{path}/{filename}.{extension}",
            )
        elif extension == "png":
            assert self.porovnej_png_obsah(sample_file, response.content)
        elif extension == "pdf":
            res = self.porovnej_pdf_obsah(sample_file, response.content)
            if res is False:
                logger.error(
                    "BaseSeleniumTestClass.fedora_error.check_container_content.pdf",
                    extra={"data": filename},
                )
            assert res
        else:
            res = sample_file == response.content
            if res is False:
                logger.error(
                    "BaseSeleniumTestClass.fedora_error.check_container_content.file",
                    extra={"data": filename},
                )

            assert res

        return members

    api_url = f"{settings.FEDORA_PROTOCOL}://{settings.FEDORA_SERVER_HOSTNAME}:{settings.FEDORA_PORT_NUMBER}/rest/"
    auth = requests.auth.HTTPBasicAuth(settings.FEDORA_ADMIN_USER, settings.FEDORA_ADMIN_USER_PASSWORD)

    def save_fedora_change(self, time, path):
        """
        Uloží fedora change.

        :param time: Časový údaj ``time`` použitý při filtrování nebo výpočtu.
        :param path: Parametr ``path`` se předává do volání ``makedirs()``, ``open()``.
        """
        headers = {}
        response = requests.get(
            f"{self.api_url}fcr:search?condition=fedora_id={self.api_url}{settings.FEDORA_SERVER_NAME}/*&condition=modified>{time}&offset=0&max_results=100&format=json",
            auth=self.auth,
            headers=headers,
        )

        if response.status_code == 200:
            os.makedirs(path, exist_ok=True)
            f = open(f"{path}/index.json", "wb")
            index = self.json_uprav_pro_porovnani(
                response.content,
                klice_k_ignoraci=["created", "modified", "content_size", "pagination"],
            )
            f.write(json.dumps(index, indent=2).encode("utf-8"))
            f.close()
            res = json.loads(response.text)
            uuid_map = self._build_file_uuid_map([n["fedora_id"] for n in res["items"]])
            for n in res["items"]:
                self.save_container_content(n["fedora_id"], path, uuid_map)

    def check_fedora_change(self, time, path):
        """
        Ověří fedora change.

        :param time: Časový údaj ``time`` použitý při filtrování nebo výpočtu.
        :param path: Parametr ``path`` se předává do volání ``save_fedora_change()``, ``makedirs()``, pracuje se s atributy ``rsplit``.
        """
        if os.name == "nt":
            self.wait(1.5)
            self.save_fedora_change(
                time,
                f"{settings.TEST_SCREENSHOT_PATH}result_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S-%f')}_{path.rsplit('/', 1)[-1]}",
            )

        headers = {}
        response = requests.get(
            f"{self.api_url}fcr:search?condition=fedora_id={self.api_url}{settings.FEDORA_SERVER_NAME}/*&condition=modified>{time}&offset=0&max_results=100&format=json",
            auth=self.auth,
            headers=headers,
        )
        if response.status_code == 200:
            os.makedirs(path, exist_ok=True)
            f = open(f"{path}/index.json", "rb")
            json_vzor = f.read()
            f.close()

            assert self.porovnej_json_rovnost(
                vzor_json_text=json_vzor,
                vystup_json_text=response.content,
                klice_k_ignoraci=["created", "modified", "content_size", "pagination"],
            )

            res = json.loads(response.text)
            uuid_map = self._build_file_uuid_map([n["fedora_id"] for n in res["items"]])
            for n in res["items"]:
                self.check_container_content(n["fedora_id"], path, uuid_map)

    def check_fedora_delete(self, records):
        """
        Ověří fedora delete.

        :param records: Parametr ``records`` slouží jako vstup pro logiku funkce ``check_fedora_delete``.
        """
        headers = {}
        for item in records:
            response = requests.get(
                f"{self.api_url}{settings.FEDORA_SERVER_NAME}/{item}", auth=self.auth, headers=headers
            )
            self.assertIn(response.status_code, [410, 404])

    def reset_Fedora_ocfl(self):
        """Smaže obsah FEDORA_PATH/ocfl-root a rozbalí výchozí stav z ocfl-root.zip.

        Předpokládá, že volající už ověřil cílovou Fedoru přes _assert_test_fedora.
        Invalidaci Fedora cache je nutné zavolat samostatně až po dokončení všech klonů
        (OCFL souborů + Fedora DB + Django DB), aby cache nezachytila smíšený stav.
        """
        target_dir = os.path.join(settings.FEDORA_PATH, "ocfl-root")
        if os.path.isdir(target_dir):
            for entry in os.listdir(target_dir):
                entry_path = os.path.join(target_dir, entry)
                if os.path.isdir(entry_path) and not os.path.islink(entry_path):
                    shutil.rmtree(entry_path)
                else:
                    os.remove(entry_path)
        else:
            os.makedirs(target_dir, exist_ok=True)
        zip_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "ocfl-root.zip")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(settings.FEDORA_PATH)

    def _assert_test_fedora(self):
        """Pojistka proti smazání produkční Fedory: ověří, že běží testová instance."""
        test_url = f"{self.api_url}AMCR-selenium-test"
        prod_url = f"{self.api_url}AMCR"
        test_resp = requests.head(test_url, auth=self.auth)
        if test_resp.status_code != 200:
            raise RuntimeError(
                f"reset_Fedora_ocfl odmítnut: {test_url} vrátilo {test_resp.status_code}, "
                "testová Fedora instance nebyla nalezena."
            )
        prod_resp = requests.head(prod_url, auth=self.auth)
        if prod_resp.status_code != 404:
            raise RuntimeError(
                f"reset_Fedora_ocfl odmítnut: {prod_url} vrátilo {prod_resp.status_code} "
                "(očekáváno 404) — vypadá to jako produkční Fedora, mazání zastaveno."
            )

    def _invalidate_Fedora_caches(self):
        """Zavolá custom endpoint /fcr:invalidate-caches (patch v bin/fedora/fcrepo-http-api-*.jar)."""
        response = requests.post(f"{self.api_url}fcr:invalidate-caches", auth=self.auth)
        if response.status_code != 204:
            logger.warning("fcr:invalidate-caches vrátil %s: %s", response.status_code, response.text)

    _fedora_db_clone = None
    _django_db_clone = None

    @classmethod
    def clone_Fedora_database(cls):
        """
        Nahradí Fedora postgres DB čistou kopií šablony, ať se srovná s baseline OCFL.

        Kopie se připravuje na pozadí během předchozího testu, viz :class:`PreparedDatabaseClone`.
        """
        logger.debug("core.tests.test_selenium.BaseSeleniumTestClass.clone_Fedora_database")
        if BaseSeleniumTestClass._fedora_db_clone is None:
            BaseSeleniumTestClass._fedora_db_clone = PreparedDatabaseClone(
                connect_kwargs={
                    "host": settings.FEDORA_DB_HOST,
                    "database": "postgres",
                    "user": settings.FEDORA_DB_USER,
                    "password": settings.FEDORA_DB_PASS,
                    "port": settings.FEDORA_DB_PORT,
                },
                target=settings.FEDORA_DB_NAME,
                template=settings.FEDORA_DB_TEMPLATE_NAME,
            )
        try:
            BaseSeleniumTestClass._fedora_db_clone.reset()
        except Exception as err:
            logger.error(
                "core.tests.test_selenium.BaseSeleniumTestClass.clone_Fedora_database.general_exception",
                extra={"error": err},
            )
            raise

    @classmethod
    def clone_Database(cls):
        """
        Nahradí testovací DB aplikace čistou kopií vzorové DB ``TEST_DATABASE_NAME``.

        Kopie se připravuje na pozadí během předchozího testu, viz :class:`PreparedDatabaseClone`.
        """
        logger.debug("core.tests.test_selenium.BaseSeleniumTestClass.clone_Database")
        if BaseSeleniumTestClass._django_db_clone is None:
            BaseSeleniumTestClass._django_db_clone = PreparedDatabaseClone(
                connect_kwargs={
                    "host": get_secret("DB_HOST"),
                    "database": get_secret("DB_NAME"),
                    "user": get_secret("DB_USER"),
                    "password": get_secret("DB_PASS"),
                    "port": get_secret("DB_PORT"),
                },
                target=connection.settings_dict["NAME"],
                template=settings.TEST_DATABASE_NAME,
                create_options="STRATEGY FILE_COPY",
            )
        try:
            BaseSeleniumTestClass._django_db_clone.reset()
            invalidate_all()
        except Exception as err:
            logger.error(
                "core.tests.test_selenium.BaseSeleniumTestClass.clone_Database.general_exception", extra={"error": err}
            )
            raise

    def assertIn2(self, member1, member2, container, msg=None):
        """
        Provádí operaci assertIn2.

        :param member1: Parametr ``member1`` se předává do volání ``safe_repr()``, ovlivňuje větvení podmínek.
        :param member2: Parametr ``member2`` se předává do volání ``safe_repr()``, ovlivňuje větvení podmínek.
        :param container: Parametr ``container`` pracuje se s atributy ``current_url``.
        :param msg: Text zprávy používaný při asertu, logování nebo parsování.
        """
        container_result = container.current_url
        repeat = 0
        while (member1 not in container_result and member2 not in container_result) and repeat < 10:
            time.sleep(self.wait_interval)
            repeat += 1
            container_result = container.current_url

        if member1 not in container_result and member2 not in container_result:
            standardMsg = "%s or %s not found in %s" % (
                safe_repr(member1),
                safe_repr(member2),
                safe_repr(container_result),
            )
            self.fail(self._formatMessage(msg, standardMsg))

    def _is_ignored_browser_error(self, entry: dict) -> bool:
        """
        Určí, zda ignored browser error.

        :param entry: Číselná hodnota ``entry`` použitá při výpočtu nebo transformaci.
        :return: Vrací výsledek ověření nebo validačního pravidla.
        """
        msg = entry.get("message", "") or ""
        for path, err in self.IGNORED_BROWSER_ERRORS:
            if path and path not in msg:
                continue
            # HTTP status (403, 401, ...)
            if isinstance(err, int):
                # Chrome loguje např.: "... GET https://... 403 (Forbidden)"
                if f" {err} (" in msg:
                    return True
            # chyba sítě / Chrome (řetězec)
            elif isinstance(err, str):
                if err in msg:
                    return True

        return False

    def _collect_js_errors_at_end(self):
        """Sbírá javascript chyby"""
        try:
            logs = ChromeDriver.get_log(self.driver, "browser")
            severe = [entry for entry in logs if entry["level"] == "SEVERE"]
            self._js_errors = [entry for entry in severe if not self._is_ignored_browser_error(entry)]
        except (InvalidSessionIdException, WebDriverException):
            self._js_errors = []

    def tearDown(self):
        """Zapíše výsledek a zachová základní úklid i původní chybu zápisu."""
        self._teardown_started = True
        try:
            self._record_test_result()
        except BaseException:
            try:
                super().tearDown()
            except Exception:
                logger.error("core.tests.test_selenium.BaseSeleniumTestClass.tearDown.base_cleanup_error")
            raise
        else:
            super().tearDown()

    def _record_test_result(self):
        """Zaznamená výsledek aktuálního testu bez převzetí chyb předchozích testů."""
        self._collect_js_errors_at_end()

        result = self._outcome.result

        def has_issue():
            """
            Určí, zda issue.

            :return: Vrací výsledek volání ``any()``.
            """
            return any(t is self and exc for t, exc in (result.errors + result.failures))

        # Pokud test zatím OK a máme JS chyby => přidej FAILURE
        if not has_issue() and getattr(self, "_js_errors", None):
            if getattr(self, "_outcome", None) is not None:
                self._outcome.success = False
            result.addFailure(
                self,
                (
                    AssertionError,
                    AssertionError(f"JavaScript errors found: {self._js_errors}"),
                    None,
                ),
            )

        if not has_issue():
            status = "OK"
        elif any(test is self for test, _ in result.errors):
            status = "ERROR"
        else:
            status = "FAIL"

        try:
            self.driver.save_screenshot(f"{settings.TEST_SCREENSHOT_PATH}{self._testMethodName}.png")
        except Exception as js_errors:
            logger.error(
                "core.tests.test_selenium.BaseSeleniumTestClass.tearDown.save_screenshot_error",
                extra={"error": js_errors},
            )
        self._write_result_row(status)

        try:
            WebDriverWait(self.driver, 5).until(
                lambda d: d.execute_script("return typeof jQuery === 'undefined' || jQuery.active == 0")
            )
        except Exception as exc:
            logger.debug(
                "core.tests.test_selenium.BaseSeleniumTestClass.tearDown.jquery_wait_ignored",
                extra={"error": exc},
            )

    def _record_setup_error(self):
        """Zapíše ERROR testu, jehož setUp selhal a jehož tearDown se proto nespustil.

        Po spuštění tearDown, po přeskočení testu ani bez chyby tohoto testu nic
        nezapisuje. Nepoužívá driver, který nemusí existovat nebo už je ukončený.
        """
        if self._teardown_started:
            return
        if any(test is self for test, _ in self._outcome.result.errors):
            self._write_result_row("ERROR")

    def _write_result_row(self, status):
        """Zapíše výsledek aktuálního testu na řádek podle čísla v názvu testovací metody.

        Chybějící řádky před tímto číslem doplní prázdné. Nepoužívá driver.

        :param status: Výsledek ``OK``, ``FAIL`` nebo ``ERROR``.
        :raises Exception: Chybu zápisu tabulky zaloguje a předá dál.
        """
        path = f"{settings.TEST_SCREENSHOT_PATH}results.xlsx"
        if os.path.isfile(path):
            data = pandas.read_excel(path)
            d = data.values.tolist()
        else:
            d = []
        index = int(self._testMethodName.split("_")[1])
        if len(d) < index:
            for i in range(len(d) + 1, index + 1):
                d.append([i, "", "", ""])
        d[index - 1][1] = datetime.now()
        d[index - 1][2] = self.id()
        d[index - 1][3] = status
        data = pandas.DataFrame(d)
        data.columns = ["index", "date", "test name", "result"]
        try:
            data.to_excel(path, index=False)
        except Exception as exc:
            logger.error(
                "core.tests.test_selenium.BaseSeleniumTestClass.tearDown.to_excel_error",
                extra={"error": exc},
            )
            raise

    def _quit_driver(self):
        """
        Zavře prohlížeč a ukončí chromedriver.

        ``driver.quit()`` lokálního Chrome volá ``Service.stop()``, které po požadavku
        ``/shutdown`` čeká na ukončení chromedriveru ve smyčce se ``sleep(1)`` (cca 2 s
        na každý test). Proto se u lokálního driveru po zavření session proces chromedriveru
        rovnou ukončí a ``Service.stop()`` už jen uklidí logy a streamy.
        """
        service = getattr(self.driver, "service", None)
        process = getattr(service, "process", None)
        if process is None:
            try:
                self.driver.quit()
            except Exception:
                pass
            return
        try:
            RemoteWebDriver.quit(self.driver)
        except Exception:
            pass
        try:
            if process.poll() is None:
                process.terminate()
                process.wait(10)
            service.stop()
        except Exception as exc:
            logger.warning(
                "core.tests.test_selenium.BaseSeleniumTestClass._quit_driver.service_stop_error",
                extra={"error": exc},
            )

    def _fixture_teardown(self):
        """
               Provádí operaci fixture teardown.

        :return: Výstup funkce odpovídající implementované logice.
        """
        pass

    def wait(self, interval):
        """
        Provádí operaci wait.

        :param interval: Parametr ``interval`` se předává do volání ``sleep()``.
        """
        time.sleep(interval)

    def wait_for(self, condition_function, by, value, timeout=12, poll=POLL_INTERVAL):
        """
        Provádí operaci wait for.

        :param condition_function: Filtrační vstup `condition_function` použitý při výběru záznamů.
        :param by: Číselná hodnota ``by`` použitá při výpočtu nebo transformaci.
        :param value: Parametr ``value`` předává se do volání ``condition_function()``, ovlivňuje větvení podmínek.
        :param timeout: Časový údaj ``timeout`` použitý při filtrování nebo výpočtu.
        :param poll: Textová hodnota `poll` používaná pro vyhledání, pojmenování nebo hlášení stavu.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if condition_function(by, value):
                    return True
            except (StaleElementReferenceException, NoSuchElementException):
                # DOM se překreslil / element na chvíli zmizel -> zkusíme znovu
                pass
            time.sleep(poll)
        return False

    def findElement(self, by, value):
        """
        Okamžitě ověří, zda je element na stránce, bez implicitního čekání WebDriveru.

        Používá se v dotazovacích smyčkách :meth:`wait_for`, které čekají samy. S implicitním
        čekáním by každý dotaz na chybějící element trval ``IMPLICIT_WAIT`` sekund. Po dotazu se
        obnoví implicitní čekání uložené v ``self.implicit_wait``; test, který ho mění, má změnit i
        tento atribut.

        :param by: Strategie vyhledání elementu (``By.ID``, ``By.CSS_SELECTOR`` …).
        :param value: Hodnota selektoru.
        :return: ``True``, pokud stránka obsahuje alespoň jeden odpovídající element.
        """
        self.driver.implicitly_wait(0)
        try:
            return len(self.driver.find_elements(by, value)) > 0
        except StaleElementReferenceException:
            return False
        finally:
            self.driver.implicitly_wait(getattr(self, "implicit_wait", IMPLICIT_WAIT))

    def ElementIsClickable(self, by, value):
        """
        Provádí operaci ElementIsClickable.

        :param by: Číselná hodnota ``by`` použitá při výpočtu nebo transformaci.
        :param value: Parametr ``value`` předává se do volání ``find_element()``.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        try:
            element = self.driver.find_element(by, value)
            return element.is_displayed() and element.is_enabled()
        except (NoSuchElementException, StaleElementReferenceException):
            return False

    def ElementClick(self, by=By.ID, value: Optional[str] = None):
        """
        Provádí operaci ElementClick.

        :param by: Číselná hodnota ``by`` použitá při výpočtu nebo transformaci.
        :param value: Parametr ``value`` předává se do volání ``wait_for()``, ``warning()``, ovlivňuje větvení podmínek.

            :raises Exception: Vyvolá se s textem "ElementClickError"; nebo s textem "ElementIsNotClickableError".
        """
        if not self.wait_for(self.findElement, by, value):
            logger.warning("BaseSeleniumTestClass.ElementClick.elementNotFound", extra={"filed": by, "value": value})
            raise Exception("ElementClickError")

        if not self.wait_for(self.ElementIsClickable, by, value):
            logger.warning(
                "BaseSeleniumTestClass.ElementClick.elementNotClickable", extra={"filed": by, "value": value}
            )
            raise Exception("ElementIsNotClickableError")

        attempts = 0
        while attempts < 15:
            try:
                element = self.driver.find_element(by, value)
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center', behavior: 'instant'});", element
                )
                element.click()
                return
            except (StaleElementReferenceException, ElementClickInterceptedException):
                attempts += 1
                time.sleep(0.3)

        logger.warning("BaseSeleniumTestClass.ElementClick.failedAfterRetries", extra={"filed": by, "value": value})
        raise Exception("ElementClickError")

    def wait_for_modal_shown(self, modal_id, timeout=10):
        """
        Počká, až je Bootstrap modální dialog plně otevřený, tj. doběhla animace otevírání.

        Dialog otevíraný při načtení stránky (např. v ``DOMContentLoaded``) může být v DOM viditelný
        dřív, než doběhne fade animace. Bootstrap během animace ignoruje požadavek na zavření, takže
        kliknutí na zavírací tlačítko v tu chvíli nemá žádný efekt.

        :param modal_id: HTML id atribut elementu ``.modal`` (bez ``#``).
        :param timeout: Maximální doba čekání v sekundách.
        :raises AssertionError: Dialog se v daném čase neotevřel.
        """
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda driver: driver.execute_script(
                    "var el = document.getElementById(arguments[0]);"
                    "var m = el && window.bootstrap && bootstrap.Modal.getInstance(el);"
                    "return !!(m && m._isShown && !m._isTransitioning);",
                    modal_id,
                )
            )
        except TimeoutException:
            raise AssertionError(f"wait_for_modal_shown('{modal_id}'): modal not shown within {timeout}s")

    def close_modal(self, modal_id, by=By.ID, value=None, timeout=10):
        """
        Zavře Bootstrap modální dialog kliknutím na tlačítko a počká, až dialog zmizí.

        Nejdřív počká na plné otevření dialogu (:meth:`wait_for_modal_shown`) a pak tlačítko kliká
        opakovaně, dokud dialog skutečně nezmizí. Opakování pokrývá případy, kdy Bootstrap kliknutí
        ignoruje kvůli běžící animaci nebo kdy zavření zastaví handler ``hide.bs.modal``.

        :param modal_id: HTML id atribut elementu ``.modal`` (bez ``#``).
        :param by: Strategie vyhledání tlačítka; uplatní se jen se zadaným ``value``.
        :param value: Hodnota pro vyhledání tlačítka. Pokud ``None``, klikne se na první prvek
            s atributem ``data-bs-dismiss="modal"`` uvnitř dialogu.
        :param timeout: Maximální doba čekání na otevření i na zavření dialogu v sekundách.
        :raises AssertionError: Dialog se v daném čase neotevřel nebo nezavřel.
        """
        if value is None:
            by, value = By.CSS_SELECTOR, f'#{modal_id} [data-bs-dismiss="modal"]'
        self.wait_for_modal_shown(modal_id, timeout)

        def _closed(driver):
            # Bootstrap nebo stránka může dialog po zavření odstranit z DOM - to je také zavřený dialog.
            modals = driver.find_elements(By.ID, modal_id)
            if not modals or not modals[0].is_displayed():
                return True
            try:
                driver.find_element(by, value).click()
            except (ElementClickInterceptedException, StaleElementReferenceException):
                pass
            return False

        try:
            WebDriverWait(self.driver, timeout).until(_closed)
        except TimeoutException:
            raise AssertionError(f"close_modal('{modal_id}', '{value}'): modal not closed within {timeout}s")

    def ElementSendKeys(self, by, value, keys):
        """
        Provádí operaci ElementSendKeys.

        :param by: Číselná hodnota ``by`` použitá při výpočtu nebo transformaci.
        :param value: Parametr ``value`` předává se do volání ``wait_for()``, ``warning()``.
        :param keys: Textový název nebo klíč ``keys`` používaný v rámci operace.

            :raises Exception: Vyvolá se s textem "ElementSendKeysError".
        """
        res = self.wait_for(self.findElement, by, value)
        if res is False:
            logger.warning(
                "BaseSeleniumTestClass.ElementClick.elementNotFound",
                extra={
                    "filed": by,
                    "value": value,
                },
            )
            raise Exception("ElementSendKeysError")
        attempts = 0
        while attempts < 10:
            try:
                self.driver.find_element(by, value).send_keys(keys)
                break
            except Exception:
                attempts += 1
                time.sleep(1)
        if attempts >= 10:
            logger.warning(
                "BaseSeleniumTestClass.ElementSendKeys.elementError",
                extra={
                    "filed": by,
                    "value": value,
                },
            )
            raise Exception("ElementSendKeysError")

    def clickAt(self, el, position_x, position_y):
        """
        Klikne na element se čekáním na jeho dostupnost.

        :param el: Parametr ``el`` se předává do volání ``move_to_element_with_offset()``.
        :param position_x: Číselná hodnota ``position_x`` použitá při výpočtu nebo transformaci.
        :param position_y: Číselná hodnota ``position_y`` použitá při výpočtu nebo transformaci.
        """
        action = ActionChains(self.driver)
        action.move_to_element_with_offset(el, position_x, position_y)
        action.click()
        action.perform()

    def clickAtMapCoord(self, lon, lat):
        """
        Provádí operaci clickAtMapCoord.

        :param lon: Parametr ``lon`` se předává do volání ``execute_script()``.
        :param lat: Parametr ``lat`` se předává do volání ``execute_script()``.
        """
        self.driver.execute_script(f"""
 window.getToday = function() {{
return new Date('2025-06-28T12:00:00Z');}};
 const latlng = L.latLng({lat}, {lon});
 map.setView(latlng, 17);
 const containerPoint = map.latLngToContainerPoint(latlng);
 const layerPoint = map.latLngToLayerPoint(latlng);
 const syntheticEvent = new MouseEvent('click', {{
 bubbles: true,
 cancelable: true,
 clientX: 0,
 clientY: 0
}});
 map.fire('click', {{
 latlng: latlng,
 containerPoint: containerPoint,
 layerPoint: layerPoint,
 originalEvent: syntheticEvent
}});""")

    def clickAtMapCoordJTSK(self, x1, x2, zoom=17):
        """
        Klikne do mapy na bod zadaný v EPSG:5514 (S-JTSK).

        Obdoba :meth:`clickAtMapCoord`, která bere WGS84. Souřadnice se
        očekávají v záporné konvenci projektu, tj. tak, jak je vrací
        ``convertToJTSK`` a jak jsou uložené v ``geom_sjtsk`` –
        např. ``(-693174.81, -1077354.27)``.

        ``layerPoint`` se počítá **přímou pixelovou transformací**
        ``crs.transformation.transform``, což je přesná inverze k
        ``layerPointToJTSK`` (mapa_basic_functions.js), kterou klik handler
        používá. Bod, který si handler dopočítá, proto odpovídá zadanému.
        Cesta přes ``convertToWGS84`` + ``latLngToLayerPoint`` by nestačila –
        Leaflet tam zaokrouhluje na celé pixely, takže výsledek by kolísal
        podle aktuálního výřezu.

        ``pixelOrigin`` se mění s každým ``setView``, proto se ``layerPoint``
        počítá až po vycentrování mapy (a napoprvé jen kvůli určení středu).

        :param x1: Souřadnice X v EPSG:5514 (záporná konvence).
        :param x2: Souřadnice Y v EPSG:5514 (záporná konvence).
        :param zoom: Úroveň přiblížení; klik handler vyžaduje > 11.
        """
        self.driver.execute_script(f"""
 window.getToday = function() {{
return new Date('2025-06-28T12:00:00Z');}};
 const crs = map.options.crs;
 const scale = crs.scale({zoom});
 const jtsk = L.point({x1}, {x2});
 const toLayerPoint = () =>
   crs.transformation.transform(jtsk, scale).subtract(map.getPixelOrigin());
 map.setView(map.layerPointToLatLng(toLayerPoint()), {zoom});
 const layerPoint = toLayerPoint();
 const latlng = map.layerPointToLatLng(layerPoint);
 const containerPoint = map.layerPointToContainerPoint(layerPoint);
 const syntheticEvent = new MouseEvent('click', {{
 bubbles: true,
 cancelable: true,
 clientX: 0,
 clientY: 0
}});
 map.fire('click', {{
 latlng: latlng,
 containerPoint: containerPoint,
 layerPoint: layerPoint,
 originalEvent: syntheticEvent
}});""")

    def _username(self, type="archeolog"):
        """
               Provádí operaci username.

               :param type: Parametr ``type`` vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.
        """
        return USERS[type]["USERNAME"]

    def _password(sel, type="archeolog"):
        """
               Provádí operaci password.

               :param sel: Parametr ``sel`` slouží jako vstup pro logiku funkce ``_password``.
               :param type: Parametr ``type`` vstupuje do návratové hodnoty.
        :return: Výstup funkce odpovídající implementované logice.
        """
        return USERS[type]["PASSWORD"]

    def _inject_xhr_tracker(self):
        """
        Injektuje tracker počtu rozpracovaných nativních ``XMLHttpRequest`` požadavků.

        ``jQuery.active`` nativní ``XMLHttpRequest`` nevidí, proto se počítají vlastním
        čítačem ve ``window._xhrTracker``. Musí být aktivní ještě před spuštěním akce
        (např. ``trigger('change')``), která AJAX vyvolá – proto se injektuje předem.
        """
        self.driver.execute_script("""
            if (!window._xhrTracker) {
                window._xhrTracker = {active: 0};
                var origSend = XMLHttpRequest.prototype.send;
                XMLHttpRequest.prototype.send = function() {
                    window._xhrTracker.active++;
                    this.addEventListener('loadend', function() { window._xhrTracker.active--; });
                    origSend.apply(this, arguments);
                };
            }
            """)

    def _wait_for_xhr_idle(self, timeout=10):
        """
        Počká (až ``timeout`` sekund) na dokončení všech rozpracovaných XHR požadavků.

        Vyžaduje předchozí volání :meth:`_inject_xhr_tracker`; pokud tracker chybí, použije
        se fallback na ``jQuery.active``.

        :param timeout: Maximální doba čekání v sekundách.
        """
        WebDriverWait(self.driver, timeout).until(
            lambda d: d.execute_script(
                "return window._xhrTracker ? window._xhrTracker.active === 0 : "
                "(typeof jQuery !== 'undefined' ? jQuery.active === 0 : true)"
            )
        )

    def select_nth_selectpicker_option(self, field_id, index=0, wait_ajax=False, timeout=10, include_empty=False):
        """
        Vybere neskrytou volbu v selectpickeru na zadané pozici.

        Ve výchozím stavu se prázdná volba (``value == ""``, typicky úvodní "-- vyberte --")
        do pořadí nezapočítává. S ``include_empty=True`` se započítává, takže ji lze vybrat
        (např. pro vyprázdnění pole).

        :param field_id: HTML id atribut podkladového ``<select>`` elementu (bez ``#``).
        :param index: Index volby mezi uvažovanými neskrytými volbami (výchozí 0 = první).
        :param wait_ajax: Pokud ``True``, po výběru počká na dokončení všech XHR požadavků
            (včetně nativního XMLHttpRequest). Použij, když výběr spouští AJAX, který
            upravuje závislé selecty.
        :param timeout: Maximální doba čekání na dokončení XHR požadavků v sekundách.
        :param include_empty: Pokud ``True``, započítá se do pořadí i prázdná volba.
        """
        if wait_ajax:
            self._inject_xhr_tracker()
        result = self.driver.execute_script(
            """
            var sel = document.getElementById(arguments[0]);
            if (!sel) { return 'element not found: ' + arguments[0]; }
            var includeEmpty = arguments[2];
            var opts = Array.from(sel.options).filter(function(o) {
                return !o.hidden && (includeEmpty || o.value !== '');
            });
            var idx = arguments[1];
            if (idx >= opts.length) { return 'index ' + idx + ' out of range, ' + opts.length + ' options available'; }
            // Hodnotu je nutne nastavit pres API selectpickeru, jinak si widget drzi predchozi
            // vyber a pouhe prepsani selectedIndex se neprojevi (typicky pri vyprazdneni pole).
            if (window.jQuery && $(sel).data('selectpicker')) {
                $(sel).selectpicker('val', opts[idx].value);
            } else {
                sel.selectedIndex = opts[idx].index;
            }
            $(sel).trigger('change');
            return null;
            """,
            field_id,
            index,
            include_empty,
        )
        if result:
            raise AssertionError(f"select_nth_selectpicker_option('{field_id}', {index}): {result}")
        if wait_ajax:
            self._wait_for_xhr_idle(timeout)

    def select_dynamic_selectpicker_option(self, field_id, search_text, index=0, timeout=10, wait_ajax=False):
        """
        Vybere volbu v selectpickeru podle textu její nabídky.

        Počká (až ``timeout`` sekund) na to, až je v podkladovém ``<select>`` k dispozici
        alespoň ``index + 1`` neskrytých voleb, jejichž text obsahuje ``search_text``
        (case-insensitive), a vybere ``index``-tou v pořadí. Vhodné jak pro běžné
        selectpickery, tak pro varianty, které si volby donačítají ze serveru – v takovém
        případě musí být načtení voleb vyvoláno před voláním této metody.

        :param field_id: HTML id atribut podkladového ``<select>`` elementu (bez ``#``).
        :param search_text: Řetězec hledaný v textu volby.
        :param index: Pořadí shody mezi vyhovujícími volbami (výchozí 0 = první).
        :param timeout: Maximální doba čekání na načtení voleb v sekundách.
        :param wait_ajax: Pokud ``True``, po výběru počká na dokončení všech XHR požadavků
            (včetně nativního XMLHttpRequest). Použij, když výběr spouští AJAX, který
            upravuje závislé selecty.
        """

        def _option_present(driver):
            return driver.execute_script(
                """
                var sel = document.getElementById(arguments[0]);
                if (!sel) { return false; }
                var needle = arguments[1].toLowerCase();
                var matches = Array.from(sel.options).filter(function(o) {
                    return !o.hidden && o.value !== '' && (o.text || '').toLowerCase().indexOf(needle) !== -1;
                });
                return matches.length > arguments[2];
                """,
                field_id,
                search_text,
                index,
            )

        if wait_ajax:
            # Tracker musí být aktivní před spuštěním trigger('change'), proto se injektuje zde.
            self._inject_xhr_tracker()

        try:
            WebDriverWait(self.driver, timeout).until(_option_present)
        except TimeoutException:
            raise AssertionError(
                f"select_dynamic_selectpicker_option('{field_id}', '{search_text}', {index}): "
                f"no matching option at index {index} loaded within {timeout}s"
            )

        result = self.driver.execute_script(
            """
            var sel = document.getElementById(arguments[0]);
            if (!sel) { return 'element not found: ' + arguments[0]; }
            var needle = arguments[1].toLowerCase();
            var idx = arguments[2];
            var matches = Array.from(sel.options).filter(function(o) {
                return !o.hidden && o.value !== '' && (o.text || '').toLowerCase().indexOf(needle) !== -1;
            });
            if (idx >= matches.length) {
                return 'index ' + idx + ' out of range, ' + matches.length + ' matches for: ' + arguments[1];
            }
            $(sel).selectpicker('val', matches[idx].value).trigger('change');
            return null;
            """,
            field_id,
            search_text,
            index,
        )
        if result:
            raise AssertionError(
                f"select_dynamic_selectpicker_option('{field_id}', '{search_text}', {index}): {result}"
            )
        if wait_ajax:
            self._wait_for_xhr_idle(timeout)

    def select_multiple_selectpicker_options(self, field_id, search_texts, timeout=10):
        """
        Vybere více voleb najednou v multiple selectpickeru podle textu jejich nabídek.

        Na rozdíl od :meth:`select_dynamic_selectpicker_option`, která nastaví jedinou
        hodnotu (a u multiple selectu tím předchozí výběr přepíše), nastaví tato metoda
        všechny zadané volby naráz přes ``selectpicker('val', [...])``.

        Pro každý hledaný text počká (až ``timeout`` sekund), až je v podkladovém
        ``<select>`` k dispozici neskrytá neprázdná volba, jejíž text daný řetězec obsahuje
        (case-insensitive), a vybere u každého textu první takovou shodu.

        :param field_id: HTML id atribut podkladového ``<select>`` elementu (bez ``#``).
        :param search_texts: Seznam řetězců hledaných v textech voleb (jeden na vybíranou volbu).
        :param timeout: Maximální doba čekání na načtení voleb v sekundách.
        """

        def _all_options_present(driver):
            return driver.execute_script(
                """
                var sel = document.getElementById(arguments[0]);
                if (!sel) { return false; }
                var needles = arguments[1];
                return needles.every(function(needle) {
                    var n = needle.toLowerCase();
                    return Array.from(sel.options).some(function(o) {
                        return !o.hidden && o.value !== '' && (o.text || '').toLowerCase().indexOf(n) !== -1;
                    });
                });
                """,
                field_id,
                search_texts,
            )

        try:
            WebDriverWait(self.driver, timeout).until(_all_options_present)
        except TimeoutException:
            raise AssertionError(
                f"select_multiple_selectpicker_options('{field_id}', {search_texts}): "
                f"not all matching options loaded within {timeout}s"
            )

        result = self.driver.execute_script(
            """
            var sel = document.getElementById(arguments[0]);
            if (!sel) { return 'element not found: ' + arguments[0]; }
            var needles = arguments[1];
            var values = [];
            var missing = [];
            needles.forEach(function(needle) {
                var n = needle.toLowerCase();
                var match = Array.from(sel.options).find(function(o) {
                    return !o.hidden && o.value !== '' && (o.text || '').toLowerCase().indexOf(n) !== -1;
                });
                if (match) { values.push(match.value); } else { missing.push(needle); }
            });
            if (missing.length) { return 'no matching option for: ' + missing.join(', '); }
            $(sel).selectpicker('val', values).trigger('change');
            return null;
            """,
            field_id,
            search_texts,
        )
        if result:
            raise AssertionError(f"select_multiple_selectpicker_options('{field_id}', {search_texts}): {result}")

    def select_dynamic_select2_autocomplete_option(self, field_id, search_text, index=0, timeout=10):
        """
        Vybere volbu v Select2 autocomplete poli (widget ``AutocompleteModelSelect2`` z
        django-autocomplete-light), které si nabídku donačítá ze serveru přes AJAX.

        Na rozdíl od běžného selectpickeru nemá podkladový ``<select>`` volby předem –
        objeví se až po zadání hledaného textu. Metoda proto otevře dropdown navázaný na
        ``<select id=field_id>``, vyplní hledaný text, počká (až ``timeout`` sekund) na
        načtení výsledků a vybere ``index``-tou volbu, jejíž text obsahuje ``search_text``
        (case-insensitive).

        Funguje pro single i multiple variantu Select2. Dropdown se otevírá přes kontejner
        navázaný přímo na ``<select id=field_id>`` (Select2 ho vkládá jako následující
        sourozenec původního ``<select>``) a výsledky se čtou ze seznamu
        ``select2-<field_id>-results``, takže metoda funguje i na stránce s více Select2 poli
        a nezávisí na obecných CSS selektorech typu ``.select2-selection__rendered``. Pro
        výběr více hodnot v multiple poli volej :meth:`select_multiple_select2_autocomplete_options`.

        :param field_id: HTML id atribut podkladového ``<select>`` elementu (bez ``#``).
        :param search_text: Řetězec hledaný v textu volby; zadá se i do vyhledávacího pole.
        :param index: Pořadí shody mezi vyhovujícími volbami (výchozí 0 = první).
        :param timeout: Maximální doba čekání na otevření dropdownu a načtení voleb v sekundách.
        """

        # Počká, až je na stránce <select id=field_id> i jeho Select2 kontejner. Pole se může
        # objevit se zpožděním (např. v právě otevíraném dialogu) nebo se Select2 ještě
        # nemusel inicializovat – proto se čeká, místo přímého find_element.
        # Kontejner je následující sourozenec původního <select>, takže to funguje pro single
        # i multiple variantu (multiple nemá id 'select2-<field_id>-container').
        def _selection(driver):
            return driver.execute_script(
                "var s = document.getElementById(arguments[0]);"
                "if (!s || !s.nextElementSibling) { return null; }"
                "return s.nextElementSibling.querySelector('.select2-selection');",
                field_id,
            )

        try:
            selection = WebDriverWait(self.driver, timeout).until(_selection)
        except TimeoutException:
            raise AssertionError(
                f"select_dynamic_select2_autocomplete_option('{field_id}', '{search_text}', {index}): "
                f"Select2 field <select id={field_id}> not available within {timeout}s"
            )
        # Otevři dropdown kliknutím na výběrovou plochu kontejneru. Klikání se opakuje, protože
        # plochu může dočasně překrývat jiný element – typicky právě zavíraný modál, který má
        # ještě po dobu fade animace nastavené display: block. Chrome v takové chvíli vyhodí
        # ElementClickInterceptedException, i když je Select2 pole už v DOM a viditelné.
        end = time.monotonic() + timeout
        while True:
            try:
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center', behavior: 'instant'});", selection
                )
                selection.click()
                break
            except (ElementClickInterceptedException, StaleElementReferenceException) as err:
                if time.monotonic() >= end:
                    raise AssertionError(
                        f"select_dynamic_select2_autocomplete_option('{field_id}', '{search_text}', {index}): "
                        f"Select2 field <select id={field_id}> not clickable within {timeout}s "
                        f"({err.__class__.__name__})"
                    )
                time.sleep(0.3)
                # Element mohl mezitím zastarat (překreslení DOM), tak si ho vyzvedni znovu.
                selection = _selection(self.driver) or selection

        # Vyplň hledaný text – otevřený Select2 dropdown je na stránce vždy nejvýše jeden,
        # takže jeho vyhledávací pole lze adresovat přes třídu .select2-container--open.
        try:
            search = WebDriverWait(self.driver, timeout).until(
                lambda d: d.find_element(By.CSS_SELECTOR, ".select2-container--open .select2-search__field")
            )
        except TimeoutException:
            raise AssertionError(
                f"select_dynamic_select2_autocomplete_option('{field_id}', '{search_text}', {index}): "
                f"search field not opened within {timeout}s"
            )
        search.send_keys(search_text)

        results_id = f"select2-{field_id}-results"

        def _option_present(driver):
            return driver.execute_script(
                """
                var ul = document.getElementById(arguments[0]);
                if (!ul) { return false; }
                // Dokud běží AJAX (zobrazené "Searching…"), na výsledky ještě nečekej.
                if (ul.querySelector('.loading-results')) { return false; }
                var needle = arguments[1].toLowerCase();
                var matches = Array.from(ul.querySelectorAll('.select2-results__option')).filter(function(o) {
                    return o.getAttribute('aria-disabled') !== 'true'
                        && (o.textContent || '').toLowerCase().indexOf(needle) !== -1;
                });
                return matches.length > arguments[2];
                """,
                results_id,
                search_text,
                index,
            )

        # Select2 (django-autocomplete-light) debounceuje psaní na 250 ms a při rychlém či pod
        # zátěží zaseknutém psaní může vystřelit dva AJAX dotazy za sebou (částečný prefix + plný
        # text). Když se odpovědi vrátí mimo pořadí, zůstane v dropdownu stránka výsledků bez
        # hledané volby a čekání marně vyprší, i když je záznam v DB. Proto při prvním neúspěchu
        # pole vyčisti a text napiš znovu – tím se spustí jeden čistý, už nekonkurenční dotaz.
        for attempt in range(2):
            try:
                WebDriverWait(self.driver, timeout).until(_option_present)
                break
            except TimeoutException:
                if attempt == 0:
                    try:
                        # Dropdown zůstává otevřený; vyzvedni si vyhledávací pole znovu (mohlo
                        # zastarat při překreslení výsledků) a přepiš do něj hledaný text.
                        search = self.driver.find_element(
                            By.CSS_SELECTOR, ".select2-container--open .select2-search__field"
                        )
                        search.send_keys(Keys.CONTROL, "a")
                        search.send_keys(Keys.DELETE)
                        search.send_keys(search_text)
                        continue
                    except (NoSuchElementException, StaleElementReferenceException):
                        pass
                # Element mohl mezitím zastarat; hodnota pole je jen doplněk diagnostiky.
                try:
                    search_value = repr(search.get_attribute("value"))
                except (NoSuchElementException, StaleElementReferenceException):
                    search_value = "<nedostupná>"
                raise AssertionError(
                    f"select_dynamic_select2_autocomplete_option('{field_id}', '{search_text}', {index}): "
                    f"no matching option at index {index} loaded within {timeout}s "
                    f"(hodnota vyhledávacího pole: {search_value})"
                )

        # Najdi index-tou shodu a klikni na ni; kliknutí spustí výběr i 'change' událost Select2.
        needle = search_text.lower()
        matches = [
            o
            for o in self.driver.find_elements(By.CSS_SELECTOR, f"#{results_id} .select2-results__option")
            if o.get_attribute("aria-disabled") != "true" and needle in (o.get_attribute("textContent") or "").lower()
        ]
        if index >= len(matches):
            raise AssertionError(
                f"select_dynamic_select2_autocomplete_option('{field_id}', '{search_text}', {index}): "
                f"index {index} out of range, {len(matches)} matches for: {search_text}"
            )
        matches[index].click()

    def select_multiple_select2_autocomplete_options(self, field_id, search_texts, timeout=10):
        """
        Vybere více voleb v multiple Select2 autocomplete poli (widget
        ``AutocompleteModelSelect2Multiple`` z django-autocomplete-light).

        Pro každý hledaný text zvlášť otevře dropdown, vyhledá a vybere první vyhovující
        volbu pomocí :meth:`select_dynamic_select2_autocomplete_option`. Multiple Select2 si
        předchozí výběry drží, takže se hodnoty postupně přidávají.

        :param field_id: HTML id atribut podkladového ``<select>`` elementu (bez ``#``).
        :param search_texts: Seznam řetězců hledaných v textech voleb (jeden na vybíranou volbu).
        :param timeout: Maximální doba čekání na otevření dropdownu a načtení voleb v sekundách.
        """
        for search_text in search_texts:
            self.select_dynamic_select2_autocomplete_option(field_id, search_text, index=0, timeout=timeout)

    def _select_value_select_picker(self, field_id, selected_value):
        """
               Provádí operaci select value select picker.

               :param field_id: Identifikátor objektu ``field``.
               :param selected_value: Kolekce nebo datová struktura `selected_value` zpracovávaná touto funkcí.
        :return: Výstup funkce odpovídající implementované logice.
        """
        dropdown = self.driver.find_element(By.ID, field_id)
        dropdown.find_element(By.XPATH, f"//option[. = '{selected_value}']").click()

    def _fill_text_field(self, field_id, field_value):
        """
               Provádí operaci fill text field.

               :param field_id: Identifikátor objektu ``field``.
               :param field_value: Parametr ``field_value`` předává se do volání ``send_keys()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        self.driver.find_element(By.ID, field_id).click()
        self.driver.find_element(By.ID, field_id).send_keys(field_value)

    def _select_map_point(self, field_id, click_count):
        """
               Provádí operaci select map point.

               :param field_id: Identifikátor objektu ``field``.
               :param click_count: Parametr ``click_count`` se předává do volání ``range()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        for _ in range(click_count):
            self.driver.find_element(By.ID, field_id).click()
            time.sleep(1)

    def _select_radion_group_item(self, item_order=1):
        """
        Vybere položku z radion group.

        :param item_order: Parametr ``item_order`` se předává do volání ``find_element()``.
        :return: Výstup funkce odpovídající implementované logice.
        """
        self.driver.find_element(
            By.CSS_SELECTOR, f".custom-radio:nth-child({item_order}) > .custom-control-label"
        ).click()

    def _fill_form_fields(self, test_data):
        """
               Provádí operaci fill form fields.

               :param test_data: Kolekce ``test_data`` zpracovávaná touto funkcí.
        :return: Výstup funkce odpovídající implementované logice.
        """
        for item, value in test_data.items():
            field_type = value["field_type"]
            logger.info(
                "BaseSeleniumTestClass._fill_form_fields.start",
                extra={"filed": item, "value": value, "field_type": field_type},
            )
            if field_type == "text_field":
                self._fill_text_field(value.get("field_id"), value.get("value"))
            elif field_type == "select_picker":
                self._select_value_select_picker(value["field_id"], value["value"])
            elif field_type == "map":
                self._select_map_point(value["field_id"], value["click_count"])
            elif field_type == "radio_button":
                self._select_radion_group_item(value["item_order"])
            else:
                logger.error(
                    "BaseSeleniumTestClass._fill_form_fields.unknown_field_type",
                    extra={"field_type": field_type, "value": value},
                )

    def login(self, type="archeolog"):
        """
        Provádí operaci login.

        Před vyplněním formuláře ověří, že prohlížeč skutečně zobrazuje přihlašovací
        stránku. Element ``#czech`` je i v hlavičce přihlášené aplikace, takže při
        neúspěšném odhlášení by se kliklo na přepínač jazyka v dashboardu a formulář
        by chyběl. Pokud je session ještě přihlášená, odhlásí se znovu.

        :param type: Parametr ``type`` předává se do volání ``send_keys()``, ``_username()``.

            :raises Exception: Vyvolá se s textem "LoginPageNotDisplayedError", pokud se
                po přechodu na úvodní stránku nezobrazí přihlašovací formulář.
        """
        self.goToAddress()
        if self.findElement(By.ID, "buttonLogout"):
            logger.warning(
                "BaseSeleniumTestClass.login.stillLoggedIn", extra={"url": self.driver.current_url, "type": type}
            )
            self.logout()
            self.goToAddress()
        with WaitForPageLoad(self.driver):
            self.ElementClick(By.ID, "czech")

        if not self.wait_for(self.findElement, By.ID, "id_username"):
            logger.warning(
                "BaseSeleniumTestClass.login.loginFormNotFound", extra={"url": self.driver.current_url, "type": type}
            )
            raise Exception("LoginPageNotDisplayedError")
        self.driver.find_element(By.ID, "id_username").send_keys(self._username(type))
        self.driver.find_element(By.ID, "id_password").send_keys(self._password(type))
        with WaitForPageLoad(self.driver):
            self.ElementClick(By.CSS_SELECTOR, ".btn")

    def logout(self):
        """
        Provádí operaci logout.

        Odhlášení je POST formuláře s přesměrováním na úvodní stránku. Bez čekání na
        dokončení navigace může následné ``driver.get()`` request zrušit a session
        zůstane přihlášená.
        """
        with WaitForPageLoad(self.driver):
            self.ElementClick(By.ID, "buttonLogout")

    def goToAddress(self, rel_address="/"):
        """
        Provádí operaci goToAddress.

        :param rel_address: Textová hodnota `rel_address` používaná pro vyhledání, pojmenování nebo hlášení stavu.
        """
        port = self.server_thread.port
        self.driver.get(f"https://{settings.WEB_SERVER_ADDRESS}:{port}{rel_address}")

    def upload_file(self, file_path, file_name, mime="image/jpeg", timeout=30):
        """
        Metoda nahraje soubor do Dropzone.

        :param file_path: Parametr ``file_path`` se předává do volání ``open()``.
        :param file_name: Parametr ``file_name`` se předává do volání ``execute_async_script()``.
        :param mime: Parametr ``mime`` se předává do volání ``execute_async_script()``.
        :param timeout: Maximální doba čekání na dokončení uploadu v sekundách. Upload je celý
            round-trip na server (uložení souboru), takže při vytíženém test runneru trvá i
            desítky sekund; timeout skriptu je o 5 s delší, aby se stihla vrátit chybová hláška.

            :raises AssertionError: Vyvolá se při splnění podmínky ``result.get('status') != 'success'``.
        """
        with open(file_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        self.driver.set_script_timeout(timeout + 5)
        result = self.driver.execute_async_script(
            """
            const callback = arguments[arguments.length - 1];
            const selector = arguments[0];
            const name = arguments[1];
            const b64 = arguments[2];
            const mime = arguments[3];
            const timeoutMs = arguments[4];

            const safeCallback = (() => {
            let finished = false;
            return (payload) => {
                if (finished) return;
                finished = true;
                try { callback(payload); } catch (e) { /* swallow */ }
            };
            })();
            const fail = (msg, extra) => safeCallback({status:"error", message: msg, ...extra});
            if (!window.newDropzone) {
            fail("window.newDropzone is not defined");
            return;
            }
            const dz = window.newDropzone;
            // helper
            const b64toBlob = (b64Data, contentType="", sliceSize=512) => {
            const byteCharacters = atob(b64Data);
            const byteArrays = [];
            for (let offset = 0; offset < byteCharacters.length; offset += sliceSize) {
                const slice = byteCharacters.slice(offset, offset + sliceSize);
                const byteNumbers = new Array(slice.length);
                for (let i = 0; i < slice.length; i++) byteNumbers[i] = slice.charCodeAt(i);
                byteArrays.push(new Uint8Array(byteNumbers));
            }
            return new Blob(byteArrays, { type: contentType });
            };
            // Clean up handlers when done
            const cleanup = () => {
            dz.off("success", onSuccess);
            dz.off("error", onError);
            dz.off("queuecomplete", onQueueComplete);
            if (timeoutId) clearTimeout(timeoutId);
            };
            // Prefer queuecomplete (nejstabilnější), fallback na success
            let lastSuccessFile = null;
            const onSuccess = (file) => { lastSuccessFile = file; };
            const onQueueComplete = () => {
            cleanup();
            safeCallback({status:"success", name: lastSuccessFile && lastSuccessFile.name});
            };
            const onError = (file, msg, xhr) => {
            cleanup();
            let message = "";
            try {
                message = (typeof msg === "string") ? msg : JSON.stringify(msg);
            } catch (e) {
                message = String(msg);
            }
            safeCallback({
                status:"error",
                message,
                name: file && file.name,
                http: xhr && xhr.status
            });
            };
            dz.on("success", onSuccess);
            dz.on("queuecomplete", onQueueComplete);
            dz.on("error", onError);
            const timeoutId = setTimeout(() => {
            cleanup();
            // Stav souborů ve frontě říká, kde se to zaseklo (queued / uploading / success / error).
            let files = [];
            try {
                files = dz.files.map((f) => ({name: f.name, status: f.status, progress: f.upload && f.upload.progress}));
            } catch (e) { /* ignore */ }
            fail("Dropzone did not finish within internal timeout", {timeoutMs, files});
            }, timeoutMs);

            // Add file
            try {
            const blob = b64toBlob(b64, mime);
            const file = new File([blob], name, { type: mime });
            // pokud Dropzone není navázaný na selector, tak aspoň ověř element existuje
            const el = document.querySelector(selector);
            if (!el) {
                cleanup();
                fail("Dropzone element not found for selector", {selector});
                return;
            }
            dz.addFile(file);
            // pokud máte autoProcessQueue:false, je potřeba tohle:
            if (dz.options && dz.options.autoProcessQueue === false) {
                dz.processQueue();
            }
            } catch (e) {
            cleanup();
            fail("Exception while adding file", {exception: String(e)});
            }
            """,
            "#my-awesome-dropzone",
            file_name,
            b64,
            mime,
            timeout * 1000,
        )

        if result.get("status") != "success":
            raise AssertionError(f"Upload failed: {result}")

    def createFedoraRecord(self, ident_cely, user_name="archeolog"):
        """
        Provádí operaci createFedoraRecord.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``get_record_from_ident()``, ``debug()``.
        :param user_name: Parametr ``user_name`` předává se do volání ``get()``, ``_username()``.
        """
        try:
            record = get_record_from_ident(ident_cely)
            user = User.objects.get(email=self._username(user_name))
        except Http404 as err:
            record = None
            logger.debug(
                "BaseSeleniumTestClass.createFedoraRecord.not_found",
                extra={"ident_cely": ident_cely, "error": err},
            )
        if record and isinstance(record, ModelWithMetadata) or isinstance(record, User):
            try:
                fedora_transaction = FedoraTransaction(transaction_user=user)
                record.save_metadata(fedora_transaction)
                fedora_transaction.mark_transaction_as_closed()
            except FedoraError as err:
                logger.debug(
                    "BaseSeleniumTestClass.fedora_error.not_found",
                    extra={"ident_cely": ident_cely, "error": err},
                )

    def uploadFileToFedora(self, record, filename, user_name="archeolog"):
        """
        Nahraje do Fedory testovací soubor

        :param record: Parametr ``record`` předává se do volání ``get()``, ``save_binary_file()``, pracuje se s atributy ``vazba``, ``active_transaction``.
        :param filename: Parametr ``filename`` se předává do volání ``open()``.
        :param user_name: Parametr ``user_name`` předává se do volání ``get()``, ``_username()``.
        """
        user = User.objects.get(email=self._username(user_name))
        record = Soubor.objects.get(pk=record)
        related_record: ModelWithMetadata = record.vazba.navazany_objekt
        fedora_transaction = FedoraTransaction(transaction_user=user)
        record.active_transaction = fedora_transaction
        conn = FedoraRepositoryConnector(related_record, fedora_transaction)
        soubor_data = io.BytesIO()
        with open(filename, "rb") as file:
            content = file.read()
            soubor_data.write(content)

        soubor_data.seek(0)
        mimetype = Soubor.get_mime_types(soubor_data)
        soubor_data.seek(0)
        rep_bin_file = conn.save_binary_file(record.nazev, mimetype, soubor_data, True)
        record.path = rep_bin_file.url_without_domain
        record.size_mb = rep_bin_file.size_mb
        record.sha_512 = rep_bin_file.sha_512
        record.save()
        fedora_transaction.mark_transaction_as_closed()

    def odstran_elementy(self, root, ignorovane_tagy):
        """
        Rekurzivně odstraní ignorované tagy z XML stromu.

        :param root: Textový nebo strukturální vstup `root` používaný při sestavení nebo zpracování obsahu.
        :param ignorovane_tagy: Číselná hodnota ``ignorovane_tagy`` použitá při výpočtu nebo transformaci.
        """
        for elem in list(root):
            if elem.tag in ignorovane_tagy:
                typ = ignorovane_tagy[elem.tag]
                if typ == "xs:date":
                    elem.text = "2020-01-01"
                elif typ == "xs:dateTime":
                    elem.text = "2020-01-01T00:00:00+00:00"
            else:
                self.odstran_elementy(elem, ignorovane_tagy)

    def odstran_uuid_z_xml(self, element):
        """
        Rekurzivně odstraní UUID z textů a atributů XML elementu.

        :param element: Parametr ``element`` předává se do volání ``sub()``, pracuje se s atributy ``text``, ``tail``, ovlivňuje větvení podmínek.
        """
        # Nahraď v textu
        if element.text:
            element.text = self.UUID_REGEX.sub("UUID-REMOVED", element.text)
        if element.tail:
            element.tail = self.UUID_REGEX.sub("UUID-REMOVED", element.tail)

        # Nahraď v atributech
        for key, value in element.attrib.items():
            element.attrib[key] = self.UUID_REGEX.sub("UUID-REMOVED", value)

        # Rekurzivně pokračuj
        for child in element:
            self.odstran_uuid_z_xml(child)

    GENEROVANE_PDF_REGEX = re.compile(r"^oznameni_.+\.pdf$")

    def neutralizuj_generovana_pdf(self, root):
        """
        U souborů dynamicky generovaného oznámení (``oznameni_*.pdf``) nahradí ``size_mb`` a ``sha_512``
        pevnými hodnotami.

        PDF generuje ReportLab za běhu a jeho bajtová podoba závisí na prostředí (fonty, obrázky
        v záhlaví, verze knihovny), proto se velikost a hash liší mezi lokálním během a serverem.
        Obsah PDF se ověřuje zvlášť vykreslením v :meth:`porovnej_pdf_obsah`. Elementy se neodstraňují,
        aby XML zůstalo validní vůči XSD.

        :param root: Kořenový element XML, který se upravuje na místě.
        """
        ns = "{https://api.aiscr.cz/schema/amcr/2.2/}"
        for soubor in root.iter(f"{ns}soubor"):
            nazev = soubor.find(f"{ns}nazev")
            if nazev is None or not nazev.text or not self.GENEROVANE_PDF_REGEX.match(nazev.text):
                continue
            size_mb = soubor.find(f"{ns}size_mb")
            if size_mb is not None:
                size_mb.text = "0"
            sha_512 = soubor.find(f"{ns}sha_512")
            if sha_512 is not None:
                sha_512.text = "SHA512-REMOVED"

    def serad_xml_podle_tagu_a_obsahu(self, element):
        """
        Rekurzivně seřadí pouze sousední XML elementy se stejným tagem

        podle obsahu (pomocí _element_klic).
        Nezasahuje do pořadí různých typů elementů, čímž zachovává validitu vůči XSD.

        :param element: Parametr ``element`` předává se do volání ``len()``, ``append()``.
        """
        # Nejprve rekurze
        for child in element:
            self.serad_xml_podle_tagu_a_obsahu(child)

        nove_deti = []
        index = 0
        while index < len(element):
            current_tag = element[index].tag
            skupina = [element[index]]
            index += 1

            # Posbírá sousední elementy se stejným tagem
            while index < len(element) and element[index].tag == current_tag:
                skupina.append(element[index])
                index += 1

            # Pokud je víc než jeden, seřadíme
            if len(skupina) > 1:
                skupina.sort(key=self._element_klic)

            nove_deti.extend(skupina)

        element[:] = nove_deti

    def _element_klic(self, elem):
        """
               Provádí operaci element klic.

               :param elem: Parametr ``elem`` se předává do volání ``append()``, pracuje se s atributy ``tag``, ``text``, ovlivňuje větvení podmínek.
        :return: Výstup funkce odpovídající implementované logice.
        """
        hodnoty = [elem.tag]
        if elem.text:
            hodnoty.append(elem.text.strip())
        for pod in elem:
            if pod.text:
                hodnoty.append(pod.text.strip())
            for _, v in sorted(pod.attrib.items()):
                hodnoty.append(v.strip())
        return "|".join(hodnoty)

    def nahrad_element_id_rekurzivne(self, element, element_name):
        """
        Rekurzivně upraví všechny elementy <amcr:id> s textem 'element_name-XXX' na 'element_name-0000001'.

        Nezávislé na konkrétní verzi namespace.

        :param element: Parametr ``element`` pracuje se s atributy ``tag``, ``text``, ovlivňuje větvení podmínek.
        :param element_name: Parametr ``element_name`` předává se do volání ``startswith()``, ``nahrad_element_id_rekurzivne()``, ovlivňuje větvení podmínek.
        """
        # Zjisti namespace prefix 'amcr' z tagu
        if element.tag.endswith("id") and "}" in element.tag:
            lokalni_jmeno = element.tag.split("}", 1)[1]
            if lokalni_jmeno == "id" and element.text and element.text.startswith(f"{element_name}-"):
                element.text = f"{element_name}-0000001"

        # Rekurzivně zpracuj podřízené elementy
        for child in element:
            self.nahrad_element_id_rekurzivne(child, element_name)

    def xml_to_string_bez_ignorovanych_z_textu(self, xml_text, ignorovane_tagy, filename):
        """
        Načte XML z textového vstupu, odstraní ignorované tagy a vrátí serializovanou podobu.

        Proti schématu AMČR se validují jen metadata AMČR (kořen v jeho namespace); jiné XML,
        např. distribuce ve formátu ALTO, se jen normalizuje pro porovnání.

        :param xml_text: Parametr ``xml_text`` se předává do volání ``fromstring()``.
        :param ignorovane_tagy: Číselná hodnota ``ignorovane_tagy`` použitá při výpočtu nebo transformaci.
        :param filename: Parametr ``filename`` se předává do volání ``error()``.

            :return: Vrací proměnná ``text``.
        """
        parser = etree.XMLParser(remove_blank_text=True)
        root = etree.fromstring(xml_text, parser)
        ignorovane_tagy_trans = {}
        for key, item in ignorovane_tagy.items():
            ignorovane_tagy_trans.update({key.replace("amcr:", "{https://api.aiscr.cz/schema/amcr/2.2/}"): item})
        self.odstran_elementy(root, ignorovane_tagy_trans)
        self.odstran_uuid_z_xml(root)
        self.neutralizuj_generovana_pdf(root)
        self.nahrad_element_id_rekurzivne(root, "hist")
        self.nahrad_element_id_rekurzivne(root, "soub")
        self.serad_xml_podle_tagu_a_obsahu(root)
        if not root.tag.startswith("{https://api.aiscr.cz/schema/amcr/"):
            return etree.tostring(root, pretty_print=True, encoding="utf-8", xml_declaration=True)
        if BaseSeleniumTestClass.xmlschema is None:
            with open(DocumentGenerator.get_path_to_schema(), "rb") as f:
                parser = etree.XMLParser()
                parser.resolvers.add(LocalResolver())
                xmlschema_doc = etree.parse(f, parser)
                BaseSeleniumTestClass.xmlschema = etree.XMLSchema(xmlschema_doc)
        if not BaseSeleniumTestClass.xmlschema.validate(root):
            error_messages = "\n".join(
                f"Řádek {error.line}, sloupec {error.column}: {error.message}"
                for error in BaseSeleniumTestClass.xmlschema.error_log
            )
            logger.error(
                "BaseSeleniumTestClass.xml_to_string_bez_ignorovanych_z_textu.invalid_xml",
                extra={"file": filename, "value": error_messages},
            )

        text = etree.tostring(root, pretty_print=True, encoding="utf-8", xml_declaration=True)
        return text

    def porovnej_xml_bez_ignorovanych(self, vzorovy_soubor, vystupni_soubor, ignorovane_tagy, filename):
        """
        Porovná dva XML soubory po odstranění ignorovaných tagů.

        :param vzorovy_soubor: Parametr ``vzorovy_soubor`` se předává do volání ``xml_to_string_bez_ignorovanych_z_textu()``.
        :param vystupni_soubor: Parametr ``vystupni_soubor`` se předává do volání ``xml_to_string_bez_ignorovanych_z_textu()``.
        :param ignorovane_tagy: Číselná hodnota ``ignorovane_tagy`` použitá při výpočtu nebo transformaci.
        :param filename: Parametr ``filename`` se předává do volání ``xml_to_string_bez_ignorovanych_z_textu()``.

            :return: Vrací proměnná ``res``.
        """
        vzor = self.xml_to_string_bez_ignorovanych_z_textu(vzorovy_soubor, ignorovane_tagy, filename)
        vystup = self.xml_to_string_bez_ignorovanych_z_textu(vystupni_soubor, ignorovane_tagy, filename)
        res = vzor == vystup
        if res is False:
            logger.error(
                "BaseSeleniumTestClass.fedora_error.porovnej_xml_bez_ignorovanych",
                extra={"data": vystup},
            )
        return res

    def nahrad_base_uri_auto(self, graf, nova_base_uri="info:test-base/"):
        """
        Najde nejběžnější základní URI (hostname + prefix) v grafu a nahradí ho za `nova_base_uri`.

        :param graf: Parametr ``graf`` předává se do volání ``list()``, pracuje se s atributy ``remove``, ``add``.
        :param nova_base_uri: Parametr ``nova_base_uri`` se předává do volání ``URIRef()``, ``replace()``.
        """
        uri_counter = {}

        # Detekuj nejčastější base z URI
        for s, p, o in graf:
            for term in [s, o]:
                if isinstance(term, URIRef) and settings.FEDORA_SERVER_NAME in str(term):
                    parsed = urlparse(str(term))
                    if parsed.scheme and parsed.netloc:
                        base = f"{parsed.scheme}://{parsed.netloc}/"
                        uri_counter[base] = uri_counter.get(base, 0) + 1

        if not uri_counter:
            return  # žádné URI k nahrazení

        # Nejčastější base URI (např. http://192.168.1.27:8080/)
        puvodni_base = max(uri_counter, key=uri_counter.get)

        # Nahraď v grafech
        """
        nove_triples = []
        for s, p, o in list(graf):
            novy_s = URIRef(str(s).replace(puvodni_base, nova_base_uri)) if isinstance(s, URIRef) and str(s).startswith(puvodni_base) else s
            novy_o = URIRef(str(o).replace(puvodni_base, nova_base_uri)) if isinstance(o, URIRef) and str(o).startswith(puvodni_base) else o
            nove_triples.append((novy_s, p, novy_o))
            graf.remove((s, p, o))
        for t in nove_triples:
            graf.add(t)"""

        nove_triples = []
        for s, p, o in list(graf):
            novy_s = (
                URIRef(str(s).replace(puvodni_base, nova_base_uri))
                if isinstance(s, URIRef) and str(s).startswith(puvodni_base)
                else s
            )
            novy_o = o
            if isinstance(o, URIRef) and str(o).startswith(puvodni_base):
                novy_o = URIRef(str(o).replace(puvodni_base, nova_base_uri))
            elif isinstance(o, Literal) and str(o).startswith(puvodni_base):
                novy_o = Literal(str(o).replace(puvodni_base, nova_base_uri), datatype=o.datatype, lang=o.language)

            nove_triples.append((novy_s, p, novy_o))
            graf.remove((s, p, o))
        for t in nove_triples:
            graf.add(t)

    def odstran_predikaty(self, graf, predikaty_k_ignoru):
        """
        Provádí operaci odstran predikaty.

        Odstraní trojice podle predikátů (může být prefixed nebo plné URI).

        :param graf: Parametr ``graf`` předává se do volání ``list()``, pracuje se s atributy ``namespace_manager``, ``triples``.
        :param predikaty_k_ignoru: Číselná hodnota ``predikaty_k_ignoru`` použitá při výpočtu nebo transformaci.
        """
        for pred, typ in predikaty_k_ignoru.items():
            # Pokud je to string s dvojtečkou, pokusíme se ho expandovat jako CURIE (prefix:name)
            if ":" in pred and not pred.startswith("http"):
                try:
                    pred_uri = graf.namespace_manager.expand_curie(pred)
                except ValueError:
                    continue
            else:
                pred_uri = URIRef(pred)

            if typ == "xs:dateTime":
                new_obj = Literal("2020-01-01T00:00:00.000000Z", datatype=XSD.dateTime)
            elif typ == "xsd:long":
                new_obj = Literal(0, datatype=XSD.long)
            elif typ == "xsd:nonNegativeInteger":
                new_obj = Literal(0, datatype=XSD.nonNegativeInteger)
            elif typ == "urn:sha":
                fake_digest = "f" * 128
                new_obj = URIRef(f"urn:sha-512:{fake_digest}")
            else:
                continue

            for s, p, o in list(graf.triples((None, pred_uri, None))):
                graf.remove((s, p, o))
                graf.add((s, p, new_obj))

    def odstran_uuid_z_rdf(self, graf):
        """
        Projde RDF graf a nahradí výskyty UUID v URIRef i Literal hodnotách.

        :param graf: Parametr ``graf`` předává se do volání ``list()``, pracuje se s atributy ``remove``, ``add``.
        """
        nove_triples = []

        for s, p, o in list(graf):
            # Subjekt
            new_s = URIRef(self.UUID_REGEX.sub("UUID-REMOVED", str(s))) if isinstance(s, URIRef) else s
            # Objekt
            if isinstance(o, URIRef):
                new_o = URIRef(self.UUID_REGEX.sub("UUID-REMOVED", str(o)))
            elif isinstance(o, Literal) and isinstance(o.value, str):
                new_o = Literal(self.UUID_REGEX.sub("UUID-REMOVED", str(o)), datatype=o.datatype, lang=o.language)
            else:
                new_o = o

            # Zachováme predikát beze změny (většinou se UUID v predikátu nevyskytuje)
            nove_triples.append((new_s, p, new_o))
            graf.remove((s, p, o))

        for triple in nove_triples:
            graf.add(triple)

    def porovnej_rdf_obsah(self, aktualni_rdf, ocekavany_rdf, ignorovat_predikaty=None):
        """
        Provádí operaci porovnej rdf obsah.

        :param aktualni_rdf: Parametr ``aktualni_rdf`` se předává do volání ``parse()``.
        :param ocekavany_rdf: Číselná hodnota ``ocekavany_rdf`` použitá při výpočtu nebo transformaci.
        :param ignorovat_predikaty: Číselná hodnota ``ignorovat_predikaty`` použitá při výpočtu nebo transformaci.

            :return: Vrací proměnná ``res``.
        """
        g1 = Graph()
        g1.parse(data=aktualni_rdf, format="turtle")

        g2 = Graph()
        g2.parse(data=ocekavany_rdf, format="nt")

        if ignorovat_predikaty:
            self.odstran_predikaty(g1, ignorovat_predikaty)
            self.odstran_predikaty(g2, ignorovat_predikaty)

        self.nahrad_base_uri_auto(g1)
        self.nahrad_base_uri_auto(g2)

        self.odstran_uuid_z_rdf(g1)
        self.odstran_uuid_z_rdf(g2)
        res = g1.isomorphic(g2)
        if res is False:
            nt = g1.serialize(format="nt")
            # Seřadit řádky podle abecedy
            radky = sorted(line.strip() for line in nt.strip().splitlines() if line.strip())
            nt_stabilni = "\n".join(radky) + "\n"
            logger.error(
                "BaseSeleniumTestClass.fedora_error.porovnej_rdf_obsah",
                extra={"data": nt_stabilni},
            )
        return res

    def uprav_rdf_pred_ulozenim(self, rdf_input, ignorovat_predikaty=None):
        """
        Upraví rdf pred ulozenim.

        Načte RDF z textu nebo bytes, odstraní proměnlivé predikáty, base URI a UUID,
        a vrátí výstup jako serializovaný Turtle string.

        :param rdf_input: Parametr ``rdf_input`` se předává do volání ``parse()``.
        :param ignorovat_predikaty: Číselná hodnota ``ignorovat_predikaty`` použitá při výpočtu nebo transformaci.

            :return: Vrací výsledek volání ``encode()``.
        """
        g = Graph()
        g.parse(data=rdf_input, format="turtle")

        # Bezpečné odstranění predikátů
        if ignorovat_predikaty:
            self.odstran_predikaty(g, ignorovat_predikaty)

        # Nahradit base URI (IP adresu apod.)
        self.nahrad_base_uri_auto(g)

        # Odstranit UUID z URI a Literálů
        self.odstran_uuid_z_rdf(g)
        nt = g.serialize(format="nt")
        # Seřadit řádky podle abecedy
        radky = sorted(line.strip() for line in nt.strip().splitlines() if line.strip())
        nt_stabilni = "\n".join(radky) + "\n"
        return nt_stabilni.encode("utf-8")

    def najdi_base_uri(self, vsechny_retezce):
        """
        Najde nejčastější base URI ve všech string hodnotách (např. http://.../rest/)

        :param vsechny_retezce: Číselná hodnota ``vsechny_retezce`` použitá při výpočtu nebo transformaci.

            :return: Vrací hodnotu podle větve zpracování, typicky: None, vybranou hodnotu z kolekce.
        """
        prefixy = []
        for s in vsechny_retezce:
            if s.startswith("http"):
                # vezmeme např. až po /rest/
                parts = s.split("/")
                if len(parts) >= 4:
                    prefix = "/".join(parts[:4]) + "/"  # např. http://192.168.1.27:8080/rest/
                    prefixy.append(prefix)
        if not prefixy:
            return None
        return Counter(prefixy).most_common(1)[0][0]

    def sesbiraj_retezce(self, data):
        """
        Rekurzivně sesbírá všechny stringy z JSON dat.

        :param data: Kolekce ``data`` zpracovávaná touto funkcí.

            :return: Vrací proměnná ``hodnoty``.
        """
        hodnoty = []
        if isinstance(data, dict):
            for v in data.values():
                hodnoty.extend(self.sesbiraj_retezce(v))
        elif isinstance(data, list):
            for item in data:
                hodnoty.extend(self.sesbiraj_retezce(item))
        elif isinstance(data, str) and settings.FEDORA_SERVER_NAME in data:
            hodnoty.append(data)
        return hodnoty

    def nahrad_base_uri_v_json(self, data, puvodni_base, nova_base):
        """
        Rekurzivně nahradí base URI ve všech stringových hodnotách JSON objektu.

        :param data: JSON struktura (slovník, seznam nebo skalární hodnota) určená k úpravě.
        :param puvodni_base: Původní prefix URI, který se má ve stringových hodnotách nahradit.
        :param nova_base: Nový prefix URI, kterým se původní hodnota nahradí.

            :return: Vrací hodnotu podle větve zpracování, typicky: hodnotu podle větve zpracování, výsledek volání ``replace()``, proměnná ``data``.
        """
        if isinstance(data, dict):
            return {k: self.nahrad_base_uri_v_json(v, puvodni_base, nova_base) for k, v in data.items()}
        elif isinstance(data, list):
            return [self.nahrad_base_uri_v_json(item, puvodni_base, nova_base) for item in data]
        elif isinstance(data, str):
            return data.replace(puvodni_base, nova_base)
        else:
            return data

    def nahrad_base_uri_auto_json(self, data, nova_base="info:test-base/"):
        """
        Najde a nahradí nejčastější base URI v JSON string hodnotách.

        :param data: JSON struktura, ve které se má automaticky detekovat base URI.
        :param nova_base: Náhradní base URI použitá při přepisu nalezeného prefixu.

            :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``nahrad_base_uri_v_json()``, proměnná ``data``.
        """
        vsechny_str = self.sesbiraj_retezce(data)
        puvodni_base = self.najdi_base_uri(vsechny_str)
        if puvodni_base:
            return self.nahrad_base_uri_v_json(data, puvodni_base, nova_base)
        return data  # žádná změna

    def odstran_klice(self, data, klice_k_ignoraci):
        """
        Rekurzivně odstraní z JSON objektu všechny klíče uvedené v seznamu.

        :param data: JSON struktura, ve které se mají odstranit vybrané klíče.
        :param klice_k_ignoraci: Seznam klíčů, které mají být z výsledku odstraněny.

            :return: Vrací hodnotu podle větve zpracování, typicky: hodnotu podle větve zpracování, proměnná ``data``.
        """
        if isinstance(data, dict):
            return {k: self.odstran_klice(v, klice_k_ignoraci) for k, v in data.items() if k not in klice_k_ignoraci}
        elif isinstance(data, list):
            return [self.odstran_klice(item, klice_k_ignoraci) for item in data]
        else:
            return data

    def normalizuj_json(self, data):
        """
        Rekurzivně seřadí seznamy (pokud to jde) a klíče ve slovnících.

        :param data: JSON struktura určená k normalizaci před porovnáním.

            :return: Vrací hodnotu podle větve zpracování, typicky: hodnotu podle větve zpracování, výsledek volání ``sorted()``, proměnná ``normalizovane``.
        """
        if isinstance(data, dict):
            return {k: self.normalizuj_json(v) for k, v in sorted(data.items())}
        elif isinstance(data, list):
            normalizovane = [self.normalizuj_json(i) for i in data]
            try:
                return sorted(normalizovane, key=lambda x: json.dumps(x, sort_keys=True))
            except TypeError:
                # nelze seřadit (např. kombinace typů), ponecháme původní pořadí
                return normalizovane
        else:
            return data

    UUID_REGEX = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[1-5][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}", re.IGNORECASE)

    def odstran_uuid(self, data):
        """
        Rekurzivně nahradí UUID ve stringových hodnotách JSON objektu za placeholder.

        :param data: JSON struktura obsahující hodnoty s UUID identifikátory.

            :return: Vrací hodnotu podle větve zpracování, typicky: hodnotu podle větve zpracování, výsledek volání ``sub()``, proměnná ``data``.
        """
        if isinstance(data, dict):
            return {k: self.odstran_uuid(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self.odstran_uuid(item) for item in data]
        elif isinstance(data, str):
            return self.UUID_REGEX.sub("UUID-REMOVED", data)
        else:
            return data

    def json_uprav_pro_porovnani(self, json_text, klice_k_ignoraci=None):
        """
        Provádí operaci json uprav pro porovnani.

        :param json_text: Parametr ``json_text`` se předává do volání ``loads()``.
        :param klice_k_ignoraci: Parametr ``klice_k_ignoraci`` se předává do volání ``odstran_klice()``, ovlivňuje větvení podmínek.

            :return: Vrací proměnná ``json_obj``.
        """
        json_obj = json.loads(json_text)
        if klice_k_ignoraci:
            json_obj = self.odstran_klice(json_obj, klice_k_ignoraci)
        json_obj = self.nahrad_base_uri_auto_json(json_obj)
        json_obj = self.odstran_uuid(json_obj)
        json_obj = self.normalizuj_json(json_obj)
        return json_obj

    def porovnej_json_rovnost(self, vzor_json_text, vystup_json_text, klice_k_ignoraci=None):
        """
        Provádí operaci porovnej json rovnost.

        :param vzor_json_text: Parametr ``vzor_json_text`` se předává do volání ``json_uprav_pro_porovnani()``.
        :param vystup_json_text: Parametr ``vystup_json_text`` se předává do volání ``json_uprav_pro_porovnani()``, ``error()``.
        :param klice_k_ignoraci: Parametr ``klice_k_ignoraci`` se předává do volání ``json_uprav_pro_porovnani()``.

            :return: Vrací proměnná ``res``.
        """
        json_vzor = self.json_uprav_pro_porovnani(vzor_json_text, klice_k_ignoraci)
        json_vystup = self.json_uprav_pro_porovnani(vystup_json_text, klice_k_ignoraci)

        res = json_vzor == json_vystup
        if res is False:
            logger.error(
                "BaseSeleniumTestClass.fedora_error.porovnej_json_rovnost",
                extra={"data": vystup_json_text},
            )
        return res

    def getTime(self):
        """
        Provádí operaci getTime.

        :return: Vrací proměnná ``t``.
        """
        if os.name == "nt":
            self.wait(1.5)
        t = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        if os.name == "nt":
            self.wait(1.5)
        return t

    def wait_for_select2_results(self):
        """Provádí operaci wait for select2 results."""
        self.driver.set_script_timeout(6)
        try:
            self.driver.find_element(By.CSS_SELECTOR, ".loading-results")
            self.driver.execute_async_script("""
var done = arguments[0];
var $ = window.jQuery || (typeof django !== 'undefined' && django.jQuery);
if (!$) {
    done("no jQuery");
    return;
}
$(document).one('ajaxSuccess', function(event, xhr, settings) {
done("ok");
});
""")
        except Exception:
            pass


class CoreSeleniumTest(BaseSeleniumTestClass):
    """Implementuje komponentu ``CoreSeleniumTest`` v rámci aplikace."""

    def test_001_core_001(self):
        """
        Test 001 Přihlášení do AMČR

        Testuje přihlášení uživatele.

        Role:
        Archeolog

        TestData:
        uživatelské jméno a heslo

        Steps:
        1. Vyplnění formuláře na titulní stránce

        Expected:
        1. Uživatel je přesměrován na stránku s titulkem AMČR Homepage
        """
        logger.info("CoreSeleniumTest.test_core_001.start")
        self.login()
        self.assertEqual(self.driver.title, "AMČR Homepage")
        logger.info("CoreSeleniumTest.test_core_001.end")
