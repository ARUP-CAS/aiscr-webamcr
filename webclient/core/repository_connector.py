import hashlib
import io
import logging
import os
import re
import threading
from abc import ABC
from datetime import datetime, timezone
from email.message import Message
from enum import Enum
from io import BytesIO
from typing import Optional, Union

import requests
from core.connectors import RedisConnector
from core.distribution_names import (
    IMPLICIT_DISTRIBUTION_NAMES,
    has_unsafe_distribution_segments,
    is_reserved_distribution_name,
    normalize_distribution_name,
)
from core.image_dimensions import draft_for_thumbnail, open_for_thumbnail
from core.log_middleware import LogMiddleware
from core.utils import get_mime_type
from django.conf import settings
from pdf2image import convert_from_bytes
from PIL import ImageOps
from requests.adapters import HTTPAdapter
from requests.auth import HTTPBasicAuth
from xml_generator.generator import DocumentGenerator
from xml_generator.models import ModelWithMetadata

from redis import ResponseError

logger = logging.getLogger(__name__)

#: Maximální hrana malého náhledu v pixelech (``Image.thumbnail`` zachovává poměr stran
#: a obrázek **nikdy nezvětšuje**, takže menší předloha si rozměr podrží).
THUMB_MAX_PX = 100

#: Totéž pro velký náhled. Obě hodnoty byly dřív schované ve výrazu
#: ``(1 + large * 7) * 100``; jako konstanty na ně může odkazovat i test, který hlídá
#: rozměry předgenerovaných placeholder náhledů (review PR #4262).
THUMB_LARGE_MAX_PX = 800


def _build_fedora_adapter() -> HTTPAdapter:
    """
    Sestaví ``HTTPAdapter`` se sdíleným connection poolem pro Fedora repozitář.

    HTTP keep-alive a sdružený pool socketů zásadně sníží počet otevíraných TCP
    spojení (a tedy i tlak na efemerální porty pod paralelní zátěží). Adapter
    se proto **sdílí napříč vlákny** – ``urllib3.PoolManager`` pod ním je
    thread-safe a pool zůstane jeden pro celý proces. Kdyby si každé vlákno
    stavělo vlastní adapter, násobil by se i pool a smysl sdružování socketů
    by se ztratil.

    :return: Nakonfigurovaná ``HTTPAdapter`` instance.
    """
    pool_size = getattr(settings, "FEDORA_HTTP_POOL_SIZE", 50)
    return HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, pool_block=True)


#: Sdílené adaptery – drží connection pool společný pro všechna vlákna.
_fedora_adapter = _build_fedora_adapter()

#: Úložiště session per vlákno. ``requests.Session`` **není** thread-safe:
#: nese mutable stav, především cookie jar. Fedora (Tomcat + Shiro) si po
#: přihlášení ukládá subjekt do servletové session a vrací cookie
#: ``JSESSIONID``; při sdílené session si vlákna můžou tuhle cookie navzájem
#: přepsat a request pak odejde s identifikátorem session, kterou Shiro už
#: nemusí uznat. ``generate_metadata --workers`` posílá requesty právě
#: z několika vláken najednou, proto má každé vlastní session.
_thread_local = threading.local()


def _build_fedora_session() -> requests.Session:
    """
    Sestaví ``requests.Session`` napojenou na sdílený connection pool.

    Požadavky přes tuto session posílá dispečer s ``verify=False`` záměrně: Fedora běží v interní
    síti a na produkci se volá přes HTTP (viz ``docs/source/02_instalace_nasazeni/fedora_repository.rst``).

    :return: Nakonfigurovaná ``requests.Session`` instance.
    """
    session = requests.Session()
    session.mount("http://", _fedora_adapter)
    session.mount("https://", _fedora_adapter)
    return session


def _get_fedora_session(*, admin: bool = False) -> requests.Session:
    """
    Vrátí Fedora session pro aktuální vlákno a zadanou identitu.

    Session se **nesmí** sdílet napříč identitami, jinak by cookie
    ``JSESSIONID`` přenesla do admin požadavku subjekt přihlášený jako
    ``FEDORA_USER``. Mazání tombstone (viz ``_delete_link``) pak skončí na
    HTTP 403, protože role ``fedoraUser`` na něj nemá právo. Každá dvojice
    (vlákno, identita) má proto vlastní session; connection pool je společný.

    :param admin: ``True`` pro identitu ``FEDORA_ADMIN_USER``, jinak ``FEDORA_USER``.
    :return: Session příslušná aktuálnímu vláknu a identitě.
    """
    atribut = "admin_session" if admin else "session"
    session = getattr(_thread_local, atribut, None)
    if session is None:
        session = _build_fedora_session()
        setattr(_thread_local, atribut, session)
    return session


class FedoraValidationError(Exception):
    """Implementuje komponentu ``FedoraValidationError`` v rámci aplikace."""

    pass


class FedoraError(Exception):
    """Implementuje komponentu ``FedoraError`` v rámci aplikace."""

    def __init__(self, url, message, code, headers=None, fedora_transaction=None):
        """
        Inicializuje FedoraError výjimku.

        :param url: URL Fedora serveru.
        :param message: Chybová zpráva.
        :param code: HTTP kód chyby.
        :param headers: HTTP hlavičky odpovědi.
        :param fedora_transaction: Aktivní transakce Fedora.
        """
        self.url = url
        self.message = message
        self.code = code
        self.headers = headers
        self.fedora_transaction: FedoraTransaction = fedora_transaction
        # Transakce vytvořená bez hlavního záznamu (``FedoraTransaction()``) nemá ``main_record``.
        self.ident_cely: str = getattr(getattr(fedora_transaction, "main_record", None), "ident_cely", None)
        self.redirect = fedora_transaction.redirect_on_error if fedora_transaction else None
        self.redirect_url = self.fedora_transaction.redirect_url if fedora_transaction else None
        super().__init__(self.message)


class FedoraUpdatedByAnotherTransactionError(FedoraError):
    """Implementuje komponentu ``FedoraUpdatedByAnotherTransactionError`` v rámci aplikace."""

    pass


class FedoraBinaryFileAlreadyDeletedError(FedoraError):
    """
    Mazaný binární soubor ve Fedoře už neexistuje, typicky proto, že ho mezitím smazal souběžný požadavek.

    Vyvolá ji ``_send_request`` u požadavků na smazání binárního souboru, pokud Fedora odpoví
    chybou a následný ověřovací dotaz mimo transakci potvrdí, že zdroj vrací 404 nebo 410.
    """

    pass


class IdentChangeFedoraError(Exception):
    """Implementuje komponentu ``IdentChangeFedoraError`` v rámci aplikace."""

    pass


class FedoraNoResponseError(FedoraError):
    """Implementuje komponentu ``FedoraNoResponseError`` v rámci aplikace."""

    pass


class RepositoryBinaryFile:
    """Implementuje komponentu ``RepositoryBinaryFile`` v rámci aplikace."""

    @staticmethod
    def get_url_without_domain(url):
        """
        Vrací url without domain.

        :param url: Parametr ``url`` se předává do volání ``join()``, pracuje se s atributy ``split``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``join()``.
        """
        return "/".join(url.split("/")[3:])

    @property
    def url_without_domain(self):
        """
        Vrací URL bez domény.

        :return: URL bez předsazené domény.
        """
        return self.get_url_without_domain(self.url)

    @property
    def uuid(self):
        """
        Vrátí UUID souboru.

        :return: UUID souboru.
        """
        return self.url.split("/")[-1]

    def _calculate_sha_512(self):
        """
        Vypočítá SHA-512 hash souboru.

        :return: None
        """
        data = self.content.read()
        sha_512 = hashlib.sha512(data).hexdigest()
        self.content.seek(0)
        self.sha_512 = sha_512

    @property
    def size_mb(self):
        """
        Vrátí velikost v MB.

        :return: Velikost souboru v MB.
        """
        return self.size / 1024**2

    @property
    def mime_type(self):
        """
        Vrátí MIME type souboru.

        :return: MIME type nebo None.
        """
        if self.filename is not None:
            return get_mime_type(self.filename)

    def __init__(self, url: str, content: io.BytesIO, filename: Union[str, None] = None):
        """
        Inicializuje instanci třídy.

        :param url: Parametr ``url`` slouží jako vstup pro logiku funkce ``__init__``.
        :param content: Textový nebo strukturální vstup `content` používaný při sestavení nebo zpracování obsahu.
        :param filename: Parametr ``filename`` slouží jako vstup pro logiku funkce ``__init__``.
        """
        self.url = url
        self.content = content
        self.filename = filename
        self.size = content.getbuffer().nbytes
        # Náhledy zapsané při uložení obsahu — dvojice ``(distribuce, aktualizace)`` pro
        # ``Soubor.zaznamenej_distribuce()``. Historii nelze zapsat už při zápisu do Fedory,
        # protože při vkládání souboru ještě neexistuje řádek ``Soubor``, ke kterému patří.
        self.thumb_writes: list = []
        # MIME type stored with the content in Fedora; only filled when read from the repository.
        self.content_type: Optional[str] = None
        self.content.seek(0)
        self._calculate_sha_512()


class FedoraRequestType(Enum):
    # dotazy, které mění data ve Fedoře
    """Implementuje komponentu ``FedoraRequestType`` v rámci aplikace."""
    CREATE_CONTAINER = 2
    CREATE_LINK = 3
    CREATE_METADATA = 4
    UPDATE_METADATA = 5
    CREATE_BINARY_FILE_CONTAINER = 7
    CREATE_BINARY_FILE = 9
    CREATE_BINARY_FILE_CONTENT = 10
    CREATE_BINARY_FILE_THUMB = 11
    UPDATE_BINARY_FILE_CONTENT = 13
    DELETE_CONTAINER = 15
    DELETE_TOMBSTONE = 16
    RECORD_DELETION_MOVE_MEMBERS = 17
    RECORD_DELETION_ADD_MARK = 18
    CHANGE_IDENT_CONNECT_RECORDS_2 = 20
    CHANGE_IDENT_CONNECT_RECORDS_4 = 22
    DELETE_LINK_CONTAINER = 23
    DELETE_LINK_TOMBSTONE = 24
    DELETE_BINARY_FILE = 25
    DELETE_BINARY_FILE_COMPLETELY = 26
    CONNECT_DELETED_RECORD_1 = 28
    CONNECT_DELETED_RECORD_2 = 29
    CONNECT_DELETED_RECORD_3 = 30
    CONNECT_DELETED_RECORD_4 = 31
    UPDATE_BINARY_FILE_CONTENT_THUMB = 33
    CREATE_BINARY_FILE_THUMB_LARGE = 34
    UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE = 36
    CHANGE_IDENT_CONNECT_RECORDS_5 = 38
    CHANGE_IDENT_CONNECT_RECORDS_6 = 39
    METADATA_UPDATE_RDF_DATA = 40
    FILE_CONTENT_UPDATE_RDF_DATA = 41
    THUMB_CONTENT_UPDATE_RDF_DATA = 42
    THUMB_LARGE_CONTENT_UPDATE_RDF_DATA = 43
    BINARY_FILE_CHILD_UPDATE_RDF_DATA = 44
    # Alternative distributions and paradata; paradata reuse these types with a path under ``paradata/``.
    CREATE_DISTRIBUTION_CONTAINER = 45
    CREATE_DISTRIBUTION_CONTENT = 46
    UPDATE_DISTRIBUTION_CONTENT = 47
    DELETE_DISTRIBUTION = 48
    DISTRIBUTION_CONTENT_UPDATE_RDF_DATA = 49

    # dotazy, které nemění Fedoru
    GET_CONTAINER = 1001
    GET_METADATA = 1006
    GET_BINARY_FILE_CONTAINER = 1008
    GET_BINARY_FILE_CONTENT = 1012
    GET_LINK = 1014
    GET_DELETED_LINK = 1027
    GET_BINARY_FILE_CONTENT_THUMB = 1032
    GET_BINARY_FILE_CONTENT_THUMB_LARGE = 1035
    GET_TOMBSTONE = 1037
    GET_METADATA_HISTORIE = 1038
    GET_BINARY_FILE_CONTENT_HISTORIE = 1039
    GET_METADATA_VERSION = 1040
    GET_BINARY_FILE_METADATA_VERSION = 1041
    GET_BINARY_FILE_CHILDREN = 1042
    GET_BINARY_FILE_CHILD_RDF = 1043
    GET_DISTRIBUTION_CONTAINER = 1044
    GET_DISTRIBUTION_CONTENT = 1045
    GET_DISTRIBUTION_METADATA = 1046
    GET_DISTRIBUTION_HISTORIE = 1047


#: Hlavička ``Link`` vynucující uložení obsahu jako binárního zdroje i u RDF MIME typů (JSON-LD, Turtle).
NON_RDF_SOURCE_LINK: str = '<http://www.w3.org/ns/ldp#NonRDFSource>; rel="type"'

#: Typy požadavků, které Fedora povolí jen roli ``fedoraAdmin`` (mazání kontejnerů a tombstone).
#: Patří sem i zakládání distribucí: posílá se s ``Overwrite-Tombstone`` a přepsání tombstonu
#: po dřívějším smazání distribuce Fedora běžnému uživateli odmítne stavem 403.
_ADMIN_REQUEST_TYPES = frozenset(
    {
        FedoraRequestType.DELETE_CONTAINER,
        FedoraRequestType.DELETE_TOMBSTONE,
        FedoraRequestType.DELETE_LINK_CONTAINER,
        FedoraRequestType.DELETE_LINK_TOMBSTONE,
        FedoraRequestType.CONNECT_DELETED_RECORD_3,
        FedoraRequestType.CONNECT_DELETED_RECORD_4,
        FedoraRequestType.CREATE_DISTRIBUTION_CONTAINER,
        FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
    }
)

#: Požadavky, které do Fedory posílají obsah binárního souboru. Fedora odpoví až po uložení
#: a ověření digestu celého souboru, proto mají delší read timeout (#4454).
_CONTENT_REQUEST_TYPES = frozenset(
    {
        FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
        FedoraRequestType.CREATE_BINARY_FILE_THUMB,
        FedoraRequestType.CREATE_BINARY_FILE_THUMB_LARGE,
        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT,
        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB,
        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE,
        FedoraRequestType.UPDATE_DISTRIBUTION_CONTENT,
        FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
    }
)


def _get_fedora_timeout(content: bool = False, read_only: bool = False) -> tuple[float, float]:
    """
    Vrátí timeout ``(connect, read)`` pro požadavek do Fedory.

    :param content: ``True`` pro přenos obsahu binárního souboru nebo commit transakce,
        kde se použije ``FEDORA_CONTENT_READ_TIMEOUT``.
    :param read_only: ``True`` pro GET mimo transakci (čtení pro zobrazení nebo stažení),
        kde se použije kratší ``FEDORA_GET_READ_TIMEOUT``. Jinak platí ``FEDORA_READ_TIMEOUT``.
    :return: Dvojice ``(connect, read)`` v sekundách pro parametr ``timeout`` knihovny ``requests``.
    """
    if content:
        read_timeout = settings.FEDORA_CONTENT_READ_TIMEOUT
    elif read_only:
        read_timeout = settings.FEDORA_GET_READ_TIMEOUT
    else:
        read_timeout = settings.FEDORA_READ_TIMEOUT
    return settings.FEDORA_CONNECT_TIMEOUT, read_timeout


#: Typy požadavků na smazání binárního souboru, u kterých se chybová odpověď ověřuje,
#: zda soubor mezitím nesmazal souběžný požadavek (issue #4174).
_BINARY_FILE_DELETE_REQUEST_TYPES = frozenset(
    {
        FedoraRequestType.DELETE_BINARY_FILE,
        FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY,
    }
)


class FedoraRepositoryConnector:
    """Implementuje komponentu ``FedoraRepositoryConnector`` v rámci aplikace."""

    def __init__(self, record, transaction=None, skip_container_check=True):
        """
        Inicializuje instanci třídy.

        :param record: Parametr ``record`` předává se do volání ``debug()``, pracuje se s atributy ``ident_cely``.
        :param transaction: Parametr ``transaction`` se předává do volání ``isinstance()``, ``FedoraTransaction()``, pracuje se s atributy ``uid``, ``main_record``, ``override_tombstone``, ovlivňuje větvení podmínek.
        :param skip_container_check: Parametr ``skip_container_check`` slouží jako vstup pro logiku funkce ``__init__``.
        """
        from core.models import ModelWithMetadata
        from uzivatel.models import User

        record: ModelWithMetadata
        self.record = record
        if isinstance(transaction, FedoraTransaction):
            self.transaction_uid = transaction.uid
        elif isinstance(transaction, str):
            self.transaction_uid = transaction
            transaction = FedoraTransaction(uid=transaction)
        else:
            self.transaction_uid = None
        self.restored_container = False
        self.skip_container_check = skip_container_check
        self.transaction = transaction
        if transaction and not transaction.main_record:
            transaction.main_record = record
        if isinstance(self.transaction, FedoraTransaction) and isinstance(self.transaction.transaction_user, User):
            self.user = self.transaction.transaction_user.ident_cely
        else:
            self.user = LogMiddleware.get_user_id()
        logger.debug(
            "core_repository_connector.__init__.end",
            extra={
                "transaction": self.transaction_uid,
                "ident_cely": record.ident_cely,
            },
        )

    @property
    def override_tombstone(self) -> bool:
        """Vrací hodnotu ``override_tombstone`` z navázané transakce; bez transakce ``False``.

        Jediným zdrojem pravdy je ``BaseFedoraTransaction.override_tombstone``; connector
        tuto vlastnost pouze čte. Důvod: ``run_data_import`` neinstanciuje connectory přímo
        (vznikají uvnitř signálů a ``ModelWithMetadata`` metod), ale transakci propaguje
        do všech volání, takže nastavením příznaku jen na transakci ovlivní všechny
        downstream connectory automaticky.

        :return: ``True``, pokud má navázaná transakce nastaveno ``override_tombstone=True``;
            v ostatních případech (včetně absence transakce) ``False``.
        """
        return self.transaction.override_tombstone if self.transaction else False

    def _get_model_name(self):
        """
        Vrací model name.

        :return: Načtená data odpovídající zadaným vstupům.
        """
        class_name = self.record.__class__.__name__
        return {
            "Adb": "adb",
            "ArcheologickyZaznam": "archeologicky_zaznam",
            "Dokument": "dokument",
            "ExterniZdroj": "ext_zdroj",
            "Heslar": "heslo",
            "Let": "let",
            "Organizace": "organizace",
            "Osoba": "osoba",
            "Pian": "pian",
            "Projekt": "projekt",
            "RuianKatastr": "ruian_katastr",
            "RuianKraj": "ruian_kraj",
            "RuianOkres": "ruian_okres",
            "SamostatnyNalez": "samostatny_nalez",
            "User": "uzivatel",
        }.get(class_name)

    def _get_creator_rdf_data(self):
        """
        Vrací rdf inset data.

        :return: Načtená data odpovídající zadaným vstupům.
        """
        return f"""PREFIX dcterms: <http://purl.org/dc/terms/>
DELETE WHERE {{ <> dcterms:creator ?oldCreator .}};
INSERT DATA {{ <> dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> .}};"""

    def _get_creator(self, url, only_uri=False):
        """
        Vrací creator.

        :param url: Parametr ``url`` se předává do volání ``_send_request()``.
        :return: Načtená data odpovídající zadaným vstupům.

            :param only_uri: Parametr ``only_uri`` ovlivňuje větvení podmínek.
        """
        headers = {"Accept": "text/turtle"}
        r = self._send_request(url, FedoraRequestType.GET_METADATA, headers=headers)
        if r.status_code != 200:
            return None
        # Může být dcterms:creator "U-123" nebo dcterms:creator <info:fedora/AMCR/record/U-123>
        if only_uri:
            pattern = re.compile(
                r"dcterms:creator\s+<([^>]+)>",
                re.MULTILINE,
            )
            match = pattern.search(r.text)
            if not match:
                return None
            value = match.group(1)
        else:
            pattern = re.compile(
                r'dcterms:creator\s+(?:"([^"]+)"|<([^>]+)>)',
                re.MULTILINE,
            )
            match = pattern.search(r.text)
            if not match:
                return None
            value = match.group(1) or match.group(2)

        if "/" in value:
            return value.rstrip("/").split("/")[-1]
        return value.strip()

    def _update_creator(self, request_type: FedoraRequestType, uuid=None, ident_cely=None, path=None):
        """
        Aktualizuje creator.

        :param request_type: Parametr ``request_type`` předává se do volání ``_get_request_url()``, ``_send_request()``.
        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_get_request_url()``.
        :param path: Relativní cesta distribuce nebo paradat pod kontejnerem souboru.
        :return: Textová reprezentace UID transakce.
        """
        url = self._get_request_url(request_type, uuid=uuid, ident_cely=ident_cely, path=path)
        existing_creator = self._get_creator(url, only_uri=True)
        if existing_creator != self.user:
            self._send_request(
                url,
                request_type,
                headers={"Content-Type": "application/sparql-update"},
                data=self._get_creator_rdf_data(),
            )

    @staticmethod
    def get_base_url():
        """
        Vrací base url.

        :return: Vrací hodnotu podle větve zpracování.
        """
        return (
            f"{settings.FEDORA_PROTOCOL}://{settings.FEDORA_SERVER_HOSTNAME}:{settings.FEDORA_PORT_NUMBER}/rest/"
            f"{settings.FEDORA_SERVER_NAME}"
        )

    def _get_request_url(
        self, request_type: FedoraRequestType, *, uuid=None, ident_cely=None, path=None
    ) -> Optional[str]:
        """
        Vrací request url.

        :param request_type: Parametr ``request_type`` předává se do volání ``error()``, ovlivňuje větvení podmínek.
        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
        :param ident_cely: Parametr ``ident_cely`` ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param path: Relativní cesta pod kontejnerem souboru (např. ``ocr/alto-xml`` nebo
            ``paradata/ocr/alto-xml``). I u typů ``CREATE_*`` jde o cestu zakládaného zdroje, protože
            se distribuce zakládají PUTem přímo na cílovou URL.
        :return: Načtená data odpovídající zadaným vstupům.
        """
        base_url = self.get_base_url()
        if request_type == FedoraRequestType.CREATE_CONTAINER:
            return f"{base_url}/record/"
        elif request_type in (
            FedoraRequestType.GET_CONTAINER,
            FedoraRequestType.CREATE_METADATA,
            FedoraRequestType.CREATE_BINARY_FILE_CONTAINER,
            FedoraRequestType.DELETE_CONTAINER,
            FedoraRequestType.RECORD_DELETION_MOVE_MEMBERS,
            FedoraRequestType.CONNECT_DELETED_RECORD_1,
            FedoraRequestType.CONNECT_DELETED_RECORD_2,
        ):
            return f"{base_url}/record/{self.record.ident_cely}"
        elif request_type == FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_6:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}"
        elif request_type in (FedoraRequestType.CREATE_LINK,):
            return f"{base_url}/model/{self._get_model_name()}/member"
        elif request_type in (
            FedoraRequestType.GET_LINK,
            FedoraRequestType.DELETE_LINK_CONTAINER,
        ):
            return (
                f"{base_url}/model/{self._get_model_name()}/member/"
                f"{ident_cely if ident_cely else self.record.ident_cely}"
            )
        elif request_type in (
            FedoraRequestType.UPDATE_METADATA,
            FedoraRequestType.GET_METADATA,
        ):
            return f"{base_url}/record/{self.record.ident_cely}/metadata"
        elif request_type == FedoraRequestType.METADATA_UPDATE_RDF_DATA:
            return f"{base_url}/record/{self.record.ident_cely}/metadata/fcr:metadata"
        elif request_type == FedoraRequestType.GET_METADATA_HISTORIE:
            return f"{base_url}/record/{self.record.ident_cely}/metadata/fcr:versions"
        elif request_type == FedoraRequestType.GET_METADATA_VERSION:
            return f"{base_url}/record/{self.record.ident_cely}/metadata/fcr:metadata/fcr:versions"
        elif request_type == FedoraRequestType.GET_BINARY_FILE_METADATA_VERSION:
            return f"{base_url}/record/{self.record.ident_cely}/file/{uuid}/orig/fcr:metadata/fcr:versions"
        elif request_type == FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/orig/fcr:versions"
        elif request_type in (
            FedoraRequestType.GET_BINARY_FILE_CONTAINER,
            FedoraRequestType.CREATE_BINARY_FILE,
        ):
            return f"{base_url}/record/{self.record.ident_cely}/file"
        elif request_type in (
            FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
            FedoraRequestType.DELETE_BINARY_FILE,
            FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY,
            FedoraRequestType.CREATE_BINARY_FILE_THUMB,
            FedoraRequestType.CREATE_BINARY_FILE_THUMB_LARGE,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}"
        elif request_type in (
            FedoraRequestType.GET_BINARY_FILE_CONTENT,
            FedoraRequestType.UPDATE_BINARY_FILE_CONTENT,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/orig"
        elif request_type == FedoraRequestType.FILE_CONTENT_UPDATE_RDF_DATA:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/orig/fcr:metadata"
        elif request_type in (
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
            FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/thumb"
        elif request_type == FedoraRequestType.THUMB_CONTENT_UPDATE_RDF_DATA:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/thumb/fcr:metadata"
        elif request_type in (
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
            FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/thumb-large"
        elif request_type == FedoraRequestType.THUMB_LARGE_CONTENT_UPDATE_RDF_DATA:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/thumb-large/fcr:metadata"
        elif request_type in (
            FedoraRequestType.CREATE_DISTRIBUTION_CONTAINER,
            FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
            FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
            FedoraRequestType.UPDATE_DISTRIBUTION_CONTENT,
            FedoraRequestType.DELETE_DISTRIBUTION,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/{path}"
        elif request_type == FedoraRequestType.GET_DISTRIBUTION_HISTORIE:
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/{path}/fcr:versions"
        elif request_type in (
            FedoraRequestType.DISTRIBUTION_CONTENT_UPDATE_RDF_DATA,
            FedoraRequestType.GET_DISTRIBUTION_METADATA,
        ):
            ident_cely = ident_cely if ident_cely else self.record.ident_cely
            return f"{base_url}/record/{ident_cely}/file/{uuid}/{path}/fcr:metadata"
        elif request_type == FedoraRequestType.DELETE_TOMBSTONE:
            return f"{base_url}/record/{self.record.ident_cely}/fcr:tombstone"
        elif request_type == FedoraRequestType.DELETE_LINK_TOMBSTONE:
            return (
                f"{base_url}/model/{self._get_model_name()}/member/"
                f"{ident_cely if ident_cely else self.record.ident_cely}/fcr:tombstone"
            )
        elif request_type in (
            FedoraRequestType.RECORD_DELETION_ADD_MARK,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_4,
        ):
            return f"{base_url}/model/deleted/member"
        elif request_type in (
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_2,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_5,
        ):
            if ident_cely:
                return f"{base_url}/record/{ident_cely}"
            else:
                return f"{base_url}/record/{self.record.ident_cely}"
        elif request_type in (
            FedoraRequestType.GET_DELETED_LINK,
            FedoraRequestType.CONNECT_DELETED_RECORD_3,
        ):
            if ident_cely:
                return f"{base_url}/model/deleted/member/{ident_cely}"
            else:
                return f"{base_url}/model/deleted/member/{self.record.ident_cely}"
        elif request_type in (FedoraRequestType.CONNECT_DELETED_RECORD_4,):
            if ident_cely:
                return f"{base_url}/model/deleted/member/{ident_cely}/fcr:tombstone"
            else:
                return f"{base_url}/model/deleted/member/{self.record.ident_cely}/fcr:tombstone"
        logger.error(
            "core_repository_connector._get_request_url.not_implemented",
            extra={"request_type": request_type},
        )

    def _get_binary_file_container_url(self, uuid, ident_cely=None):
        """
        Sestaví URL kontejneru binárního souboru ``{base}/record/{ident_cely}/file/{uuid}``.

        Jediné místo, odkud se odvozuje URL předávané do ``RepositoryBinaryFile`` a tím i hodnota
        ``Soubor.path`` (``url_without_domain``). Autorita (schéma, host, port) se bere vždy z nastavení
        přes ``get_base_url()``, nikdy z odpovědi Fedory.

        :param uuid: UUID binárního souboru ve Fedoře.
        :param ident_cely: Identifikátor záznamu, pod kterým soubor leží; bez zadání ``self.record.ident_cely``.
        :return: Absolutní URL kontejneru binárního souboru.
        """
        return self._get_request_url(
            FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
            uuid=uuid,
            ident_cely=ident_cely,
        )

    def _create_binary_file_resource(self) -> tuple[str, str]:
        """
        Vytvoří ve Fedoře prázdný kontejner binárního souboru a vrátí jeho UUID a URL.

        UUID se převezme z URI, které vrátí Fedora; URL se pak sestaví přes
        ``_get_binary_file_container_url``, aby se ``Soubor.path`` shodoval s ostatními cestami
        (``get_binary_file``, ``update_binary_file``). Porovnává se jen cesta bez autority - jinou
        autoritu (např. Fedora za proxy) toleruje. Pokud Fedora vytvořila zdroj na jiné cestě,
        vyvolá ``FedoraError``, aby se do ``Soubor.path`` nezapsala neexistující cesta.

        :return: Dvojice ``(uuid, container_url)``.
        :raises FedoraError: Pokud se cesta vrácená Fedorou liší od sestavené cesty kontejneru.
        """
        url = self._get_request_url(FedoraRequestType.CREATE_BINARY_FILE)
        headers = {
            "Content-Type": "text/turtle",
        }
        rdf = f"@prefix dcterms: <http://purl.org/dc/terms/> . <> dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
        result = self._send_request(url, FedoraRequestType.CREATE_BINARY_FILE, headers=headers, data=rdf)
        fedora_url = result.text.strip()
        uuid = fedora_url.split("/")[-1]
        container_url = self._get_binary_file_container_url(uuid)
        if RepositoryBinaryFile.get_url_without_domain(fedora_url) != RepositoryBinaryFile.get_url_without_domain(
            container_url
        ):
            logger.error(
                "core_repository_connector._create_binary_file_resource.path_mismatch",
                extra={
                    "fedora_url": fedora_url,
                    "container_url": container_url,
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            raise FedoraError(
                fedora_url,
                "core_repository_connector._create_binary_file_resource.path_mismatch",
                None,
                fedora_transaction=self.transaction,
            )
        return uuid, container_url

    def check_container_deleted(self, ident_cely):
        """
        Ověří container deleted.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_send_request()``.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
        """
        result = self._send_request(
            f"{self.get_base_url()}/record/{ident_cely}",
            FedoraRequestType.GET_CONTAINER,
        )
        regex = re.compile(r"dcterms:type *\"deleted\" *;")
        return hasattr(result, "text") and regex.search(result.text)

    @classmethod
    def check_container_deleted_or_not_exists(cls, ident_cely, model_name, fedora_transaction=None):
        """
        Ověří container deleted or not exists.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``debug()``, ``send_request()``.
        :param model_name: Název modelu používaný pro cílení operace.
        :param fedora_transaction: Transakce, kterou volající otevřel před kontrolou. Kontrola ji
            nepoužívá, jen ji připojí k ``FedoraNoResponseError``, aby ``handle_fedora_error``
            provedl rollback i ve Fedoře a přesměroval na záznam.

            :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
            :raises FedoraNoResponseError: Pokud Fedora na některý z dotazů neodpoví (výpadek spojení,
                vypršení timeoutu).
        """
        logger.debug(
            "core_repository_connector.check_container_is_deleted.start",
            extra={"ident_cely": ident_cely},
        )

        def send_request(url, request_type):
            """
            Odešle request. v aplikaci.

            :param url: Parametr ``url`` se předává do volání ``get()``.
            :param request_type: Parametr ``request_type`` předává se do volání ``_get_auth()``.

                :return: Vrací proměnná ``response``.
            """
            auth = cls._get_auth(request_type)
            try:
                response = cls._get_session(request_type).get(
                    url, auth=auth, verify=False, timeout=_get_fedora_timeout()
                )
            except requests.exceptions.RequestException as exc:
                logger.error(
                    "core_repository_connector.check_container_is_deleted.request_failed",
                    extra={
                        "request_url": url,
                        "request_type": request_type,
                        "error": exc,
                    },
                )
                raise FedoraNoResponseError(url, str(exc), None, fedora_transaction=fedora_transaction) from exc
            return response

        result = send_request(f"{cls.get_base_url()}/record/{ident_cely}", FedoraRequestType.GET_CONTAINER)
        result_2 = send_request(
            f"{cls.get_base_url()}/model/deleted/member/{ident_cely}",
            FedoraRequestType.GET_DELETED_LINK,
        )
        result_3 = send_request(
            f"{cls.get_base_url()}/model/{model_name}/member/{ident_cely}",
            FedoraRequestType.GET_LINK,
        )

        result_4 = send_request(f"{cls.get_base_url()}/record/{ident_cely}", FedoraRequestType.GET_CONTAINER)
        regex = re.compile(r"dcterms:type *\"deleted\" *;")
        is_deleted = hasattr(result_4, "text") and regex.search(result_4.text)

        if result.status_code == 200:
            if is_deleted:
                if result_2.status_code == 200:
                    logger.debug(
                        "core_repository_connector.check_container_is_deleted.true",
                        extra={"ident_cely": ident_cely, "text": result.text},
                    )
                    if result_3.status_code == 200:
                        logger.debug(
                            "core_repository_connector.check_container_is_deleted.true",
                            extra={"ident_cely": ident_cely, "text": result.text},
                        )
                        return True
        elif result.status_code == 404 and result_2.status_code == 404:
            logger.debug(
                "core_repository_connector.check_container_is_deleted.true",
                extra={"ident_cely": ident_cely, "text": result.text},
            )
            return True
        logger.debug(
            "core_repository_connector.check_container_is_deleted.false",
            extra={"ident_cely": ident_cely, "text": result.text},
        )
        return False

    @classmethod
    def _get_auth(cls, request_type: FedoraRequestType):
        """
        Vrací auth.

        :param request_type: Parametr ``request_type`` ovlivňuje větvení podmínek.
        :return: Načtená data odpovídající zadaným vstupům.
        """
        if request_type in _ADMIN_REQUEST_TYPES:
            auth = HTTPBasicAuth(settings.FEDORA_ADMIN_USER, settings.FEDORA_ADMIN_USER_PASSWORD)
        else:
            auth = HTTPBasicAuth(settings.FEDORA_USER, settings.FEDORA_USER_PASSWORD)
        return auth

    @classmethod
    def _get_session(cls, request_type: FedoraRequestType) -> requests.Session:
        """
        Vrací ``requests.Session`` odpovídající identitě, pod kterou se požadavek odesílá.

        Session nesmí být sdílená napříč identitami ani napříč vlákny; obojí řeší
        :func:`_get_fedora_session`, viz komentář u ``_thread_local``.

        :param request_type: Typ požadavku určující, zda se použije admin nebo běžný účet.
        :return: Session aktuálního vlákna pro danou identitu.
        """
        return _get_fedora_session(admin=request_type in _ADMIN_REQUEST_TYPES)

    def _is_resource_gone(self, url: str) -> bool:
        """
        Ověří mimo transakci, zda zdroj na ``url`` ve Fedoře už neexistuje.

        Chybová odpověď na smazání binárního souboru sama nerozliší, zda soubor mezitím smazal
        souběžný požadavek, nebo jde o skutečnou chybu (autentizace, konfigurace, výpadek); v hlášeném
        případě navíc přišla 403 z Tomcatu, ne odpověď Fedory. Proto se stav ověří samostatným GET
        bez hlavičky ``Atomic-ID`` (transakce už je v tu chvíli odvolaná).

        :param url: URL mazaného binárního souboru.
        :return: ``True``, pokud Fedora na zdroj vrátí 404 nebo 410; jinak ``False``, včetně
            selhání samotného dotazu.
        """
        request_type = FedoraRequestType.GET_BINARY_FILE_CONTAINER
        try:
            # Krátký read timeout záměrně: jde jen o doplňující dotaz po chybě a jeho selhání
            # se vyhodnotí jako „zdroj existuje“, takže na něj nemá smysl čekat výchozích 300 s.
            response = self._get_session(request_type).get(
                url,
                auth=self._get_auth(request_type),
                verify=False,
                timeout=(settings.FEDORA_CONNECT_TIMEOUT, 10),
            )
        except requests.exceptions.RequestException as exc:
            logger.warning(
                "core_repository_connector._is_resource_gone.request_failed",
                extra={
                    "request_url": url,
                    "transaction": self.transaction_uid,
                    "error": exc,
                },
            )
            return False
        logger.debug(
            "core_repository_connector._is_resource_gone.response",
            extra={
                "request_url": url,
                "status_code": response.status_code,
                "transaction": self.transaction_uid,
            },
        )
        return response.status_code in (404, 410)

    def _send_request(
        self, url: str, request_type: FedoraRequestType, *, headers=None, data=None
    ) -> requests.Response | None:
        """
        Odešle request.

        :param url: Parametr ``url`` se předává do volání ``post()``, ``get()``.
        :param request_type: Parametr ``request_type`` předává se do volání ``_get_auth()``, pracuje se s atributy ``value``, ovlivňuje větvení podmínek.
        :param headers: Textový nebo strukturální vstup `headers` používaný při sestavení nebo zpracování obsahu.
        :param data: Kolekce ``data`` zpracovávaná touto funkcí.
        :return: Textová reprezentace UID transakce.

            :raises FedoraUpdatedByAnotherTransactionError: Vyvolá se při splnění podmínky ``response.status_code == 409``.
            :raises FedoraBinaryFileAlreadyDeletedError: Vyvolá se, pokud smazání binárního souboru skončí
                chybou a ``_is_resource_gone`` potvrdí, že soubor už ve Fedoře není.
            :raises FedoraError: Vyvolá se při jiné chybové odpovědi Fedory.
            :raises FedoraNoResponseError: Vyvolá se, pokud se požadavek nepodaří odeslat
                nebo Fedora neodpoví v rámci timeoutu (``FEDORA_READ_TIMEOUT``, mimo transakci
                u GET ``FEDORA_GET_READ_TIMEOUT``, u obsahu souborů ``FEDORA_CONTENT_READ_TIMEOUT``).
        """
        extra = {
            "info": url,
            "request_type": request_type,
            "transaction": self.transaction_uid,
        }
        if isinstance(data, str) and len(data) < 1000:
            extra["data"] = data
        logger.debug("core_repository_connector._send_request.start", extra=extra)
        auth = self._get_auth(request_type)
        session = self._get_session(request_type)
        timeout = _get_fedora_timeout(content=request_type in _CONTENT_REQUEST_TYPES)
        response = None
        if self.transaction_uid:
            if headers is None:
                headers = {}
            if settings.FEDORA_TRANSACTION_URL:
                headers["Atomic-ID"] = f"{settings.FEDORA_TRANSACTION_URL}rest/fcr:tx/{self.transaction_uid}"
            else:
                headers["Atomic-ID"] = (
                    f"{settings.FEDORA_PROTOCOL}://{settings.FEDORA_SERVER_HOSTNAME}"
                    f":{settings.FEDORA_PORT_NUMBER}/rest/fcr:tx/{self.transaction_uid}"
                )
            if request_type.value < 1000:
                self.transaction.changes_count += 1
        if request_type in (
            FedoraRequestType.GET_CONTAINER,
            FedoraRequestType.GET_METADATA,
            FedoraRequestType.GET_BINARY_FILE_CONTAINER,
            FedoraRequestType.GET_BINARY_FILE_CONTENT,
            FedoraRequestType.GET_LINK,
            FedoraRequestType.GET_DELETED_LINK,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
            FedoraRequestType.GET_TOMBSTONE,
            FedoraRequestType.GET_METADATA_HISTORIE,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE,
            FedoraRequestType.GET_BINARY_FILE_CHILDREN,
            FedoraRequestType.GET_BINARY_FILE_CHILD_RDF,
            FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
            FedoraRequestType.GET_DISTRIBUTION_METADATA,
            FedoraRequestType.GET_DISTRIBUTION_HISTORIE,
        ):
            if not self.transaction_uid:
                # Mimo transakci jde o čtení pro zobrazení nebo stažení. Kratší timeout brání tomu, aby
                # zaseknutá Fedora držela workery po dobu FEDORA_READ_TIMEOUT za každý náhled na stránce
                # (#4454). V transakci GET čeká na zámky stejně jako zápis, proto tam platí delší timeout.
                timeout = _get_fedora_timeout(read_only=True)
            try:
                response = session.get(url, headers=headers, auth=auth, verify=False, timeout=timeout)
            except requests.exceptions.RequestException as exc:
                # Dřív se vracelo ``None``: část volajících pak spadla na ``AttributeError`` mimo
                # rollback a část ho vyhodnotila jako „zdroj neexistuje“ a zkusila ho vytvořit (#4454).
                logger.error(
                    "core_repository_connector._send_request.get_request_failed",
                    extra={
                        "request_url": url,
                        "request_type": request_type,
                        "transaction": self.transaction_uid,
                        "error": exc,
                    },
                )
                raise FedoraNoResponseError(url, str(exc), None, fedora_transaction=self.transaction) from exc
        else:
            try:
                if request_type in (
                    FedoraRequestType.CREATE_CONTAINER,
                    FedoraRequestType.CREATE_BINARY_FILE_CONTAINER,
                ):
                    response = session.post(
                        url,
                        headers=headers,
                        data=data,
                        auth=auth,
                        verify=False,
                        timeout=timeout,
                    )
                elif request_type in (
                    FedoraRequestType.CREATE_METADATA,
                    FedoraRequestType.RECORD_DELETION_ADD_MARK,
                    FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_4,
                    FedoraRequestType.CREATE_LINK,
                ):
                    response = session.post(
                        url,
                        headers=headers,
                        data=data,
                        auth=auth,
                        verify=False,
                        timeout=timeout,
                    )
                elif request_type in (
                    FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
                    FedoraRequestType.CREATE_BINARY_FILE_THUMB,
                    FedoraRequestType.CREATE_BINARY_FILE_THUMB_LARGE,
                ):
                    response = session.post(
                        url,
                        headers=headers,
                        data=data,
                        auth=auth,
                        verify=False,
                        timeout=timeout,
                    )
                elif request_type in (
                    FedoraRequestType.UPDATE_METADATA,
                    FedoraRequestType.UPDATE_BINARY_FILE_CONTENT,
                    FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB,
                    FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE,
                    FedoraRequestType.UPDATE_DISTRIBUTION_CONTENT,
                    # Created at their exact URL: Fedora honours Overwrite-Tombstone only on PUT, while
                    # a POST whose Slug hits a tombstone silently lands under a generated name.
                    FedoraRequestType.CREATE_DISTRIBUTION_CONTAINER,
                    FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
                ):
                    response = session.put(
                        url,
                        headers=headers,
                        data=data,
                        auth=auth,
                        verify=False,
                        timeout=timeout,
                    )
                elif request_type == FedoraRequestType.CREATE_BINARY_FILE:
                    response = session.post(
                        url,
                        headers=headers,
                        auth=auth,
                        data=data,
                        verify=False,
                        timeout=timeout,
                    )
                elif request_type in (
                    FedoraRequestType.DELETE_CONTAINER,
                    FedoraRequestType.DELETE_TOMBSTONE,
                    FedoraRequestType.DELETE_LINK_CONTAINER,
                    FedoraRequestType.DELETE_LINK_TOMBSTONE,
                    FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY,
                    FedoraRequestType.CONNECT_DELETED_RECORD_3,
                    FedoraRequestType.CONNECT_DELETED_RECORD_4,
                    FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_5,
                    FedoraRequestType.DELETE_DISTRIBUTION,
                ):
                    response = session.delete(url, headers=headers, auth=auth, verify=False, timeout=timeout)
                elif request_type in (
                    FedoraRequestType.RECORD_DELETION_MOVE_MEMBERS,
                    FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_2,
                    FedoraRequestType.DELETE_BINARY_FILE,
                    FedoraRequestType.CONNECT_DELETED_RECORD_1,
                    FedoraRequestType.CONNECT_DELETED_RECORD_2,
                    FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_6,
                    FedoraRequestType.METADATA_UPDATE_RDF_DATA,
                    FedoraRequestType.FILE_CONTENT_UPDATE_RDF_DATA,
                    FedoraRequestType.THUMB_CONTENT_UPDATE_RDF_DATA,
                    FedoraRequestType.THUMB_LARGE_CONTENT_UPDATE_RDF_DATA,
                    FedoraRequestType.BINARY_FILE_CHILD_UPDATE_RDF_DATA,
                    FedoraRequestType.DISTRIBUTION_CONTENT_UPDATE_RDF_DATA,
                ):
                    response = session.patch(
                        url,
                        auth=auth,
                        headers=headers,
                        data=data,
                        verify=False,
                        timeout=timeout,
                    )
            # ``ReadTimeout`` není potomkem ``ConnectionError``; bez něj by vypršení timeoutu obešlo
            # ``FedoraNoResponseError`` a rollback v ``handle_fedora_error`` (#4454).
            except (
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ) as exc:
                logger.error(
                    "core_repository_connector._send_request.connection_error",
                    extra={
                        "request_url": url,
                        "request_type": request_type,
                        "transaction": self.transaction_uid,
                        "error": exc,
                    },
                )
                raise FedoraNoResponseError(url, str(exc), None, fedora_transaction=self.transaction)
        extra["status_code"] = response.status_code

        if request_type in (
            FedoraRequestType.CONNECT_DELETED_RECORD_4,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_5,
        ):
            extra = {
                "status_code": response.status_code,
                "request_type": request_type,
                "response": response.text,
                "transaction": self.transaction_uid,
                "info": url,
            }
            if str(response.status_code)[0] == "2":
                logger.debug("core_repository_connector._send_request.response.ok", extra=extra)
            else:
                logger.warning("core_repository_connector._send_request.error", extra=extra)
        elif request_type not in (
            FedoraRequestType.GET_CONTAINER,
            FedoraRequestType.GET_METADATA,
            FedoraRequestType.GET_BINARY_FILE_CONTAINER,
            FedoraRequestType.GET_BINARY_FILE_CONTENT,
            FedoraRequestType.GET_LINK,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_2,
            FedoraRequestType.GET_DELETED_LINK,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
            FedoraRequestType.GET_BINARY_FILE_CHILDREN,
            FedoraRequestType.GET_BINARY_FILE_CHILD_RDF,
            FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
            FedoraRequestType.GET_DISTRIBUTION_METADATA,
            FedoraRequestType.GET_DISTRIBUTION_HISTORIE,
        ):
            if str(response.status_code)[0] == "2":
                logger.debug("core_repository_connector._send_request.response.ok", extra=extra)
            else:
                extra = {
                    "status_code": response.status_code,
                    "request_type": request_type,
                    "response": response.text,
                    "transaction": self.transaction_uid,
                    "info": url,
                }
                if self.transaction:
                    self.transaction.rollback_transaction()
                else:
                    fedora_transaction = FedoraTransaction(uid=self.transaction_uid)
                    fedora_transaction.rollback_transaction()
                if response.status_code == 409:
                    logger.info(
                        "core_repository_connector._send_request.response.another_transaction_error",
                        extra=extra,
                    )
                    raise FedoraUpdatedByAnotherTransactionError(
                        url,
                        response.text,
                        response.status_code,
                        response.headers,
                        self.transaction,
                    )
                elif request_type in _BINARY_FILE_DELETE_REQUEST_TYPES and self._is_resource_gone(url):
                    logger.info(
                        "core_repository_connector._send_request.response.binary_file_already_deleted",
                        extra=extra,
                    )
                    raise FedoraBinaryFileAlreadyDeletedError(
                        url,
                        response.text,
                        response.status_code,
                        response.headers,
                        self.transaction,
                    )
                else:
                    logger.error(
                        "core_repository_connector._send_request.response.error",
                        extra=extra,
                    )
                    raise FedoraError(
                        url,
                        response.text,
                        response.status_code,
                        response.headers,
                        self.transaction,
                    )
        elif request_type in (
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
        ):
            if str(response.status_code)[0] == "2":
                return response
            else:
                return None
        else:
            logger.debug("core_repository_connector._send_request.response", extra=extra)
            if (
                request_type
                in (
                    FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
                    FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
                )
                and str(response.status_code)[0] != "2"
            ):
                return None
        return response

    def _create_container(self):
        """
        Vytvoří container.

        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        logger.debug(
            "core_repository_connector._create_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.CREATE_CONTAINER)
        headers = {
            "Slug": self.record.ident_cely,
            "Link": '<http://fedora.info/definitions/v4/repository#ArchivalGroup>;rel="type"',
            "Content-Type": "text/turtle",
        }
        rdf = f"@prefix dcterms: <http://purl.org/dc/terms/> . <> dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
        self._send_request(url, FedoraRequestType.CREATE_CONTAINER, headers=headers, data=rdf)
        self.create_link()
        logger.debug(
            "core_repository_connector._create_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def create_link(self, ident_cely_proxy=None):
        """
        Vytvoří link. v aplikaci.

        :param ident_cely_proxy: Identifikátor ``ident_cely_proxy`` používaný pro dohledání cílového záznamu.
        """
        logger.debug(
            "core_repository_connector._create_link.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.CREATE_LINK)
        headers = {"Slug": self.record.ident_cely, "Content-Type": "text/turtle"}
        data = (
            "@prefix ore: <http://www.openarchives.org/ore/terms/> . "
            "@prefix dcterms: <http://purl.org/dc/terms/> . "
            f"<> ore:proxyFor <info:fedora/{settings.FEDORA_SERVER_NAME}/record/"
            f"{ident_cely_proxy if ident_cely_proxy else self.record.ident_cely}> ; "
            f"dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
        )
        self._send_request(url, FedoraRequestType.CREATE_LINK, headers=headers, data=data)
        logger.debug(
            "core_repository_connector._create_link.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def container_exists(self):
        """
        Ověří existenci kontejneru v Fedora repositáři.

        :return: True pokud kontejner existuje, False pokud byl smazán.
        """
        logger.debug(
            "core_repository_connector._container_exists.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.GET_CONTAINER)
        result = self._send_request(url, FedoraRequestType.GET_CONTAINER)
        if result is None or result.status_code == 404:
            logger.debug(
                "core_repository_connector._container_exists.false",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            return False
        logger.debug(
            "core_repository_connector._container_exists.true",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        return True

    def _connect_deleted_container(self):
        """
        Obnoví smazaný záznam změnou metadata v Fedoře z 'deleted' na 'restored'.

        :return: Textová reprezentace UID transakce.
        """
        logger.debug(
            "core_repository_connector._connect_deleted_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.CONNECT_DELETED_RECORD_1)
        headers = {
            "Content-Type": "application/sparql-update",
        }
        data = "DELETE DATA {<> <http://purl.org/dc/terms/type> 'deleted'}"
        self._send_request(url, FedoraRequestType.CONNECT_DELETED_RECORD_1, headers=headers, data=data)
        url = self._get_request_url(FedoraRequestType.CONNECT_DELETED_RECORD_2)
        headers = {
            "Content-Type": "application/sparql-update",
        }
        data = "INSERT DATA {<> <http://purl.org/dc/terms/type> 'restored'}"
        self._send_request(url, FedoraRequestType.CONNECT_DELETED_RECORD_2, headers=headers, data=data)
        url = self._get_request_url(FedoraRequestType.CONNECT_DELETED_RECORD_3)
        self._send_request(url, FedoraRequestType.CONNECT_DELETED_RECORD_3)
        url = self._get_request_url(FedoraRequestType.CONNECT_DELETED_RECORD_4)
        self._send_request(url, FedoraRequestType.CONNECT_DELETED_RECORD_4)

        logger.debug(
            "core_repository_connector._connect_deleted_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def link_exists(self):
        """
        Ověří existenci odkazu na kontejner v repositáři.

        :return: True pokud odkaz existuje, False pokud byl smazán.
        :raises FedoraNoResponseError: Vyvolá se, pokud repozitář nevrátí odpověď.
        """
        url = self._get_request_url(FedoraRequestType.GET_LINK)
        result = self._send_request(url, FedoraRequestType.GET_LINK)
        if result is None:
            raise FedoraNoResponseError(url, "No Fedora response", None, fedora_transaction=self.transaction)
        return result.status_code != 404

    def _delete_stale_files(self):
        """
        Odstraní z obnoveného kontejneru soubory, které v něm zůstaly po předchozím záznamu.

        Kontejner označený jako smazaný (smazání záznamu, přesun nálezu na jiný ident) si ponechává podkontejner
        ``file`` se soubory původního záznamu, zatímco v databázi už žádné nejsou. Nový záznam se stejným identem
        by je zdědil jako své. Každý potomek ``file`` se proto smaže (``DELETE``, tombstone se nepurguje; nové soubory
        dostávají nové UUID, takže na tombstone nenarazí). Podkontejner ``file`` zůstává prázdný. Původní obsah
        zůstává dostupný v dřívějších verzích záznamu (``fcr:versions``), protože ``record/<ident>`` je
        ``ArchivalGroup``. Chybějící podkontejner (404, 410) se přeskočí.

        :raises FedoraError: Pokud výpis podkontejneru ``file`` selže jinak než 404 nebo 410 (chyba spojení, 403, 5xx).
            Staré soubory by jinak zůstaly a nový záznam by je zdědil; Fedora transakce se tak vrátí zpět.
        """
        url = self._get_request_url(FedoraRequestType.GET_BINARY_FILE_CONTAINER)
        result = self._send_request(
            url,
            FedoraRequestType.GET_BINARY_FILE_CONTAINER,
            headers={"Accept": "application/n-triples"},
        )
        if result is not None and result.status_code in (404, 410):
            return
        if result is None or str(result.status_code)[0] != "2":
            raise FedoraError(
                url,
                "core_repository_connector._delete_stale_files.container_unavailable",
                result.status_code if result is not None else None,
                fedora_transaction=self.transaction,
            )
        for child_url in dict.fromkeys(self._parse_ldp_children(result.text)):
            uuid = child_url.rstrip("/").rsplit("/", 1)[-1]
            logger.info(
                "core_repository_connector._delete_stale_files",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "uuid": uuid,
                    "transaction": self.transaction_uid,
                },
            )
            url = self._get_request_url(FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY, uuid=uuid)
            self._send_request(url, FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY)

    def _check_container(self):
        """
        Ověří container.

        :return: Vrací výsledek ověření nebo validačního pravidla.
        """
        logger.debug(
            "core_repository_connector._check_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.GET_CONTAINER)
        result = self._send_request(url, FedoraRequestType.GET_CONTAINER)
        regex = re.compile(r"dcterms:type *\"deleted\" *;")
        if hasattr(result, "text") and regex.search(result.text):
            logger.debug(
                "core_repository_connector._check_container.connect_delete",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            self._connect_deleted_container()
            self._delete_stale_files()
            self.restored_container = True
        elif result.status_code == 404:
            logger.debug(
                "core_repository_connector._check_container.create",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            self._create_container()
        if not self.link_exists():
            self.create_link()
        logger.debug(
            "core_repository_connector._check_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def _create_binary_file_container(self):
        """
        Vytvoří binary file container.

        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        logger.debug(
            "core_repository_connector._create_binary_file_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.CREATE_BINARY_FILE_CONTAINER)
        headers = {
            "Slug": "file",
            "Content-Type": "text/turtle",
        }
        rdf = f"@prefix dcterms: <http://purl.org/dc/terms/> . <> dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
        self._send_request(
            url,
            FedoraRequestType.CREATE_BINARY_FILE_CONTAINER,
            headers=headers,
            data=rdf,
        )
        logger.debug(
            "core_repository_connector._create_binary_file_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def _check_binary_file_container(self):
        """
        Ověří binary file container.

        :return: Vrací výsledek ověření nebo validačního pravidla.
        """
        logger.debug(
            "core_repository_connector._check_binary_file_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        if not self.skip_container_check:
            self._check_container()
        url = self._get_request_url(FedoraRequestType.GET_BINARY_FILE_CONTAINER)
        result = self._send_request(url, FedoraRequestType.GET_BINARY_FILE_CONTAINER)
        if result.status_code == 404:
            self._create_binary_file_container()
        logger.debug(
            "core_repository_connector._check_binary_file_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def _generate_metadata(self):
        """
        Vygeneruje metadata.

        :return: Nově vytvořená hodnota připravená touto funkcí.
        """
        logger.debug(
            "core_repository_connector._generate_metadata.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        document_generator = DocumentGenerator(self.record)
        document = document_generator.generate_document()
        hash512 = hashlib.sha512(document).hexdigest()
        logger.debug(
            "core_repository_connector._generate_metadata.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        return document, hash512

    def get_metadata(self, update=False) -> bytes:
        """
        Vrací metadata. v aplikaci.

        :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.
        :return: Načtená data odpovídající zadaným vstupům.
        """
        logger.debug(
            "core_repository_connector.get_metadata.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        self.save_metadata(update)
        url = self._get_request_url(FedoraRequestType.GET_METADATA)
        response = self._send_request(url, FedoraRequestType.GET_METADATA)
        logger.debug(
            "core_repository_connector.get_metadata.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        return response.content

    def get_metadata_historicka(self, timestamp):
        """
        Metoda varacející konkrétní verzi metadat

        :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.

            :return: Vrací atribut objektu.
        """
        url = self._get_request_url(FedoraRequestType.GET_METADATA_HISTORIE)
        response = self._send_request(f"{url}/{timestamp}", FedoraRequestType.GET_METADATA_HISTORIE)
        return response.content

    def parse_historie(self, response_text):
        """
        Zpracuje historie. v aplikaci.

        :param response_text: Číselná hodnota ``response_text`` použitá při výpočtu nebo transformaci.

            :return: Vrací proměnná ``result`` - list dictů: {"datetime": datetime, "timestamp": str}
        """
        result = []
        for line in response_text.splitlines():
            stripped = line.strip()

            if stripped.startswith("ldp:contains"):

                m = re.search(r"<(.*?)>", stripped)
                if m:
                    url = m.group(1)
                    ts = url.rstrip("/").split("/")[-1]
                    if ts.isdigit() and len(ts) == 14:
                        try:
                            dt = datetime.strptime(ts, "%Y%m%d%H%M%S")
                            dt = dt.replace(tzinfo=timezone.utc)
                            result.append(
                                {
                                    "datetime": dt,
                                    "timestamp": ts,
                                }
                            )
                        except ValueError:
                            logger.error(
                                "core_repository_connector.parse_historie.datetime_error",
                                extra={
                                    "ident_cely": self.record.ident_cely,
                                    "data": ts,
                                },
                            )

        return result

    def get_historie_metadat(self):
        """
        Metoda k získání info o verzích metadat

        :return: Vrací proměnná ``result``.
        """
        url = self._get_request_url(FedoraRequestType.GET_METADATA_HISTORIE)
        response = self._send_request(
            url,
            FedoraRequestType.GET_METADATA_HISTORIE,
            headers={"Accept": "text/turtle"},
        )
        result = self.parse_historie(response.text)
        url = self._get_request_url(FedoraRequestType.GET_METADATA_VERSION)
        for item in result:
            item["creator"] = self._get_creator(f"{url}/{item['timestamp']}")
        return result

    def get_historie_file(self, uuid):
        """
        Metoda k získání info o verzích souborů

        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.

            :return: Vrací proměnná ``result``.
        """
        url = self._get_request_url(FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE, uuid=uuid)
        response = self._send_request(
            url,
            FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE,
            headers={"Accept": "text/turtle"},
        )
        result = self.parse_historie(response.text)
        url = self._get_request_url(FedoraRequestType.GET_BINARY_FILE_METADATA_VERSION, uuid=uuid)
        for item in result:
            item["creator"] = self._get_creator(f"{url}/{item['timestamp']}")
        return result

    def save_metadata(self, update=True):
        """
        Uloží metadata. v aplikaci.

        :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.

            :raises FedoraNoResponseError: Vyvolá se při splnění podmínky ``result is None``.
        """
        logger.debug(
            "core_repository_connector.save_metadata.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        if not self.skip_container_check:
            self._check_container()
        url = self._get_request_url(FedoraRequestType.GET_METADATA)
        result = self._send_request(url, FedoraRequestType.GET_METADATA)

        def generate_metadata():
            """
            Vygeneruje metadata. v aplikaci.

            :return: Vrací n-tici.
            """
            document_func, hash512 = self._generate_metadata()
            headers_func = {
                "Content-Type": "application/xml",
                "Content-Disposition": 'attachment; filename="metadata.xml"',
                "Digest": f"sha-512={hash512}",
            }
            return document_func, headers_func

        if result is None:
            raise FedoraNoResponseError(url, "No Fedora response", None, fedora_transaction=self.transaction)
        if result.status_code == 404:
            document, headers = generate_metadata()
            headers["slug"] = "metadata"
            url = self._get_request_url(FedoraRequestType.CREATE_METADATA)
            self._send_request(url, FedoraRequestType.CREATE_METADATA, headers=headers, data=document)
            self._update_creator(FedoraRequestType.METADATA_UPDATE_RDF_DATA)
        elif update is True:
            document, headers = generate_metadata()
            # result už drží aktuální metadata z GET výše. Volání self.get_metadata() by přes
            # save_metadata(False) vyvolalo rekurzi a tři další HTTP volání do Fedory.
            metadata_changed = result.content != document
            if metadata_changed:
                url = self._get_request_url(FedoraRequestType.UPDATE_METADATA)
                self._send_request(
                    url,
                    FedoraRequestType.UPDATE_METADATA,
                    headers=headers,
                    data=document,
                )
                self._update_creator(FedoraRequestType.METADATA_UPDATE_RDF_DATA)
        logger.debug(
            "core_repository_connector.save_metadata.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def save_binary_file(
        self, file_name, content_type, file: io.BytesIO, save_thumbs: bool = True
    ) -> RepositoryBinaryFile:
        """
        Uloží binary file.

        :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``RepositoryBinaryFile()``.
        :param content_type: Parametr ``content_type`` slouží jako vstup pro logiku funkce ``save_binary_file``.
        :param file: Soubor nebo cesta k souboru používaná při operaci.
        :param save_thumbs: Parametr ``save_thumbs`` ovlivňuje větvení podmínek.
        :return: Textová reprezentace UID transakce.
        """
        logger.debug(
            "core_repository_connector.save_binary_file.start",
            extra={
                "file": file_name,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        self._check_binary_file_container()
        uuid, container_url = self._create_binary_file_resource()
        rep_bin_file = RepositoryBinaryFile(container_url, file, file_name)
        data = file.read()
        file_sha_512 = hashlib.sha512(data).hexdigest()
        headers = {
            "Content-Type": content_type,
            "Content-Disposition": f'attachment; filename="{file_name}"'.encode("utf-8"),
            "Digest": f"sha-512={file_sha_512}",
            "Slug": "orig",
        }
        url = self._get_request_url(FedoraRequestType.CREATE_BINARY_FILE_CONTENT, uuid=uuid)
        self._send_request(
            url,
            FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
            headers=headers,
            data=data,
        )
        self._update_creator(FedoraRequestType.FILE_CONTENT_UPDATE_RDF_DATA, uuid)
        if save_thumbs:
            rep_bin_file.thumb_writes = self.save_thumbs(file_name, file, uuid)
        logger.debug(
            "core_repository_connector.save_binary_file.end",
            extra={
                "uuid": uuid,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        return rep_bin_file

    @staticmethod
    def __generate_thumb(file_name: str, file_content: BytesIO, large=False):
        """
        Vygeneruje thumb. v aplikaci.

        :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``__generate_thumb_from_icon()``, pracuje se s atributy ``lower``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
        :param file_content: Parametr ``file_content`` se předává do volání ``convert_from_bytes()``, ``__generate_thumb_from_icon()``, pracuje se s atributy ``getvalue``, vstupuje do návratové hodnoty.
        :param large: Parametr ``large`` se předává do volání ``debug()``, ``resize_image()``, vstupuje do návratové hodnoty.

            :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``thumbnail``, výsledek volání ``__generate_thumb_from_icon()``.
        """
        logger.debug(
            "core_repository_connector.__generate_thumb.start",
            extra={"file": file_name, "large": large},
        )

        def resize_image(image: BytesIO, large_inner=False):
            """
            Změní velikost obrázku na zadaný rozměr a vrátí jako PNG v BytesIO.

            Obrázek se nejdřív zmenší a teprve pak otočí podle EXIF orientace. ``Image.thumbnail`` umí JPEG
            dekódovat rovnou ve zmenšeném měřítku (``Image.draft``) jen u dosud nenačteného obrázku, kdežto
            ``ImageOps.exif_transpose`` jej načte v plném rozlišení. Výsledné rozměry se pořadím nemění,
            protože cílový rámeček je čtvercový.

            :param image: Vstupní obrázek v binární podobě k převzorkování.
            :param large_inner: Příznak pro výběr max. rozměru (False: maximální hrana malého náhledu
                ``THUMB_MAX_PX``, True: maximální hrana velkého náhledu ``THUMB_LARGE_MAX_PX``).
            :return: Změněný obrázek jako PNG v BytesIO bufferu.
            :raises Image.DecompressionBombError: Pokud obrázek překročí limit pixelů (viz ``open_for_thumbnail``);
                ``__generate_thumb_from_icon`` pak použije ikonu typu.
            """
            image = open_for_thumbnail(image)
            hrana = THUMB_LARGE_MAX_PX if large_inner else THUMB_MAX_PX
            image = draft_for_thumbnail(image, hrana)
            max_size = (hrana, hrana)
            image.thumbnail(max_size)
            image = ImageOps.exif_transpose(image)
            output_buffer = BytesIO()
            image.save(output_buffer, format="PNG")
            output_buffer.seek(0)
            return output_buffer

        def __generate_thumb_from_icon(file_name: str, file_content: BytesIO, large=False):
            """
            Vygeneruje thumb from icon.

            :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``info()``.
            :param file_content: Parametr ``file_content`` se předává do volání ``get_thumb_icon()``, ``resize_image()``.
            :param large: Parametr ``large`` se předává do volání ``resize_image()``, ``debug()``, vstupuje do návratové hodnoty.

                :return: Vrací hodnotu podle větve zpracování, typicky: proměnná ``thumbnail``, výsledek volání ``resize_image()``, None.
            """
            from core.models import Soubor

            thumb_icon, mime_type = Soubor.get_thumb_icon(file_content)
            if mime_type.startswith("image/"):
                try:
                    thumbnail = resize_image(file_content, large)
                    logger.debug(
                        "core_repository_connector.__generate_thumb.end",
                        extra={"file": file_name, "large": large},
                    )
                    return thumbnail
                except Exception as err:
                    logger.info(
                        "core_repository_connector.__generate_thumb.error",
                        extra={"error": err, "file": file_name, "large": large},
                    )
                    if thumb_icon is not None:
                        try:
                            return resize_image(thumb_icon, large)
                        except Exception as err:
                            logger.error(
                                "core_repository_connector.__generate_thumb_icon.error",
                                extra={"error": err, "file": file_name, "large": large},
                            )
                    return None
            else:
                if thumb_icon is None:
                    logger.warning(
                        "core_repository_connector.__generate_thumb_from_icon.no_icon",
                        extra={
                            "file": file_name,
                            "mime_type": mime_type,
                            "large": large,
                        },
                    )
                    return None
                return resize_image(thumb_icon, large)

        if file_name.lower().endswith(".pdf"):
            try:
                images = convert_from_bytes(file_content.getvalue(), first_page=1, last_page=1)
                image_bytes_io = io.BytesIO()
                images[0].save(image_bytes_io, format="PNG")
                image_bytes_io.seek(0)
                thumbnail = resize_image(image_bytes_io, large)
                logger.debug(
                    "core_repository_connector.__generate_thumb.end",
                    extra={"file": file_name, "large": large},
                )
                return thumbnail
            except Exception as err:
                logger.debug(
                    "core_repository_connector.__generate_thumb.error",
                    extra={"error": err, "file": file_name, "large": large},
                )
                return __generate_thumb_from_icon(file_name, file_content, large)
        else:
            return __generate_thumb_from_icon(file_name, file_content, large)

    def save_thumbs(
        self,
        file_name,
        file,
        uuid,
        update=False,
        ident_cely_old=None,
        source_thumbs=None,
    ) -> list:
        """
        Uloží thumbs. v aplikaci.

        Vrací přehled skutečně zapsaných náhledů, aby volající mohl doplnit historii souboru
        (``DIST01``/``DIST11``) až po jeho uložení do databáze. Historii nelze zapsat zde:
        při vkládání souboru se náhledy generují dřív, než vůbec vznikne řádek ``Soubor``.

        :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``__generate_thumb()``, pracuje se s atributy ``rfind``.
        :param file: Soubor nebo cesta k souboru používaná při operaci.
        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
        :param update: Časový údaj ``update`` použitý při filtrování nebo výpočtu.
        :param ident_cely_old: Identifikátor ``ident_cely_old`` používaný pro dohledání cílového záznamu.
        :param source_thumbs: Volitelný slovník ``{True: bytes|None, False: bytes|None}`` s již existujícím
            obsahem náhledů (velký/malý). Pokud je pro danou velikost k dispozici, náhled se nahraje přímo
            místo přegenerování z ``file`` (např. při migraci souboru na nový identifikátor).
        :return: Seznam dvojic ``(nazev_nahledu, aktualizace)``; ``aktualizace`` je ``True``,
            pokud šlo o přepis existujícího náhledu. Náhledy, které se nepodařilo vygenerovat,
            v seznamu nejsou.
        """
        thumb_writes = []
        logger.debug(
            "core_repository_connector._save_thumb.start",
            extra={
                "file": file_name,
                "ident_cely": self.record.ident_cely,
                "update": update,
                "uuid": uuid,
                "transaction": self.transaction_uid,
            },
        )
        for large in (True, False):
            data = source_thumbs.get(large) if source_thumbs else None
            if data is None:
                file.seek(0)
                generated = self.__generate_thumb(file_name, file, large)
                if not generated:
                    logger.info(
                        "core_repository_connector._save_thumb.error",
                        extra={
                            "file": file_name,
                            "ident_cely": self.record.ident_cely,
                            "large": large,
                            "update": update,
                            "uuid": uuid,
                            "transaction": self.transaction_uid,
                        },
                    )
                    continue
                data = generated.read()
            file_sha_512 = hashlib.sha512(data).hexdigest()
            thumb_file_name = file_name[: file_name.rfind(".")]
            headers = {
                "Content-Type": "image/png",
                "Content-Disposition": f'attachment; filename="{thumb_file_name}.png"'.encode("utf-8"),
                "Digest": f"sha-512={file_sha_512}",
                "Slug": f"thumb{'-large' * large}",
            }
            ident_cely = ident_cely_old if ident_cely_old and update else self.record.ident_cely
            existing_large_thumb, existing_small_thumb = None, None
            if large:
                existing_large_thumb = self.get_binary_file(uuid, ident_cely_old=ident_cely, thumb_large=True)
            else:
                existing_small_thumb = self.get_binary_file(uuid, ident_cely_old=ident_cely, thumb_small=True)
            if large:
                if update and existing_large_thumb is not None:
                    url = self._get_request_url(
                        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE,
                        uuid=uuid,
                        ident_cely=ident_cely,
                    )
                else:
                    url = self._get_request_url(
                        FedoraRequestType.CREATE_BINARY_FILE_THUMB_LARGE,
                        uuid=uuid,
                        ident_cely=ident_cely,
                    )
            else:
                if update and existing_small_thumb is not None:
                    url = self._get_request_url(
                        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB,
                        uuid=uuid,
                        ident_cely=ident_cely,
                    )
                else:
                    url = self._get_request_url(
                        FedoraRequestType.CREATE_BINARY_FILE_THUMB,
                        uuid=uuid,
                        ident_cely=ident_cely,
                    )
            if large:
                if update and existing_large_thumb is not None:
                    self._send_request(
                        url,
                        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB_LARGE,
                        headers=headers,
                        data=data,
                    )
                else:
                    self._send_request(
                        url,
                        FedoraRequestType.CREATE_BINARY_FILE_THUMB_LARGE,
                        headers=headers,
                        data=data,
                    )
                self._update_creator(
                    FedoraRequestType.THUMB_LARGE_CONTENT_UPDATE_RDF_DATA,
                    uuid,
                    ident_cely,
                )
            else:
                if update and existing_small_thumb is not None:
                    self._send_request(
                        url,
                        FedoraRequestType.UPDATE_BINARY_FILE_CONTENT_THUMB,
                        headers=headers,
                        data=data,
                    )
                else:
                    self._send_request(
                        url,
                        FedoraRequestType.CREATE_BINARY_FILE_THUMB,
                        headers=headers,
                        data=data,
                    )
                self._update_creator(FedoraRequestType.THUMB_CONTENT_UPDATE_RDF_DATA, uuid, ident_cely)
            thumb_writes.append(
                (
                    f"thumb{'-large' * large}",
                    bool(update and (existing_large_thumb if large else existing_small_thumb) is not None),
                )
            )
            logger.debug(
                "core_repository_connector._save_thumb.end",
                extra={
                    "file": file_name,
                    "ident_cely": self.record.ident_cely,
                    "large": large,
                    "update": update,
                    "uuid": uuid,
                    "transaction": self.transaction_uid,
                },
            )
        return thumb_writes

    def migrate_binary_file(
        self, soubor, include_content=True, check_if_exists=True, ident_cely_old=None
    ) -> Optional[RepositoryBinaryFile]:
        """
        Migruje binární soubor do Fedora repositáře a vrátí wrapper se metadaty.

        Do historie souboru (``DIST01``) se zapíší jen náhledy, které se zde nově vygenerovaly.
        Náhledy zkopírované ze starého umístění při změně identifikátoru záznamu jsou přesunem
        a svou historii už mají.

        Při změně identifikátoru záznamu se do nového kontejneru souboru zkopírují i alternativní
        distribuce a paradata (``_collect_file_children``); jinak by zanikly se starým kontejnerem,
        přestože historie souboru je dál nabízí ke stažení. Historie se přitom nemění.

        :param soubor: Objekt `Soubor` k migraci s atributy ``pk`` a ``repository_uuid``.
        :param include_content: Pokud True, migruje i binární obsah souboru.
        :param check_if_exists: Pokud True, ověří existenci souboru v repositáři.
        :param ident_cely_old: Starý identifikátor pro mapování při změně identifikátoru záznamu.
        :return: Objekt `RepositoryBinaryFile` nebo None, pokud migrace selhala.
        """
        from core.models import Soubor

        soubor: Soubor
        logger.debug(
            "core_repository_connector.migrate_binary_file.start",
            extra={"pk": soubor.pk, "transaction": self.transaction_uid},
        )
        if soubor.repository_uuid is not None and check_if_exists:
            return None
        self._check_binary_file_container()
        source_thumbs = None
        old_children = []
        if include_content:
            if soubor.repository_uuid is None:
                with open(soubor.path, mode="rb") as file:
                    raw_data = file.read()
                file_sha_512 = hashlib.sha512(raw_data).hexdigest()
                data = io.BytesIO(raw_data)
            else:
                old_rep_bin_file = soubor.get_repository_content(ident_cely_old)
                data = old_rep_bin_file.content
                file_sha_512 = old_rep_bin_file.sha_512
                data.seek(0)
                # Náhledy pro soubor už existují na starém umístění - stačí je zkopírovat, ne přegenerovat.
                # Musí se číst přes soubor.get_repository_content (netransakční spojení) stejně jako orig výše -
                # `self` je transakční připojení, ve kterém record_ident_change už smazal starý kontejner,
                # takže by zde GET na starý container vracel 404.
                old_large_thumb = soubor.get_repository_content(ident_cely_old, thumb_large=True)
                old_small_thumb = soubor.get_repository_content(ident_cely_old, thumb_small=True)
                source_thumbs = {
                    True: old_large_thumb.content.read() if old_large_thumb else None,
                    False: old_small_thumb.content.read() if old_small_thumb else None,
                }
                # Alternative distributions and paradata live only under the old container; read them
                # now, outside the transaction and before soubor.path changes, like orig and thumbs above.
                old_children = FedoraRepositoryConnector(self.record)._collect_file_children(
                    soubor.repository_uuid, ident_cely_old
                )
        else:
            data = None
            file_sha_512 = None
        uuid, container_url = self._create_binary_file_resource()
        soubor.path = RepositoryBinaryFile.get_url_without_domain(container_url)
        soubor.suppress_signal = True
        soubor.save()
        if include_content:
            content_type = get_mime_type(soubor.nazev)
            rep_bin_file = RepositoryBinaryFile(container_url, data, soubor.nazev)
            headers = {
                "Content-Type": content_type,
                "Content-Disposition": f'attachment; filename="{soubor.nazev}"'.encode("utf-8"),
                "Digest": f"sha-512={file_sha_512}",
                "Slug": "orig",
            }
            url = self._get_request_url(FedoraRequestType.CREATE_BINARY_FILE_CONTENT, uuid=uuid)
            self._send_request(
                url,
                FedoraRequestType.CREATE_BINARY_FILE_CONTENT,
                headers=headers,
                data=data,
            )
            self._update_creator(FedoraRequestType.FILE_CONTENT_UPDATE_RDF_DATA, uuid)
            thumb_writes = self.save_thumbs(soubor.nazev, data, soubor.repository_uuid, source_thumbs=source_thumbs)
            # Thumbnails copied from the old location are a move and keep their history;
            # only the ones generated here are new and get a DIST01 record.
            copied_thumbs = {f"thumb{'-large' * large}" for large, content in (source_thumbs or {}).items() if content}
            soubor.zaznamenej_distribuce([write for write in thumb_writes if write[0] not in copied_thumbs])
            for path, filename, child_content_type, child_content in old_children:
                # File names follow the same ident substitution as soubor.nazev in record_ident_change.
                if filename and ident_cely_old:
                    filename = filename.replace(
                        ident_cely_old.replace("-", ""),
                        self.record.ident_cely.replace("-", ""),
                    )
                self._save_file_child(uuid, path, filename, child_content_type, child_content)
            logger.debug(
                "core_repository_connector.migrate_binary_file.end",
                extra={
                    "uuid": uuid,
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            return rep_bin_file

    def get_binary_file(
        self,
        uuid,
        ident_cely_old=None,
        thumb_small=False,
        thumb_large=False,
        timestamp=None,
    ) -> RepositoryBinaryFile | None:
        """
        Vrací binary file.

        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
        :param ident_cely_old: Identifikátor ``ident_cely_old`` používaný pro dohledání cílového záznamu.
        :param thumb_small: Parametr ``thumb_small`` se předává do volání ``debug()``, ovlivňuje větvení podmínek.
        :param thumb_large: Parametr ``thumb_large`` se předává do volání ``debug()``, ovlivňuje větvení podmínek.
        :param timestamp: Časový údaj použitý při filtrování nebo výpočtu.
        :return: Načtená data odpovídající zadaným vstupům.
        """
        logger.debug(
            "core_repository_connector.get_binary_file.start",
            extra={
                "uuid": uuid,
                "ident_cely_old": ident_cely_old,
                "thumb_small": thumb_small,
                "thumb_large": thumb_large,
                "transaction": self.transaction_uid,
            },
        )
        if thumb_small:
            url = self._get_request_url(
                FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB,
                uuid=uuid,
                ident_cely=ident_cely_old,
            )
        elif thumb_large:
            url = self._get_request_url(
                FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE,
                uuid=uuid,
                ident_cely=ident_cely_old,
            )
        else:
            url = self._get_request_url(
                FedoraRequestType.GET_BINARY_FILE_CONTENT,
                uuid=uuid,
                ident_cely=ident_cely_old,
            )
        if thumb_small:
            response = self._send_request(url, FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB)
        elif thumb_large:
            response = self._send_request(url, FedoraRequestType.GET_BINARY_FILE_CONTENT_THUMB_LARGE)
        elif timestamp:
            url = self._get_request_url(
                FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE,
                uuid=uuid,
                ident_cely=ident_cely_old,
            )
            response = self._send_request(f"{url}/{timestamp}", FedoraRequestType.GET_BINARY_FILE_CONTENT_HISTORIE)
        else:
            response = self._send_request(url, FedoraRequestType.GET_BINARY_FILE_CONTENT)
        if response:
            file = io.BytesIO()
            file.write(response.content)
            file.seek(0)
            container_url = self._get_binary_file_container_url(uuid, ident_cely=ident_cely_old)
            rep_bin_file = RepositoryBinaryFile(container_url, file)
            logger.debug(
                "core_repository_connector.get_binary_file.end",
                extra={
                    "uuid": uuid,
                    "key": rep_bin_file.sha_512,
                    "ident_cely_old": ident_cely_old,
                    "thumb_small": thumb_small,
                    "thumb_large": thumb_large,
                    "transaction": self.transaction_uid,
                },
            )
            return rep_bin_file
        else:
            return None

    def update_binary_file(
        self,
        file_name,
        content_type,
        file: io.BytesIO,
        uuid: str,
        save_thumbs: bool = True,
    ) -> RepositoryBinaryFile:
        """
        Aktualizuje binary file.

        :param file_name: Parametr ``file_name`` se předává do volání ``debug()``, ``RepositoryBinaryFile()``.
        :param content_type: Parametr ``content_type`` slouží jako vstup pro logiku funkce ``update_binary_file``.
        :param file: Soubor nebo cesta k souboru používaná při operaci.
        :param uuid: Identifikátor ``uuid`` používaný pro dohledání cílového záznamu.
        :param save_thumbs: Parametr ``save_thumbs`` předává se do volání ``debug()``, ovlivňuje větvení podmínek.
        :return: Textová reprezentace UID transakce.
        """
        logger.debug(
            "core_repository_connector.update_binary_file.start",
            extra={
                "file": file_name,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
                "option": save_thumbs,
            },
        )
        url = self._get_request_url(FedoraRequestType.UPDATE_BINARY_FILE_CONTENT, uuid=uuid)
        rep_bin_file = RepositoryBinaryFile(self._get_binary_file_container_url(uuid), file, file_name)
        data = file.read()
        file_sha_512 = hashlib.sha512(data).hexdigest()
        headers = {
            "Content-Type": content_type,
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Digest": f"sha-512={file_sha_512}",
        }
        self._send_request(
            url,
            FedoraRequestType.UPDATE_BINARY_FILE_CONTENT,
            headers=headers,
            data=data,
        )
        if save_thumbs:
            rep_bin_file.thumb_writes = self.save_thumbs(file_name, file, uuid, True)
        logger.debug(
            "core_repository_connector.update_binary_file.end",
            extra={
                "uuid": uuid,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        return rep_bin_file

    # Container name holding the paradata of individual distributions.
    PARADATA_CONTAINER = "paradata"

    @staticmethod
    def _normalize_distribution_name(distribution: str, *, allow_orig: bool = False) -> str:
        """
        Ověří a normalizuje název distribuce použitý jako cesta kontejneru ve Fedoře.

        Pravidla jsou sdílená s validační fází importu (``core.distribution_names``), aby mapper
        i connector odmítly stejné hodnoty: vyhrazené názvy a segmenty, které by umožnily
        opustit kontejner souboru (``.``, ``..``, prázdný segment).

        :param distribution: Název distribuce z importu, např. ``ocr/alto-xml``.
        :param allow_orig: Pokud ``True``, je povolen název ``orig`` – používá se pro paradata,
            která lze připojit i k původní distribuci souboru.
        :return: Normalizovaný název bez okrajových lomítek a bílých znaků.
        :raises FedoraValidationError: Pokud je název prázdný, obsahuje nepovolený segment
            nebo je vyhrazený.
        """
        normalized = normalize_distribution_name(distribution)
        if not normalized:
            raise FedoraValidationError("core_repository_connector.distribution.empty_name")
        if has_unsafe_distribution_segments(normalized):
            raise FedoraValidationError("core_repository_connector.distribution.invalid_name")
        if is_reserved_distribution_name(normalized) and not (allow_orig and normalized == "orig"):
            raise FedoraValidationError("core_repository_connector.distribution.reserved_name")
        return normalized

    def _ensure_child_containers(self, uuid, path, ident_cely=None):
        """
        Zajistí existenci mezilehlých kontejnerů na cestě k distribuci nebo paradatům.

        Pro cestu ``ocr/alto-xml`` vznikne v případě potřeby kontejner ``ocr``; pro paradata
        i kontejner ``paradata``. Existence se nespoléhá na chování konkrétní verze Fedory,
        každý mezilehlý segment se ověří a případně založí explicitně. Za chybějící se považuje
        i kontejner se stavem 410 (tombstone po dřívějším smazání). Kontejner se zakládá PUTem
        přímo na jeho URL s hlavičkou ``Overwrite-Tombstone`` — tu Fedora respektuje jen u PUT;
        POST se Slugem by tombstone nepřepsal a kontejner by vznikl pod vygenerovaným názvem.

        :param uuid: UUID kontejneru souboru, pod kterým distribuce leží.
        :param path: Relativní cesta distribuce (poslední segment je binární obsah, nezakládá se zde).
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        """
        prefix = ""
        for segment in path.split("/")[:-1]:
            current = f"{prefix}/{segment}" if prefix else segment
            url = self._get_request_url(
                FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
                uuid=uuid,
                ident_cely=ident_cely,
                path=current,
            )
            response = self._send_request(url, FedoraRequestType.GET_DISTRIBUTION_CONTAINER)
            if response is None or response.status_code in (404, 410):
                container_url = self._get_request_url(
                    FedoraRequestType.CREATE_DISTRIBUTION_CONTAINER,
                    uuid=uuid,
                    ident_cely=ident_cely,
                    path=current,
                )
                headers = {
                    "Content-Type": "text/turtle",
                    "Overwrite-Tombstone": "true",
                }
                rdf = (
                    "@prefix dcterms: <http://purl.org/dc/terms/> . <> dcterms:creator "
                    f"<info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
                )
                self._send_request(
                    container_url,
                    FedoraRequestType.CREATE_DISTRIBUTION_CONTAINER,
                    headers=headers,
                    data=rdf,
                )
                logger.debug(
                    "core_repository_connector._ensure_child_containers.created",
                    extra={
                        "uuid": uuid,
                        "file": current,
                        "transaction": self.transaction_uid,
                    },
                )
            prefix = current

    @staticmethod
    def _file_child_write_payload(file: io.BytesIO, file_name, content_type, overwrite_tombstone) -> tuple:
        """
        Připraví obsah a hlavičky pro zápis binárního obsahu distribuce nebo paradat.

        Sdílí ho ``_save_file_child`` i ``_update_file_child``, aby se hlavičky zápisu nemohly
        rozejít. Obsah se vždy ukládá jako binární zdroj (``Link: ldp:NonRDFSource``) a nese
        SHA-512 digest, podle kterého Fedora ověří, že dorazil celý.

        :param file: Ukládaný binární obsah; čte se od začátku.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param overwrite_tombstone: Pokud ``True``, přidá hlavičku ``Overwrite-Tombstone``.
        :return: Dvojice ``(data, headers)`` pro PUT do Fedory.
        """
        file.seek(0)
        data = file.read()
        headers = {
            "Content-Type": content_type,
            "Content-Disposition": f'attachment; filename="{file_name}"'.encode("utf-8"),
            "Digest": f"sha-512={hashlib.sha512(data).hexdigest()}",
            "Link": NON_RDF_SOURCE_LINK,
        }
        if overwrite_tombstone:
            headers["Overwrite-Tombstone"] = "true"
        return data, headers

    def _save_file_child(
        self, uuid, path, file_name, content_type, file: io.BytesIO, ident_cely=None
    ) -> RepositoryBinaryFile:
        """
        Vytvoří nový binární kontejner pod kontejnerem souboru (distribuce nebo paradata).

        Obsah se vždy ukládá jako binární zdroj (``ldp:NonRDFSource``): bez hlavičky ``Link`` by
        Fedora obsah v RDF serializaci (např. paradata v ``application/ld+json``) rozparsovala
        jako RDF zdroj, který nemá ``fcr:metadata`` a nevrací původní bajty.

        Cílová URL je plně určena vstupem (uuid souboru a název distribuce), takže po dřívějším
        smazání téže distribuce na ní zůstává tombstone. Obsah se proto zakládá PUTem přímo na
        tuto URL s hlavičkou ``Overwrite-Tombstone`` (zadání #3527): Fedora ji respektuje jen
        u PUT, kdežto POST se Slugem kolidujícím s tombstonem uloží obsah pod vygenerovaný název
        a cílová cesta zůstane tombstonem. Hlavička se posílá bezpodmínečně, protože INSERT probíhá
        v samostatném importním běhu, do kterého se příznak ``override_tombstone`` mazací
        transakce nedostane.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta pod kontejnerem souboru, např. ``ocr/alto-xml``.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Binární obsah k uložení.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad uloženým obsahem s URL vzniklého kontejneru.
        """
        self._ensure_child_containers(uuid, path, ident_cely)
        data, headers = self._file_child_write_payload(file, file_name, content_type, overwrite_tombstone=True)
        url = self._get_request_url(
            FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        self._send_request(
            url,
            FedoraRequestType.CREATE_DISTRIBUTION_CONTENT,
            headers=headers,
            data=data,
        )
        self._update_creator(
            FedoraRequestType.DISTRIBUTION_CONTENT_UPDATE_RDF_DATA,
            uuid,
            ident_cely,
            path=path,
        )
        content_url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        logger.debug(
            "core_repository_connector._save_file_child.end",
            extra={
                "uuid": uuid,
                "value": path,
                "file": file_name,
                "transaction": self.transaction_uid,
            },
        )
        return RepositoryBinaryFile(content_url, file, file_name)

    def _update_file_child(
        self,
        uuid,
        path,
        file_name,
        content_type,
        file: io.BytesIO,
        ident_cely=None,
        overwrite_tombstone=False,
    ) -> RepositoryBinaryFile:
        """
        Přepíše obsah existujícího kontejneru distribuce nebo paradat.

        PUT na živý zdroj zakládá ve Fedoře novou verzi obsahu, takže historie zůstane dostupná
        stejně jako u ``update_binary_file``.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta pod kontejnerem souboru.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Nový binární obsah.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :param overwrite_tombstone: Pokud ``True``, přidá hlavičku ``Overwrite-Tombstone``. Používá se
            pro paradata, u kterých se nevede historie, takže nelze rozlišit aktualizaci živého zdroje
            od opětovného nahrání na URL po dřívějším smazání, kde zůstal tombstone.
        :return: Wrapper nad uloženým obsahem s URL kontejneru.
        """
        url = self._get_request_url(
            FedoraRequestType.UPDATE_DISTRIBUTION_CONTENT,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        data, headers = self._file_child_write_payload(file, file_name, content_type, overwrite_tombstone)
        self._send_request(
            url,
            FedoraRequestType.UPDATE_DISTRIBUTION_CONTENT,
            headers=headers,
            data=data,
        )
        self._update_creator(
            FedoraRequestType.DISTRIBUTION_CONTENT_UPDATE_RDF_DATA,
            uuid,
            ident_cely,
            path=path,
        )
        logger.debug(
            "core_repository_connector._update_file_child.end",
            extra={
                "uuid": uuid,
                "value": path,
                "file": file_name,
                "transaction": self.transaction_uid,
            },
        )
        return RepositoryBinaryFile(url, file, file_name)

    def _delete_file_child(self, uuid, path, ident_cely=None):
        """
        Smaže kontejner distribuce nebo paradat.

        Tombstone se záměrně neodstraňuje: případné opětovné nahrání téže distribuce jej přepíše
        hlavičkou ``Overwrite-Tombstone`` v ``_save_file_child``.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta pod kontejnerem souboru.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        """
        url = self._get_request_url(
            FedoraRequestType.DELETE_DISTRIBUTION,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        self._send_request(url, FedoraRequestType.DELETE_DISTRIBUTION)
        logger.debug(
            "core_repository_connector._delete_file_child.end",
            extra={"uuid": uuid, "file": path, "transaction": self.transaction_uid},
        )

    def _get_file_child(self, uuid, path, ident_cely=None) -> Optional[RepositoryBinaryFile]:
        """
        Načte obsah kontejneru distribuce nebo paradat.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta pod kontejnerem souboru.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad načteným obsahem s vyplněným ``content_type`` (MIME typ uložený ve Fedoře),
            nebo ``None``, pokud kontejner neexistuje.
        """
        url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_CONTENT,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        response = self._send_request(url, FedoraRequestType.GET_DISTRIBUTION_CONTENT)
        if response is None:
            return None
        file = io.BytesIO()
        file.write(response.content)
        file.seek(0)
        rep_bin_file = RepositoryBinaryFile(url, file, self._filename_from_content_disposition(response.headers))
        rep_bin_file.content_type = response.headers.get("Content-Type")
        return rep_bin_file

    @staticmethod
    def _filename_from_content_disposition(headers) -> Optional[str]:
        """
        Vrátí název souboru z hlavičky ``Content-Disposition`` odpovědi Fedory.

        Fedora hlavičku sestavuje z uloženého ``ebucore:filename``, tedy z názvu zapsaného při
        uložení nebo přejmenování obsahu. Název zapisujeme jako UTF-8, ``requests`` ale hlavičky
        dekóduje jako latin-1, proto se diakritika převede zpět; nejde-li to, vrátí se název beze změny.

        :param headers: Hlavičky odpovědi.
        :return: Uložený název souboru, nebo ``None``, pokud ho hlavička nenese.
        """
        value = headers.get("Content-Disposition")
        if not value:
            return None
        message = Message()
        message["Content-Disposition"] = value
        filename = message.get_filename()
        if not filename:
            return None
        try:
            return filename.encode("latin-1").decode("utf-8")
        except UnicodeError:
            return filename

    def save_distribution(
        self,
        uuid,
        distribution,
        file_name,
        content_type,
        file: io.BytesIO,
        ident_cely=None,
    ) -> RepositoryBinaryFile:
        """
        Uloží novou alternativní distribuci souboru do kontejneru ``file/{uuid}/{distribution}``.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``ocr/alto-xml``.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Binární obsah distribuce.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad uloženým obsahem.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        distribution = self._normalize_distribution_name(distribution)
        return self._save_file_child(uuid, distribution, file_name, content_type, file, ident_cely)

    def update_distribution(
        self,
        uuid,
        distribution,
        file_name,
        content_type,
        file: io.BytesIO,
        ident_cely=None,
    ) -> RepositoryBinaryFile:
        """
        Přepíše obsah existující alternativní distribuce souboru.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``ocr/alto-xml``.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Nový binární obsah distribuce.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad uloženým obsahem.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        distribution = self._normalize_distribution_name(distribution)
        return self._update_file_child(uuid, distribution, file_name, content_type, file, ident_cely)

    def delete_distribution(self, uuid, distribution, ident_cely=None):
        """
        Smaže alternativní distribuci souboru včetně jejích paradat.

        Paradata leží mimo kontejner distribuce (``paradata/{distribuce}``), takže je smazání
        distribuce samo neodstraní; bez distribuce ale nesmí zůstat. Maže se jen tehdy, když
        paradata existují — DELETE neexistujícího zdroje by odvolal celou Fedora transakci.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``ocr/alto-xml``.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        :raises FedoraNoResponseError: Pokud repozitář na dotaz na existenci paradat neodpoví.
        """
        distribution = self._normalize_distribution_name(distribution)
        self._delete_file_child(uuid, distribution, ident_cely)
        if self.paradata_exists(uuid, distribution, ident_cely):
            self.delete_paradata(uuid, distribution, ident_cely)

    def get_distribution(self, uuid, distribution, ident_cely=None) -> Optional[RepositoryBinaryFile]:
        """
        Načte obsah alternativní distribuce souboru.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``ocr/alto-xml``.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad načteným obsahem, nebo ``None``, pokud distribuce neexistuje.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        distribution = self._normalize_distribution_name(distribution)
        return self._get_file_child(uuid, distribution, ident_cely)

    def distribution_exists(self, uuid, distribution, ident_cely=None) -> bool:
        """
        Zjistí, zda ve Fedoře existuje kontejner dané distribuce souboru.

        Dotazuje se na ``fcr:metadata`` distribuce, aby se nepřenášel binární obsah. Smazaná
        distribuce vrací ``410`` (tombstone) a považuje se za neexistující – stejně jako ``404``.
        Na rozdíl od zápisových metod je povolen i název ``orig`` a náhledy, protože jde
        o čistě čtecí dotaz, kterým se lze ptát na libovolný kontejner souboru.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``ocr/alto-xml``.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: ``True``, pokud kontejner existuje, jinak ``False``.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví – existenci nelze určit a volající
            se nesmí spolehnout na domnělou neexistenci.
        """
        return self._container_exists(
            uuid,
            self._normalize_distribution_name(distribution, allow_orig=True),
            ident_cely,
        )

    def _container_exists(self, uuid, path, ident_cely=None) -> bool:
        """
        Zjistí, zda ve Fedoře existuje kontejner na zadané cestě pod souborem.

        Cestu už nevaliduje — volající ji buď ověřil, nebo si ji sám sestavil (paradata).
        Díky tomu neprochází vnitřně skládaná cesta ``paradata/{distribuce}`` kontrolou
        vyhrazených názvů, která by ji odmítla, přestože ji vytvořil sám connector.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta pod kontejnerem souboru.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: ``True``, pokud kontejner existuje, jinak ``False``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_METADATA,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        response = self._send_request(url, FedoraRequestType.GET_DISTRIBUTION_METADATA)
        if response is None:
            raise FedoraNoResponseError(url, "No Fedora response", None, fedora_transaction=self.transaction)
        exists = str(response.status_code)[0] == "2"
        logger.debug(
            "core_repository_connector.distribution_exists.end",
            extra={
                "uuid": uuid,
                "file": path,
                "status_code": response.status_code,
                "option": exists,
                "transaction": self.transaction_uid,
            },
        )
        return exists

    def get_historie_distribution(self, uuid, distribution, ident_cely=None) -> list:
        """
        Vrátí verze kontejneru distribuce z ``fcr:versions``.

        Používá se pro doplnění historie u náhledů vzniklých dřív, než se pro ně historie
        zapisovala; z časů verzí lze rekonstruovat první nahrání i následné aktualizace.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, např. ``thumb``.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Seznam slovníků ``{"datetime": …, "timestamp": …}`` seřazený tak, jak jej vrátila
            Fedora; prázdný seznam, pokud kontejner neexistuje nebo verze nemá.
        """
        distribution = self._normalize_distribution_name(distribution, allow_orig=True)
        url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_HISTORIE,
            uuid=uuid,
            ident_cely=ident_cely,
            path=distribution,
        )
        response = self._send_request(
            url,
            FedoraRequestType.GET_DISTRIBUTION_HISTORIE,
            headers={"Accept": "text/turtle"},
        )
        if response is None or str(response.status_code)[0] != "2":
            return []
        return self.parse_historie(response.text)

    def paradata_exists(self, uuid, distribution, ident_cely=None) -> bool:
        """
        Zjistí, zda ve Fedoře existují paradata dané distribuce.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: ``True``, pokud kontejner paradat existuje, jinak ``False``.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        # ``_get_paradata_path`` název distribuce ověří sám; výsledná cesta pod ``paradata/``
        # už znovu validovat nesmí, protože ``paradata`` je vyhrazený prefix.
        return self._container_exists(uuid, self._get_paradata_path(distribution), ident_cely)

    def has_paradata(self, uuid, ident_cely=None) -> bool:
        """
        Zjistí, zda má soubor ve Fedoře kontejner ``paradata`` pro paradata libovolné distribuce.

        Slouží jako levné předběžné ověření pro tabulku souborů: naprostá většina souborů paradata
        nemá, takže jedním dotazem odpadne ověřování každé distribuce zvlášť přes ``paradata_exists``.

        Na rozdíl od ``_container_exists`` se dotazuje přímo na URL kontejneru: ``paradata`` je RDF
        kontejner, nikoli binární obsah, takže ``fcr:metadata`` nemá a Fedora by vrátila ``404``.

        :param uuid: UUID kontejneru souboru.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: ``True``, pokud kontejner ``paradata`` existuje, jinak ``False``.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
            uuid=uuid,
            ident_cely=ident_cely,
            path=self.PARADATA_CONTAINER,
        )
        response = self._send_request(url, FedoraRequestType.GET_DISTRIBUTION_CONTAINER)
        if response is None:
            raise FedoraNoResponseError(url, "No Fedora response", None, fedora_transaction=self.transaction)
        return str(response.status_code)[0] == "2"

    def find_distribution_path_conflict(self, uuid, distribution, ident_cely=None) -> Optional[str]:
        """
        Najde ve Fedoře zdroj, který by znemožnil založit distribuci na zadané cestě.

        Kontrola dávky (``find_distribution_prefix_collisions``) porovnává jen názvy jednoho CSV;
        tato metoda doplňuje stav, který už ve Fedoře je. Viz ``_find_path_conflict``.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název zakládané distribuce, např. ``ocr/alto-xml``.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Cesta konfliktního zdroje pod souborem, nebo ``None``, pokud konflikt není.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        return self._find_path_conflict(uuid, self._normalize_distribution_name(distribution), ident_cely)

    def find_paradata_path_conflict(self, uuid, distribution, ident_cely=None) -> Optional[str]:
        """
        Najde ve Fedoře zdroj, který by znemožnil založit paradata dané distribuce.

        Kontejner ``paradata`` sám je kontejnerem záměrně, takže se jako konflikt nehodnotí.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Cesta konfliktního zdroje pod souborem, nebo ``None``, pokud konflikt není.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        return self._find_path_conflict(uuid, self._get_paradata_path(distribution), ident_cely, skip_segments=1)

    def _find_path_conflict(self, uuid, path, ident_cely=None, skip_segments=0) -> Optional[str]:
        """
        Najde zdroj, kvůli kterému by zápis binárního obsahu na cestu ve Fedoře selhal.

        Konflikt nastane ve dvou případech: některý nadřazený segment cesty už je binárním
        obsahem (např. ``thumb`` při zakládání ``thumb/x``), takže pod ním nelze založit kontejner,
        nebo na samotné cestě už je kontejner s potomky (např. ``ocr`` při existujícím
        ``ocr/alto-xml``), který nelze přepsat binárním obsahem. Binární obsah se pozná podle
        ``fcr:metadata``, které mají jen binární zdroje; obsah se tak nestahuje.

        Volá se jen pro INSERT po ověření, že cesta sama binárním obsahem není. Tombstone (410)
        konfliktem není, zápis jej přepíše hlavičkou ``Overwrite-Tombstone``.

        :param uuid: UUID kontejneru souboru.
        :param path: Relativní cesta zakládaného binárního obsahu pod kontejnerem souboru.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :param skip_segments: Počet úvodních segmentů, které jsou kontejnerem záměrně (``paradata``).
        :return: Cesta konfliktního zdroje, nebo ``None``, pokud konflikt není.
        :raises FedoraNoResponseError: Pokud repozitář neodpoví.
        """
        segments = path.split("/")
        for depth in range(skip_segments + 1, len(segments)):
            ancestor = "/".join(segments[:depth])
            if self._container_exists(uuid, ancestor, ident_cely):
                return ancestor
        url = self._get_request_url(
            FedoraRequestType.GET_DISTRIBUTION_CONTAINER,
            uuid=uuid,
            ident_cely=ident_cely,
            path=path,
        )
        response = self._send_request(url, FedoraRequestType.GET_DISTRIBUTION_CONTAINER)
        if response is None:
            raise FedoraNoResponseError(url, "No Fedora response", None, fedora_transaction=self.transaction)
        if str(response.status_code)[0] == "2":
            return path
        return None

    def _get_paradata_path(self, distribution) -> str:
        """
        Sestaví cestu paradat pro zadanou distribuci.

        Paradata lze připojit i k původní distribuci ``orig``, proto je tento název na rozdíl
        od alternativních distribucí povolen.

        :param distribution: Název distribuce, ke které paradata patří.
        :return: Relativní cesta ``paradata/{distribution}`` pod kontejnerem souboru.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        distribution = self._normalize_distribution_name(distribution, allow_orig=True)
        return f"{self.PARADATA_CONTAINER}/{distribution}"

    def save_paradata(
        self,
        uuid,
        distribution,
        file_name,
        content_type,
        file: io.BytesIO,
        ident_cely=None,
    ) -> RepositoryBinaryFile:
        """
        Uloží paradata distribuce do kontejneru ``file/{uuid}/paradata/{distribution}``.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Binární obsah paradat.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad uloženým obsahem.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        return self._save_file_child(
            uuid,
            self._get_paradata_path(distribution),
            file_name,
            content_type,
            file,
            ident_cely,
        )

    def update_paradata(
        self,
        uuid,
        distribution,
        file_name,
        content_type,
        file: io.BytesIO,
        ident_cely=None,
    ) -> RepositoryBinaryFile:
        """
        Přepíše obsah existujících paradat distribuce.

        Zápis se posílá s hlavičkou ``Overwrite-Tombstone``: paradata nemají vlastní historii ani
        databázový záznam, takže nelze ověřit, zda cílová URL patří živému zdroji, nebo zda na ní
        po dřívějším smazání paradat zůstal tombstone, který by PUT odmítl stavem 410.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param file_name: Název souboru zapsaný do ``Content-Disposition``.
        :param content_type: MIME typ ukládaného obsahu.
        :param file: Nový binární obsah paradat.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad uloženým obsahem.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        return self._update_file_child(
            uuid,
            self._get_paradata_path(distribution),
            file_name,
            content_type,
            file,
            ident_cely,
            overwrite_tombstone=True,
        )

    def delete_paradata(self, uuid, distribution, ident_cely=None):
        """
        Smaže paradata distribuce.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        self._delete_file_child(uuid, self._get_paradata_path(distribution), ident_cely)

    def get_paradata(self, uuid, distribution, ident_cely=None) -> Optional[RepositoryBinaryFile]:
        """
        Načte obsah paradat distribuce.

        :param uuid: UUID kontejneru souboru.
        :param distribution: Název distribuce, ke které paradata patří.
        :param ident_cely: Identifikátor záznamu; není-li zadán, použije se ident navázaného záznamu.
        :return: Wrapper nad načteným obsahem, nebo ``None``, pokud paradata neexistují.
        :raises FedoraValidationError: Pokud je název distribuce vyhrazený nebo neplatný.
        """
        return self._get_file_child(uuid, self._get_paradata_path(distribution), ident_cely)

    EBUCORE_FILENAME_PREDICATE = "http://www.ebu.ch/metadata/ontologies/ebucore/ebucore#filename"
    LDP_CONTAINS_PREDICATE = "http://www.w3.org/ns/ldp#contains"

    def update_file_name(self, soubor, old_nazev, new_nazev):
        """
        Přejmenuje soubor ve Fedoře – upraví ``ebucore:filename`` u souboru i všech jeho potomků.

        Potomci (distribuce a paradata jako náhledy) se zjišťují dynamicky čtením ``ldp:contains``
        kontejneru souboru, protože jejich skutečné zastoupení nelze předem předvídat. U každého
        potomka se v hodnotě ``ebucore:filename`` nahradí podřetězec odpovídající starému názvu bez
        přípony za nový, takže se zachová případná odlišná přípona či dekorace potomka.

        :param soubor: Přejmenovávaný soubor s atributem ``repository_uuid``.
        :param old_nazev: Původní název souboru (včetně přípony).
        :param new_nazev: Nový název souboru (včetně přípony).

            :raises FedoraError: Vyvolá se, pokud soubor nemá ``repository_uuid``, kontejner není
                dostupný, byla překročena maximální hloubka rekurze, nebo se nepřejmenoval ani jeden
                potomek – aby se DB transakce rollbackla a nerozešla se s Fedorou.
        """
        uuid = soubor.repository_uuid
        if not uuid:
            logger.warning(
                "core_repository_connector.update_file_name.no_uuid",
                extra={
                    "pk": getattr(soubor, "pk", None),
                    "ident_cely": self.record.ident_cely,
                },
            )
            # Bez UUID nelze soubor ve Fedoře najít – vyhodíme výjimku, aby se DB transakce
            # rollbackla a nedošlo k rozejití DB a Fedory (falešný úspěch).
            raise FedoraError(
                self.record.ident_cely,
                "core_repository_connector.update_file_name.no_uuid",
                None,
                fedora_transaction=self.transaction,
            )
        old_base = os.path.splitext(old_nazev)[0]
        new_base = os.path.splitext(new_nazev)[0]
        logger.debug(
            "core_repository_connector.update_file_name.start",
            extra={
                "uuid": uuid,
                "old": old_nazev,
                "new": new_nazev,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        container_url = f"{self.get_base_url()}/record/{self.record.ident_cely}/file/{uuid}"
        renamed_count = self._rename_filenames_in_container(container_url, old_base, new_base, depth=0)
        if renamed_count == 0:
            # Nic se nepřejmenovalo (prázdný kontejner nebo žádný potomek neodpovídá starému názvu) –
            # nesmíme potvrdit úspěch, jinak by DB obsahovala nový název, ale Fedora starý.
            logger.warning(
                "core_repository_connector.update_file_name.nothing_renamed",
                extra={
                    "uuid": uuid,
                    "ident_cely": self.record.ident_cely,
                    "old": old_base,
                },
            )
            raise FedoraError(
                container_url,
                "core_repository_connector.update_file_name.nothing_renamed",
                None,
                fedora_transaction=self.transaction,
            )
        logger.debug(
            "core_repository_connector.update_file_name.end",
            extra={
                "uuid": uuid,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    # Maximální hloubka rekurze při průchodu potomky souboru (ochrana proti zacyklení).
    MAX_RENAME_DEPTH = 20

    def _rename_filenames_in_container(self, container_url, old_base, new_base, depth):
        """
        Rekurzivně projde kontejner a přejmenuje ``ebucore:filename`` u všech binárních potomků.

        Potomci se zjišťují dynamicky z ``ldp:contains``. Pokud potomek není binární soubor (nemá
        ``fcr:metadata``), zanoří se do něj jako do kontejneru – tím se pokryjí i vnořené distribuce
        a paradata (např. ``file/{soubor}/paradata/{child}``), jejichž zastoupení nelze předvídat.
        Stejný průchod používá ``_collect_file_children``; změnu protokolu je třeba promítnout do obou.

        :param container_url: URL kontejneru, jehož potomci se procházejí.
        :param old_base: Původní název souboru bez přípony.
        :param new_base: Nový název souboru bez přípony.
        :param depth: Aktuální hloubka rekurze.
        :return: Počet úspěšně odeslaných PATCH úprav ``ebucore:filename`` v celém podstromu.
        """
        if depth > self.MAX_RENAME_DEPTH:
            logger.warning(
                "core_repository_connector._rename_filenames_in_container.max_depth_reached",
                extra={"request_url": container_url, "depth": depth},
            )
            # Nesmíme vrátit 0 a pokračovat – mělčí potomci už mohou být přejmenovaní a záznam by
            # se uložil jako úspěch, přestože hlubší potomci by zůstali se starým názvem.
            raise FedoraError(
                container_url,
                "core_repository_connector._rename_filenames_in_container.max_depth_reached",
                None,
                fedora_transaction=self.transaction,
            )
        container_response = self._send_request(
            container_url,
            FedoraRequestType.GET_BINARY_FILE_CHILDREN,
            headers={"Accept": "application/n-triples"},
        )
        if container_response is None or str(container_response.status_code)[0] != "2":
            logger.warning(
                "core_repository_connector.update_file_name.container_unavailable",
                extra={
                    "request_url": container_url,
                    "ident_cely": self.record.ident_cely,
                },
            )
            raise FedoraError(
                container_url,
                "core_repository_connector.update_file_name.container_unavailable",
                (container_response.status_code if container_response is not None else None),
                fedora_transaction=self.transaction,
            )
        renamed_count = 0
        for child_url in self._parse_ldp_children(container_response.text):
            is_binary, patches = self._rename_child_filename(child_url, old_base, new_base)
            if is_binary:
                renamed_count += patches
            else:
                # Potomek není binární soubor – jde o (pod)kontejner, zanoříme se hlouběji.
                renamed_count += self._rename_filenames_in_container(child_url, old_base, new_base, depth + 1)
        return renamed_count

    def _collect_file_children(self, uuid, ident_cely, container_url=None, depth=0) -> list:
        """
        Načte alternativní distribuce a paradata souboru, aby je šlo zkopírovat jinam.

        Potomci se zjišťují stejně jako v ``_rename_filenames_in_container``: z ``ldp:contains``
        kontejneru a podle ``fcr:metadata`` (404 znamená kontejner, do kterého se zanoří). Kontejnery
        vznikající při importu souboru (``orig``, ``thumb``, ``thumb-large``) se vynechají, protože
        je ``migrate_binary_file`` kopíruje sám. Volá se na netransakčním spojení, protože starý
        kontejner už transakce změny identifikátoru smazala.

        :param uuid: UUID kontejneru souboru na starém umístění.
        :param ident_cely: Identifikátor záznamu, pod kterým soubor leží (starý identifikátor).
        :param container_url: URL právě procházeného kontejneru; ``None`` znamená kontejner souboru.
        :param depth: Aktuální hloubka rekurze.
        :return: Seznam čtveřic ``(relativni_cesta, nazev_souboru, mime_typ, obsah)`` binárních potomků.
        :raises FedoraError: Pokud kontejner nebo metadata potomka nejsou dostupné, nebo byla překročena
            maximální hloubka rekurze — aby změna identifikátoru neproběhla se ztrátou dat.
        """
        file_url = f"{self.get_base_url()}/record/{ident_cely}/file/{uuid}"
        container_url = container_url or file_url
        if depth > self.MAX_RENAME_DEPTH:
            raise FedoraError(
                container_url,
                "core_repository_connector._collect_file_children.max_depth_reached",
                None,
                fedora_transaction=self.transaction,
            )
        response = self._send_request(
            container_url,
            FedoraRequestType.GET_BINARY_FILE_CHILDREN,
            headers={"Accept": "application/n-triples"},
        )
        if response is None or str(response.status_code)[0] != "2":
            raise FedoraError(
                container_url,
                "core_repository_connector._collect_file_children.container_unavailable",
                response.status_code if response is not None else None,
                fedora_transaction=self.transaction,
            )
        filename_pattern = re.compile(r"<" + re.escape(self.EBUCORE_FILENAME_PREDICATE) + r">\s+\"((?:[^\"\\]|\\.)*)\"")
        children = []
        for child_url in self._parse_ldp_children(response.text):
            path = child_url[len(file_url) + 1 :]
            if depth == 0 and path in IMPLICIT_DISTRIBUTION_NAMES:
                continue
            metadata_url = f"{child_url}/fcr:metadata"
            metadata = self._send_request(
                metadata_url,
                FedoraRequestType.GET_BINARY_FILE_CHILD_RDF,
                headers={"Accept": "application/n-triples"},
            )
            if metadata is not None and metadata.status_code == 404:
                children += self._collect_file_children(uuid, ident_cely, child_url, depth + 1)
                continue
            if metadata is None or str(metadata.status_code)[0] != "2":
                raise FedoraError(
                    metadata_url,
                    "core_repository_connector._collect_file_children.metadata_unavailable",
                    metadata.status_code if metadata is not None else None,
                    fedora_transaction=self.transaction,
                )
            filenames = filename_pattern.findall(metadata.text)
            rep_bin_file = self._get_file_child(uuid, path, ident_cely)
            if rep_bin_file is None:
                raise FedoraError(
                    child_url,
                    "core_repository_connector._collect_file_children.content_unavailable",
                    None,
                    fedora_transaction=self.transaction,
                )
            children.append(
                (
                    path,
                    filenames[0] if filenames else path,
                    rep_bin_file.content_type,
                    rep_bin_file.content,
                )
            )
        return children

    def _parse_ldp_children(self, ntriples_text):
        """
        Vyparsuje URL potomků (``ldp:contains``) z n-triples reprezentace kontejneru.

        :param ntriples_text: Text odpovědi ve formátu n-triples.
        :return: Seznam URL potomků.
        """
        pattern = re.compile(r"<[^>]+>\s+<" + re.escape(self.LDP_CONTAINS_PREDICATE) + r">\s+<([^>]+)>\s*\.")
        return pattern.findall(ntriples_text)

    def _rename_child_filename(self, child_url, old_base, new_base):
        """
        Upraví ``ebucore:filename`` binárního potomka, pokud jeho hodnota obsahuje starý název.

        :param child_url: URL potomka.
        :param old_base: Původní název souboru bez přípony.
        :param new_base: Nový název souboru bez přípony.
        :return: Dvojice ``(is_binary, patch_count)`` – ``is_binary`` je ``True`` pro binární soubor
            (má ``fcr:metadata``), ``False`` pro kontejner (volající se do něj má zanořit);
            ``patch_count`` je počet odeslaných úprav ``ebucore:filename``.
        """
        metadata_url = f"{child_url}/fcr:metadata"
        metadata_response = self._send_request(
            metadata_url,
            FedoraRequestType.GET_BINARY_FILE_CHILD_RDF,
            headers={"Accept": "application/n-triples"},
        )
        if metadata_response is None:
            raise FedoraError(
                metadata_url,
                "core_repository_connector._rename_child_filename.metadata_unavailable",
                None,
                fedora_transaction=self.transaction,
            )
        if metadata_response.status_code == 404:
            # Potomek nemá fcr:metadata – není to binární soubor, ale kontejner.
            return False, 0
        if str(metadata_response.status_code)[0] != "2":
            logger.warning(
                "core_repository_connector._rename_child_filename.metadata_unavailable",
                extra={
                    "request_url": child_url,
                    "status_code": metadata_response.status_code,
                },
            )
            raise FedoraError(
                metadata_url,
                "core_repository_connector._rename_child_filename.metadata_unavailable",
                metadata_response.status_code,
                fedora_transaction=self.transaction,
            )
        filename_pattern = re.compile(r"<" + re.escape(self.EBUCORE_FILENAME_PREDICATE) + r">\s+\"((?:[^\"\\]|\\.)*)\"")
        patch_count = 0
        for old_value in set(filename_pattern.findall(metadata_response.text)):
            if old_base and old_base in old_value:
                new_value = old_value.replace(old_base, new_base)
                if new_value == old_value:
                    continue
                data = (
                    f"PREFIX ebucore: <{self.EBUCORE_FILENAME_PREDICATE.rsplit('#', 1)[0]}#>\n"
                    f'DELETE {{ <> ebucore:filename "{old_value}" . }}\n'
                    f'INSERT {{ <> ebucore:filename "{new_value}" . }}\n'
                    "WHERE { }"
                )
                self._send_request(
                    metadata_url,
                    FedoraRequestType.BINARY_FILE_CHILD_UPDATE_RDF_DATA,
                    headers={"Content-Type": "application/sparql-update"},
                    data=data,
                )
                patch_count += 1
        return True, patch_count

    def delete_binary_file(self, soubor):
        """
        Odstraní binary file.

        :param soubor: Parametr ``soubor`` se předává do volání ``debug()``, ``_get_request_url()``, pracuje se s atributy ``repository_uuid``, ``pk``, ovlivňuje větvení podmínek.
        """
        from core.models import Soubor

        soubor: Soubor
        if soubor.repository_uuid:
            logger.debug(
                "core_repository_connector.delete_binary_file.start",
                extra={
                    "uuid": soubor.repository_uuid,
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            headers = {"Content-Type": "application/sparql-update"}
            data = "INSERT DATA {<> <http://purl.org/dc/terms/type> 'deleted'}"
            url = self._get_request_url(FedoraRequestType.DELETE_BINARY_FILE, uuid=soubor.repository_uuid)
            self._send_request(url, FedoraRequestType.DELETE_BINARY_FILE, headers=headers, data=data)
            logger.debug(
                "core_repository_connector.delete_binary_file.end",
                extra={
                    "uuid": soubor.repository_uuid,
                    "ident_cely": self.record.ident_cely,
                },
            )
        else:
            logger.debug(
                "core_repository_connector.delete_binary_file.no_repository_uuid",
                extra={
                    "pk": soubor.pk,
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )

    def delete_binary_file_completely(self, soubor):
        """
        Odstraní binary file completely.

        :param soubor: Parametr ``soubor`` se předává do volání ``debug()``, ``_get_request_url()``, pracuje se s atributy ``repository_uuid``.
        """
        logger.debug(
            "core_repository_connector.delete_binary_file_completely.start",
            extra={
                "uuid": soubor.repository_uuid,
                "ident_cely": self.record.ident_cely,
            },
        )
        from core.models import Soubor

        soubor: Soubor
        url = self._get_request_url(FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY, uuid=soubor.repository_uuid)
        self._send_request(url, FedoraRequestType.DELETE_BINARY_FILE_COMPLETELY)
        logger.debug(
            "core_repository_connector.delete_binary_file_completely.end",
            extra={
                "uuid": soubor.repository_uuid,
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def delete_container(self, delete_tombstone=True, delete_link=True):
        """
        Odstraní container. v aplikaci.

        :param delete_tombstone: Pokud ``True``, smaže i tombstone záznamu.
        :param delete_link: Pokud ``True``, odstraní také link kontejner v ``/model/<typ>/member/`` i jeho tombstone.
        """
        if delete_link:
            self._delete_link()
        logger.debug(
            "core_repository_connector.delete_container.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.DELETE_CONTAINER)
        self._send_request(url, FedoraRequestType.DELETE_CONTAINER)
        if delete_tombstone:
            url = self._get_request_url(FedoraRequestType.DELETE_TOMBSTONE)
            self._send_request(url, FedoraRequestType.DELETE_TOMBSTONE)
        logger.debug(
            "core_repository_connector.delete_container.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def _delete_link(self, ident_cely=None):
        """
        Odstraní link.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``_get_request_url()``.
        :return: Vrací výsledek operace odstranění.
        """
        logger.debug(
            "core_repository_connector.delete_link.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.DELETE_LINK_CONTAINER, ident_cely=ident_cely)
        self._send_request(url, FedoraRequestType.DELETE_LINK_CONTAINER)
        url = self._get_request_url(FedoraRequestType.DELETE_LINK_TOMBSTONE, ident_cely=ident_cely)
        self._send_request(url, FedoraRequestType.DELETE_LINK_TOMBSTONE)
        logger.debug(
            "core_repository_connector.delete_link.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def record_deletion(self):
        """Označí záznam jako smazaný v Fedoře přidáním 'deleted' markeru.

        Pokud má navázaná transakce ``override_tombstone == True`` (čte se přes
        ``self.override_tombstone``), přidá k POST požadavku, který vytváří proxy
        ``/model/deleted/member/<ident_cely>``, hlavičku ``Overwrite-Tombstone: true``.
        Cyklus INSERT → DELETE → INSERT → DELETE totiž zanechá na této URL tombstone,
        který by jinak druhý DELETE tiše rozbil; hlavička dovolí Fedoře tombstone
        při opětovném vytvoření proxy přepsat.
        """
        logger.debug(
            "core_repository_connector.record_deletion.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )
        url = self._get_request_url(FedoraRequestType.GET_DELETED_LINK, ident_cely=self.record.ident_cely)
        result = self._send_request(url, FedoraRequestType.GET_DELETED_LINK)
        if result is not None and result.status_code != 404:
            logger.debug(
                "core_repository_connector.record_deletion.already_exists",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
        else:
            logger.debug(
                "core_repository_connector.record_deletion.adding_link",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "transaction": self.transaction_uid,
                },
            )
            headers = {"Content-Type": "application/sparql-update"}
            data = """PREFIX dcterms: <http://purl.org/dc/terms/>
DELETE WHERE { <> dcterms:type ?restored .};
INSERT DATA { <> dcterms:type "deleted" .};"""
            url = self._get_request_url(FedoraRequestType.RECORD_DELETION_MOVE_MEMBERS)
            self._send_request(
                url,
                FedoraRequestType.RECORD_DELETION_MOVE_MEMBERS,
                headers=headers,
                data=data,
            )
            headers = {"Slug": self.record.ident_cely, "Content-Type": "text/turtle"}
            if self.override_tombstone:
                headers["Overwrite-Tombstone"] = "true"
            data = (
                "@prefix ore: <http://www.openarchives.org/ore/terms/> . "
                "@prefix dcterms: <http://purl.org/dc/terms/> . "
                f"<> ore:proxyFor <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.record.ident_cely}> ; "
                f"dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
            )
            url = self._get_request_url(FedoraRequestType.RECORD_DELETION_ADD_MARK)
            self._send_request(
                url,
                FedoraRequestType.RECORD_DELETION_ADD_MARK,
                headers=headers,
                data=data,
            )
        logger.debug(
            "core_repository_connector.record_deletion.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "transaction": self.transaction_uid,
            },
        )

    def add_replaces_triple(self, ident_cely_old, ident_cely_new=None):
        """
        Přidá trojici ``dcterms:replaces`` do záznamu nového identifikátoru.

        :param ident_cely_old: Starý identifikátor, na který má nový záznam odkazovat.
        :param ident_cely_new: Nový identifikátor; pokud není zadán, použije se ``self.record.ident_cely``.
        """
        ident_cely_new = ident_cely_new or self.record.ident_cely
        data = (
            f"INSERT DATA {{<> <http://purl.org/dc/terms/replaces> "
            f"<info:fedora/{settings.FEDORA_SERVER_NAME}/record/{ident_cely_old}>}}"
        )
        headers = {"Content-Type": "application/sparql-update"}
        url = self._get_request_url(FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_2, ident_cely=ident_cely_new)
        self._send_request(
            url,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_2,
            headers=headers,
            data=data,
        )

    def record_ident_change(self, ident_cely_old, delete_container=True):
        """
        Přejmenuje kontejner v Fedoře na základě změny identifikátoru záznamu.

        :param ident_cely_old: Starý identifikátor ``ident_cely``; používá se k dohledání původního kontejneru.
        :param delete_container: Pokud True, smaže původní kontejner po přejmenování.
        :raises IdentChangeFedoraError: Vyvolá se, pokud staný identifikátor není zadán nebo se rovná novému.
        """
        logger.debug(
            "core_repository_connector.record_ident_change.start",
            extra={
                "ident_cely": self.record.ident_cely,
                "ident_cely_old": ident_cely_old,
                "transaction": self.transaction_uid,
            },
        )
        if ident_cely_old is None or self.record.ident_cely == ident_cely_old:
            logger.error(
                "core_repository_connector.record_ident_change.no_ident_cely_old",
                extra={
                    "ident_cely": self.record.ident_cely,
                    "ident_cely_old": ident_cely_old,
                },
            )
            raise IdentChangeFedoraError()
        headers = {"Slug": ident_cely_old, "Content-Type": "text/turtle"}
        data = (
            "@prefix ore: <http://www.openarchives.org/ore/terms/> . "
            "@prefix dcterms: <http://purl.org/dc/terms/> . "
            f"<> ore:proxyFor <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{ident_cely_old}> ; "
            f"dcterms:creator <info:fedora/{settings.FEDORA_SERVER_NAME}/record/{self.user}> ."
        )
        url = self._get_request_url(FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_4)
        self._send_request(
            url,
            FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_4,
            headers=headers,
            data=data,
        )

        if delete_container:
            url = self._get_request_url(
                FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_5,
                ident_cely=ident_cely_old,
            )
            self._send_request(url, FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_5)

            self._delete_link(ident_cely_old)
        else:
            url = self._get_request_url(
                FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_6,
                ident_cely=ident_cely_old,
            )
            headers = {
                "Content-Type": "application/sparql-update",
            }
            # Stejně jako ``record_deletion``: dřívější značka ``restored`` (kontejner byl už jednou obnoven)
            # se odstraní, aby kontejner nebyl současně ``deleted`` i ``restored``.
            data = (
                "DELETE WHERE {<> <http://purl.org/dc/terms/type> 'restored'};"
                "INSERT DATA {<> <http://purl.org/dc/terms/type> 'deleted'}"
            )
            self._send_request(
                url,
                FedoraRequestType.CHANGE_IDENT_CONNECT_RECORDS_6,
                headers=headers,
                data=data,
            )
        logger.debug(
            "core_repository_connector.record_ident_change.end",
            extra={
                "ident_cely": self.record.ident_cely,
                "ident_cely_old": ident_cely_old,
                "transaction": self.transaction_uid,
            },
        )
        from dokument.models import Dokument
        from pas.models import SamostatnyNalez
        from projekt.models import Projekt

        if (
            isinstance(self.record, Dokument)
            or isinstance(self.record, Projekt)
            or isinstance(self.record, SamostatnyNalez)
        ):
            for item in self.record.soubory.soubory.all():
                from core.models import Soubor

                item: Soubor
                item.nazev = item.nazev.replace(
                    ident_cely_old.replace("-", ""),
                    self.record.ident_cely.replace("-", ""),
                )
                item.save()
                self.migrate_binary_file(
                    item,
                    include_content=True,
                    check_if_exists=False,
                    ident_cely_old=ident_cely_old,
                )


class FedoraTransactionQueueClosedError(Exception):
    """Implementuje komponentu ``FedoraTransactionQueueClosedError`` v rámci aplikace."""

    pass


class FedoraTransactionNoIDError(Exception):
    """Implementuje komponentu ``FedoraTransactionNoIDError`` v rámci aplikace."""

    pass


class FedoraTransactionCommitFailedError(FedoraError):
    """
    Selhání commitu (nebo rollbacku) Fedora transakce – chybová odpověď, výpadek spojení nebo vypršení timeoutu.

    Dědí z ``FedoraError``, aby ji zachytily ``handle_fedora_error``, ``ErrorMiddleware`` i obsluhy v API
    a selhání prošlo společnou cestou s rollbackem transakce a uvolněním zámku záznamu (#4473).
    """

    def __init__(self, message, url=None, code=None, headers=None, fedora_transaction=None):
        """
        Inicializuje výjimku selhání commitu transakce.

        :param message: Chybová zpráva (text odpovědi Fedory nebo popis výjimky spojení).
        :param url: URL transakce ve Fedoře.
        :param code: HTTP kód odpovědi, pokud Fedora odpověděla.
        :param headers: HTTP hlavičky odpovědi.
        :param fedora_transaction: Transakce, jejíž commit selhal; používá se pro záložní rollback.
        """
        super().__init__(url, message, code, headers=headers, fedora_transaction=fedora_transaction)


class FedoraTransactionUnsupportedOperationError(Exception):
    """Implementuje komponentu ``FedoraTransactionUnsupportedOperationError`` v rámci aplikace."""

    pass


class FedoraTransactionOperation(Enum):
    """Implementuje komponentu ``FedoraTransactionOperation`` v rámci aplikace."""

    COMMIT = 1
    ROLLBACK = 2


class FedoraTransactionPostCommitTasks(Enum):
    """Implementuje komponentu ``FedoraTransactionPostCommitTasks`` v rámci aplikace."""

    CREATE_LINK = 1


class FedoraTransactionResult(Enum):
    """Implementuje komponentu ``FedoraTransactionResult`` v rámci aplikace."""

    COMMITED = 1
    ABORTED = 2


def rollback_fedora_transaction_safely(transaction, log=None) -> None:
    """
    Zruší aktivní Fedora transakci a případné selhání rollbacku jen zaloguje.

    Obslužné větve odmítnutí fotografie (HTTP 413/422, zastavení importu) nesmějí kvůli selhání rollbacku
    vrátit jinou odpověď ani přerušit zpracování dalších souborů.

    Je to jediné místo, které toto chování vlastní; volající na něj jen delegují (a mohou předat svůj ``logger``,
    aby se varování zapsalo pod jejich jménem).

    :param transaction: Transakce ke zrušení; ``None`` a neaktivní transakce se ignorují.
    :param log: Logger, kterému se selhání rollbacku zapíše (výchozí je logger tohoto modulu).
    """
    if transaction is None:
        return
    # Základní a dry-run transakce nemají ``status`` (a obálky či atrapy ho mívají jiného typu) a rollback je u nich
    # prázdná operace, proto za neaktivní platí jen výslovně uvedená hodnota ``FedoraTransactionStatus`` jiná než ACTIVE.
    status = getattr(transaction, "status", FedoraTransactionStatus.ACTIVE)
    if isinstance(status, FedoraTransactionStatus) and status != FedoraTransactionStatus.ACTIVE:
        return
    try:
        transaction.rollback_transaction()
    except Exception as err:  # noqa: BLE001
        (log or logger).warning("core_repository_connector.rollback_failed", extra={"error": str(err)})


class FedoraTransactionStatus(Enum):
    """Implementuje komponentu ``FedoraTransactionStatus`` v rámci aplikace."""

    ACTIVE = 1
    COMMITTED = 2
    ABORTED = 3


class BaseFedoraTransaction(ABC):
    """
    Abstraktní základní třída pro Fedora transakce.

    Definuje společné rozhraní pro všechny typy Fedora transakcí.
    Podtřídy implementují konkrétní chování pro skutečné, testovací (dry-run)
    a mazací transakce.
    """

    def __init__(self):
        """Inicializuje instanci třídy."""
        self.uid = None
        self.override_tombstone = False

    def mark_transaction_as_closed(self):
        """Označí transakci jako uzavřenou. Výchozí implementace neprovádí žádnou akci."""
        pass

    def rollback_transaction(self):
        """Provede rollback transakce. Výchozí implementace neprovádí žádnou akci."""
        pass


class DryRunFedoraTransaction(BaseFedoraTransaction):
    """
    Testovací (dry-run) Fedora transakce, která nevytváří skutečnou transakci v repozitáři.

    Používá se při importu dat, kdy se zápisy do Fedory provádí až samostatném kroku,
    aby nedocházelo k duplicitním úpravám jednotlivých kontejnerů.
    """

    def __init__(self):
        """Inicializuje instanci třídy."""
        super().__init__()
        self.updated_ident_cely: set[str] = set()

    def add_updated_ident_cely(self, ident_cely: str):
        """
        Přidá identifikátor záznamu do množiny dotčených záznamů.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``add()``.
        """
        self.updated_ident_cely.add(ident_cely)


class FedoraTransaction(BaseFedoraTransaction):
    """
    Třída pro správu transakcí ve Fedora repozitáři.

    Zapouzdřuje vytvoření, commit a rollback transakce v Fedora repozitáři.
    Při inicializaci vytváří novou transakci ve Fedoře (pokud není předáno
    existující uid). Výsledek transakce se ukládá do Redis pro zobrazení uživateli.
    """

    def __init__(
        self,
        main_record: ModelWithMetadata = None,
        transaction_user=None,
        success_message=None,
        error_message=None,
        *,
        uid=None,
        request=None,
        suppress_message=False,
        redirect_on_error=False,
        redirect_url=None,
    ):
        """
        Inicializuje instanci třídy.

        :param main_record: Parametr ``main_record`` slouží jako vstup pro logiku funkce ``__init__``. Hlavní záznam (ModelWithMetadata), ke kterému se transakce váže.
        :param transaction_user: Uživatel nebo osoba ``transaction_user``, v jejímž kontextu se operace provádí.
        :param success_message: Parametr ``success_message`` slouží jako vstup pro logiku funkce ``__init__``. Zpráva zobrazená při úspěšném dokončení.
        :param error_message: Parametr ``error_message`` slouží jako vstup pro logiku funkce ``__init__``. Zpráva zobrazená při chybě.
        :param uid: Identifikátor `uid` používaný pro dohledání cílového záznamu. Existující UID transakce; pokud není zadáno, vytvoří se nová transakce.
        :param request: Parametr ``request`` slouží jako vstup pro logiku funkce ``__init__``. HTTP request pro předání kontextu.
        :param suppress_message: Pokud ``True``, výsledek transakce se neukládá do Redis.
        :param redirect_on_error: Pokud ``True``, při chybě se použije přesměrování.
        :param redirect_url: URL pro přesměrování při chybě transakce.
                :raises FedoraTransactionNoIDError: Pokud se nepodaří vytvořit transakci nebo získat její UID.
        """
        super().__init__()
        from uzivatel.models import User

        self.main_record = main_record
        self.transaction_user = transaction_user
        self.success_message = success_message
        self.error_message = error_message
        transaction_user: User
        self.post_commit_tasks = {}
        if uid is None:
            self.__create_transaction()
        else:
            self.uid = uid
            logger.debug(
                "core_repository_connector.FedoraTransaction.__init__",
                extra={"transaction": self.uid},
            )
        self.request = request
        self.suppress_message = suppress_message
        self.__status = FedoraTransactionStatus.ACTIVE
        self.redirect_on_error = redirect_on_error
        self.redirect_url = redirect_url
        self.changes_count = 0

    def __str__(self):
        """
        Vrací textovou reprezentaci objektu.

        :return: Textová reprezentace UID transakce.
        """
        return self.uid

    @staticmethod
    def get_transaction_redis_key(ident_cely: str, transaction_user_id: int):
        """
        Vrací transaction redis key.

        :param ident_cely: Parametr ``ident_cely`` vstupuje do návratové hodnoty.
        :param transaction_user_id: Identifikátor objektu ``transaction_user``.

            :return: Vrací hodnotu podle větve zpracování.
        """
        return f"fedora-transaction-result-{ident_cely}-{transaction_user_id}"

    @property
    def _transaction_redis_key(self):
        """
        Vrací klíč transakce v Redis pro cachování stavu.

        :return: Klíč ve formátu 'fedora-transaction-result-{ident}-{user_id}'.
        """
        return self.get_transaction_redis_key(self.main_record.ident_cely, self.transaction_user.id)

    @property
    def status(self):
        """
        Vrací aktuální stav transakce.

        :return: Stav transakce (běžící, dokončená, chyba).
        """
        return self.__status

    def _save_transaction_result_to_redis(self, result: FedoraTransactionResult):
        """
        Uloží transaction result to redis.

        :param result: Výsledek transakce určený k uložení do Redis.
        :return: Textová reprezentace UID transakce.
        """
        if self.main_record and self.transaction_user and not self.suppress_message:
            r = RedisConnector()
            redis_connection = r.get_connection()
            redis_connection.hset(self._transaction_redis_key, "status", str(result.value))
            if self.success_message:
                redis_connection.hset(
                    self._transaction_redis_key,
                    "success_message",
                    str(self.success_message),
                )
            if self.error_message:
                redis_connection.hset(
                    self._transaction_redis_key,
                    "error_message",
                    str(self.error_message),
                )

    def _send_transaction_request(self, operation=FedoraTransactionOperation.COMMIT):
        """
        Odešle požadavek na commit nebo rollback transakce do Fedory.

        :param operation: Parametr ``operation`` se předává do volání ``FedoraTransactionUnsupportedOperationError()``, ovlivňuje větvení podmínek.
        :return: Textová reprezentace UID transakce.

            :raises FedoraTransactionUnsupportedOperationError: Vyvolá se při splnění podmínky ``operation == FedoraTransactionOperation.ROLLBACK``.
            :raises FedoraTransactionCommitFailedError: Vyvolá se při splnění podmínky ``not str(response.status_code).startswith('2')``;
                nebo pokud Fedora na požadavek neodpoví (výpadek spojení, vypršení timeoutu).
        """
        logger.debug(
            "core_repository_connector.FedoraTransaction.commit_transaction.start",
            extra={"transaction": self.uid},
        )
        url = (
            f"{settings.FEDORA_PROTOCOL}://{settings.FEDORA_SERVER_HOSTNAME}:{settings.FEDORA_PORT_NUMBER}"
            f"/rest/fcr:tx/{self.uid}"
        )
        auth = HTTPBasicAuth(settings.FEDORA_ADMIN_USER, settings.FEDORA_ADMIN_USER_PASSWORD)
        session = _get_fedora_session(admin=True)
        try:
            if operation == FedoraTransactionOperation.COMMIT:
                # Commit přesouvá obsah transakce do OCFL včetně nahraných souborů, proto timeout jako u obsahu.
                response = session.put(
                    url,
                    auth=auth,
                    verify=False,
                    timeout=_get_fedora_timeout(content=True),
                )
            elif operation == FedoraTransactionOperation.ROLLBACK:
                response = session.delete(url, auth=auth, verify=False, timeout=_get_fedora_timeout())
            else:
                raise FedoraTransactionUnsupportedOperationError(operation)
        except requests.exceptions.RequestException as exc:
            # Po vypršení timeoutu commitu není jisté, zda Fedora transakci zapsala; ``ident_cely``
            # slouží k ručnímu dorovnání stejně jako u chybové odpovědi níže.
            logger.error(
                "core_repository_connector.FedoraTransaction.commit_transaction.request_failed",
                extra={
                    "transaction": self.uid,
                    "operation": operation.name,
                    "error": exc,
                    "ident_cely": getattr(self.main_record, "ident_cely", None),
                },
            )
            raise FedoraTransactionCommitFailedError(
                f"{operation.name}: {exc}", url=url, fedora_transaction=self
            ) from exc
        succeeded = str(response.status_code).startswith("2")
        # COMMITED se zapíše jen po úspěšném commitu; odmítnutý commit se zapíše jako ABORTED,
        # jinak by middleware uživateli ohlásil uložení změn, které ve Fedoře nejsou (#4470).
        if operation == FedoraTransactionOperation.COMMIT and succeeded:
            try:
                self._save_transaction_result_to_redis(FedoraTransactionResult.COMMITED)
            except ResponseError as err:
                logger.error(
                    "core_repository_connector.FedoraTransaction._save_transaction_result_to_redis.commited.failed",
                    extra={"transaction": self.uid, "error": err},
                )
        else:
            try:
                self._save_transaction_result_to_redis(FedoraTransactionResult.ABORTED)
            except ResponseError as err:
                logger.error(
                    "core_repository_connector.FedoraTransaction._save_transaction_result_to_redis.rollback.failed",
                    extra={"transaction": self.uid, "error": err},
                )
        if not succeeded:
            logger.error(
                "core_repository_connector.FedoraTransaction.commit_transaction.failed",
                extra={
                    "transaction": self.uid,
                    "response": response.text,
                    "operation": operation.name,
                    # Při commitu z ``transaction.on_commit`` je DB už commitnutá a záznam je třeba
                    # ve Fedoře dorovnat ručně, ident_cely k tomu slouží jako vodítko (#4437).
                    "ident_cely": getattr(self.main_record, "ident_cely", None),
                },
            )
            raise FedoraTransactionCommitFailedError(
                response.text,
                url=url,
                code=response.status_code,
                headers=response.headers,
                fedora_transaction=self,
            )
        logger.debug(
            "core_repository_connector.FedoraTransaction.commit_transaction.end",
            extra={"transaction": self.uid},
        )

    def rollback_transaction(self):
        """Provede rollback transakce ve Fedora repozitáři, pokud transakce ještě nebyla zrušena."""
        logger.debug(
            "core_repository_connector.FedoraTransaction.rollback_transaction.start",
            extra={"transaction": self.uid},
        )
        # A committed transaction no longer exists in Fedora, so rolling it back would just
        # raise a fresh commit-failed error over an unrelated one already being handled.
        if self.__status not in (
            FedoraTransactionStatus.ABORTED,
            FedoraTransactionStatus.COMMITTED,
        ):
            self._send_transaction_request(FedoraTransactionOperation.ROLLBACK)
            self.__status = FedoraTransactionStatus.ABORTED
        logger.debug(
            "core_repository_connector.FedoraTransaction.rollback_transaction.end",
            extra={"transaction": self.uid},
        )

    def mark_transaction_as_closed(self):
        """
        Uzavře transakci: provede commit, spustí post-commit úlohy a případně aktualizaci digiarchívu.
        """
        logger.debug(
            "core_repository_connector.FedoraTransaction.mark_transaction_as_closed.start",
            extra={"transaction": self.uid, "value": self.post_commit_tasks.keys()},
        )
        self._send_transaction_request()
        self._perform_post_commit_tasks()
        if settings.DIGIARCHIV_UPDATE != "" and self.changes_count > 0:
            self.call_digiarchiv_update()
        self.__status = FedoraTransactionStatus.COMMITTED
        logger.debug(
            "core_repository_connector.FedoraTransaction.mark_transaction_as_closed.end",
            extra={"transaction": self.uid},
        )

    def _perform_post_commit_tasks(self):
        """Provede úlohy naplánované po commitu transakce (např. vytvoření linků) v nové transakci."""
        if len(self.post_commit_tasks) == 0:
            return
        new_transaction = FedoraTransaction()
        for key, value in self.post_commit_tasks.items():
            task, _ = key
            if task == FedoraTransactionPostCommitTasks.CREATE_LINK:
                if not isinstance(value, list) or len(value) != 3:
                    logger.error(
                        "core_repository_connector.FedoraTransaction._perform_post_commit_tasks." "parameter_error",
                        extra={"transaction": self.uid},
                    )
                record, ident_cely, old_ident_cely = value
                record.ident_cely = old_ident_cely
                connector = FedoraRepositoryConnector(record, new_transaction)
                if not connector.link_exists():
                    connector.create_link(ident_cely_proxy=ident_cely)
        new_transaction.mark_transaction_as_closed()

    def __create_transaction(self):
        """
        Vytvoří novou transakci ve Fedoře.

        :raises FedoraTransactionNoIDError: Vyvolá se při splnění podmínky ``not str(response.status_code).startswith('2')``; nebo při splnění podmínky ``match``.
        """
        logger.debug("core_repository_connector.FedoraTransaction.__create_transaction.start")
        url = (
            f"{settings.FEDORA_PROTOCOL}://{settings.FEDORA_SERVER_HOSTNAME}:{settings.FEDORA_PORT_NUMBER}/rest/fcr:tx"
        )
        auth = HTTPBasicAuth(settings.FEDORA_USER, settings.FEDORA_USER_PASSWORD)
        try:
            response = _get_fedora_session().post(url, auth=auth, verify=False, timeout=_get_fedora_timeout())
        except (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as exc:
            logger.error(
                "core_repository_connector.FedoraTransaction.__create_transaction.connection_error",
                extra={"request_url": url, "error": exc},
            )
            raise FedoraNoResponseError(url, str(exc), None, fedora_transaction=None)
        if not str(response.status_code).startswith("2"):
            logger.error(
                "core_repository_connector.FedoraTransaction.__create_transaction.failed",
                extra={"response": response.text},
            )
            raise FedoraTransactionNoIDError(response.text)
        uuid_pattern = r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"
        match = re.search(uuid_pattern, response.headers.get("Location"))
        if match:
            self.uid = match.group()
            logger.debug(
                "core_repository_connector.FedoraTransaction.__create_transaction",
                extra={"transaction": self.uid},
            )
        else:
            logger.error(
                "core_repository_connector.FedoraTransaction.__create_transaction.no_uid",
                extra={"response": response.text},
            )
            raise FedoraTransactionNoIDError(response.text)

    @staticmethod
    def call_digiarchiv_update():
        """
        Spustí asynchronní aktualizaci DigiArchivu přes Celery task.

        Kontroluje duplicitní úlohy (již naplánovaná nebo běžící) a spouští jen pokud není aktivní.
        """
        from cron.tasks import call_digiarchiv_update_task

        from webclient.celery import app as celery_app

        logger.debug("core_repository_connector.FedoraTransaction.call_digiarchiv_update.start")
        try:
            i = celery_app.control.inspect(["worker1@amcr"])
            queues = (
                i.scheduled(),
                i.active(),
            )
        except Exception as e:
            logger.warning(
                "core_repository_connector.FedoraTransaction.call_digiarchiv_update.Celery_warning",
                extra={"error": e, "app": celery_app},
            )
            call_digiarchiv_update_task.apply_async()
            return
        for queue in queues:
            if queue is None:
                logger.warning(
                    "core_repository_connector.FedoraTransaction.call_digiarchiv_update.warning",
                    extra={"key": i, "queue": queues},
                )
                break
            for queue_name, queue_tasks in queue.items():
                for task in queue_tasks:
                    if "request" in task and "call_digiarchiv_update_task" in task.get("request").get("name").lower():
                        logger.debug(
                            "core_repository_connector.FedoraTransaction.call_digiarchiv_update." "already_scheduled"
                        )
                        return
        call_digiarchiv_update_task.apply_async()
        logger.debug("core_repository_connector.FedoraTransaction.call_digiarchiv_update.end")


class FedoraDeletionOnlyTransaction(FedoraTransaction):
    """
    Fedora transakce určená pouze pro mazání záznamů při importu dat.

    Na rozdíl od běžné FedoraTransaction sbírá identifikátory dotčených záznamů, které jsou navázané
    na mazaný záznam a musejí být aktualizovány v následujícím kroku,
    podobně jako DryRunFedoraTransaction.
    """

    def __init__(self):
        """Inicializuje instanci třídy."""
        super().__init__()
        self.updated_ident_cely: set[str] = set()

    def add_updated_ident_cely(self, ident_cely: str):
        """
        Přidá identifikátor záznamu do množiny dotčených záznamů.

        :param ident_cely: Parametr ``ident_cely`` se předává do volání ``add()``.
        """
        self.updated_ident_cely.add(ident_cely)
