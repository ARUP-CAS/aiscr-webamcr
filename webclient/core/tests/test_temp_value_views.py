"""Testy autorizace a ochrany proti CSRF pohledů pro dočasné hodnoty exportu v Redis (issue #4557, #4608)."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import views
from core.tests.fake_redis import FakeRedis
from django.conf import settings
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.test import RequestFactory, SimpleTestCase

EMAIL = "uzivatel@example.cz"
VLASTNI = "export_uzivatel(at)example.cz_ABCDEFGHIJ0123456789"
CIZI = "export_jiny(at)example.cz_ABCDEFGHIJ0123456789"


class TempValueViewsAuthTest(SimpleTestCase):
    """Anonym a cizí uživatel nesmí číst, mazat ani zapisovat dočasné hodnoty exportu."""

    VIEWS = (
        views.ReadTempValueView,
        views.DeleteTempValueView,
        views.AbortDownloadUpdateTempValueView,
    )

    def setUp(self):
        """Připraví falešný Redis a továrnu požadavků."""
        self.redis = FakeRedis(initial={VLASTNI: b'{"percent": 5, "text": "x"}', CIZI: b"cizi"}, decode_responses=True)
        for name in ("get_connection", "get_connection_decode"):
            patcher = patch.object(views.RedisConnector, name, return_value=self.redis)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.factory = RequestFactory()

    def _call(self, view_cls, temp_name, authenticated=True):
        """Zavolá pohled jeho povolenou metodou (čtení GET, změny POST) s požadovaným uživatelem a vrátí odpověď."""
        method = self.factory.get if view_cls is views.ReadTempValueView else self.factory.post
        request = method("/x", {"temp_name": temp_name})
        request.user = SimpleNamespace(is_authenticated=authenticated, email=EMAIL)
        return view_cls.as_view()(request)

    def test_anonym_je_presmerovan_a_redis_se_nezmeni(self):
        """Anonymní požadavek skončí přesměrováním na přihlášení a Redis zůstane beze změny."""
        for view_cls in self.VIEWS:
            with self.subTest(view=view_cls.__name__):
                response = self._call(view_cls, "export_test", authenticated=False)
                self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.redis.get("export_test_stat"))
        self.assertIsNotNone(self.redis.get(VLASTNI))
        self.assertIsNotNone(self.redis.get(CIZI))

    def test_cizi_export_vraci_403(self):
        """Přihlášený uživatel nesmí pracovat s klíčem patřícím jinému uživateli."""
        for view_cls in self.VIEWS:
            with self.subTest(view=view_cls.__name__):
                response = self._call(view_cls, CIZI)
                self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.redis.get(CIZI + "_stat"))
        self.assertIsNotNone(self.redis.get(CIZI))

    def test_klic_bez_prefixu_export_vraci_403(self):
        """Klíč mimo jmenný prostor exportů je odmítnut i pro přihlášeného."""
        response = self._call(views.DeleteTempValueView, "session_abc")
        self.assertEqual(response.status_code, 403)

    def test_vlastni_export_funguje(self):
        """Čtení, zrušení i smazání vlastní dočasné hodnoty funguje."""
        response = self._call(views.ReadTempValueView, VLASTNI)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["percent"], 5)

        response = self._call(views.AbortDownloadUpdateTempValueView, VLASTNI)
        self.assertEqual(response.status_code, 200)
        # ``create_export`` bere export za zrušený jen při přesné hodnotě ``-1``; TTL musí zůstat zachován.
        self.assertEqual(self.redis.get(VLASTNI + "_stat"), "-1")
        self.assertEqual(self.redis.ttl(VLASTNI + "_stat"), 3500)

        response = self._call(views.DeleteTempValueView, VLASTNI)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.redis.get(VLASTNI))

    def _read_s_emailem(self, email, klic):
        """Zavolá ``ReadTempValueView`` pro daný e-mail a klíč a vrátí odpověď."""
        self.redis.set(klic, b'{"percent": 7, "text": "y"}')
        request = self.factory.get("/x", {"temp_name": klic})
        request.user = SimpleNamespace(is_authenticated=True, email=email)
        return views.ReadTempValueView.as_view()(request)

    def test_email_se_specialnimi_znaky_funguje(self):
        """Server přijme vlastní klíč i pro e-mail s ``+``, ``'`` a ``&`` (klient jej posílá zakódovaný)."""
        for email in ("jan+test@example.cz", "o'brien@example.cz", "a&b@example.cz"):
            with self.subTest(email=email):
                klic = f"export_{email.replace('@', '(at)')}_ABCDEFGHIJ0123456789"
                self.assertEqual(self._read_s_emailem(email, klic).status_code, 200)

    def test_prefix_cizi_emailu_nedava_pristup(self):
        """E-mail, který je prefixem cizího e-mailu, nezíská cizí klíče (přesná shoda suffixu)."""
        # Oběť má e-mail ``a@example.cz_xyz``; její klíč začíná prefixem uživatele ``a@example.cz``.
        klic_obeti = "export_a(at)example.cz_xyz_ABCDEFGHIJ0123456789"
        self.redis.set(klic_obeti, b"cizi")
        for temp_name in (
            klic_obeti,
            "export_a(at)example.cz_ABCDEFGHIJ0123456789_dalsi",
            "export_a(at)example.cz_kratky",
        ):
            with self.subTest(temp_name=temp_name):
                request = self.factory.get("/x", {"temp_name": temp_name})
                request.user = SimpleNamespace(is_authenticated=True, email="a@example.cz")
                self.assertEqual(views.ReadTempValueView.as_view()(request).status_code, 403)


class TempValueViewsCsrfTest(SimpleTestCase):
    """Pohledy měnící dočasné hodnoty exportu přijímají jen POST s platným CSRF tokenem (issue #4608)."""

    VIEWS = (views.DeleteTempValueView, views.AbortDownloadUpdateTempValueView)

    def setUp(self):
        """Připraví falešný Redis s vlastní dočasnou hodnotou a továrnu požadavků."""
        self.redis = FakeRedis(initial={VLASTNI: b"data"}, decode_responses=True)
        patcher = patch.object(views.RedisConnector, "get_connection", return_value=self.redis)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.factory = RequestFactory()

    def _prihlas(self, request):
        """Doplní do požadavku přihlášeného uživatele a vrátí ho."""
        request.user = SimpleNamespace(is_authenticated=True, email=EMAIL)
        return request

    def _projdi_csrf(self, view_cls, request):
        """
        Pošle požadavek přes kontrolu ``CsrfViewMiddleware`` stejně jako handler Djanga a vrátí odpověď.

        Kontrola tokenu probíhá v ``process_view``, které volá handler, ne ``__call__`` middlewaru.
        """
        view = view_cls.as_view()
        middleware = CsrfViewMiddleware(view)
        middleware.process_request(request)
        return middleware.process_view(request, view, (), {}) or view(request)

    def _redis_beze_zmeny(self):
        """Ověří, že dočasná hodnota zůstala a sentinel zrušení nevznikl."""
        self.assertEqual(self.redis.get(VLASTNI), "data")
        self.assertIsNone(self.redis.get(VLASTNI + "_stat"))

    def test_get_vraci_405_a_redis_se_nezmeni(self):
        """GET s platným jménem vlastní hodnoty je odmítnut stavem 405 a stav exportu se nezmění."""
        for view_cls in self.VIEWS:
            with self.subTest(view=view_cls.__name__):
                request = self._prihlas(self.factory.get("/x", {"temp_name": VLASTNI}))
                response = self._projdi_csrf(view_cls, request)
                self.assertEqual(response.status_code, 405)
                self.assertEqual(response["Allow"], "POST, OPTIONS")
        self._redis_beze_zmeny()

    def test_post_bez_csrf_tokenu_vraci_403(self):
        """POST bez CSRF tokenu zastaví middleware a Redis zůstane beze změny."""
        for view_cls in self.VIEWS:
            with self.subTest(view=view_cls.__name__):
                request = self._prihlas(self.factory.post("/x", {"temp_name": VLASTNI}))
                response = self._projdi_csrf(view_cls, request)
                self.assertEqual(response.status_code, 403)
        self._redis_beze_zmeny()

    def _post_s_tokenem(self, view_cls):
        """Pošle POST s CSRF cookie a odpovídající hlavičkou ``X-CSRFToken`` jako export modal."""
        token = get_token(self.factory.get("/x"))
        request = self.factory.post("/x", {"temp_name": VLASTNI}, HTTP_X_CSRFTOKEN=token)
        request.COOKIES[settings.CSRF_COOKIE_NAME] = token
        return self._projdi_csrf(view_cls, self._prihlas(request))

    def test_post_s_csrf_tokenem_zrusi_export(self):
        """POST s platným tokenem zapíše sentinel zrušení ``-1``."""
        response = self._post_s_tokenem(views.AbortDownloadUpdateTempValueView)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.redis.get(VLASTNI + "_stat"), "-1")

    def test_post_s_csrf_tokenem_smaze_hodnotu(self):
        """POST s platným tokenem smaže dočasnou hodnotu."""
        response = self._post_s_tokenem(views.DeleteTempValueView)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.redis.get(VLASTNI))


class ExportTemplatesTest(SimpleTestCase):
    """Šablony musí klíč exportu sestavit tak, aby odpovídal serverové kontrole (zdrojová kontrola šablon)."""

    WEBCLIENT = Path(__file__).resolve().parents[2]

    def _zdroj(self, *cesta):
        """Načte zdroj šablony relativně ke kořenu ``webclient``."""
        return self.WEBCLIENT.joinpath(*cesta).read_text(encoding="utf-8")

    def test_export_modal_kodovani_temp_name(self):
        """Čtení posílá ``temp_name`` v URL přes ``encodeURIComponent``, změny v těle POST (kóduje ``URLSearchParams``)."""
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self.assertEqual(zdroj.count("temp_name=${encodeURIComponent(redis_variable_name)}"), 1)
        self.assertIn("body: new URLSearchParams({temp_name: redis_variable_name})", zdroj)
        self.assertNotIn("temp_name=${redis_variable_name}", zdroj)

    def test_export_modal_meni_hodnoty_pres_post_s_csrf(self):
        """Smazání i zrušení exportu volá modal přes POST s hlavičkou ``X-CSRFToken`` a ``keepalive``."""
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self.assertIn('method: "POST"', zdroj)
        self.assertIn('"X-CSRFToken": "{{ csrf_token }}"', zdroj)
        self.assertIn("keepalive: true", zdroj)
        for url_name in ("delete_temp_value", "abort_download_update_temp_value"):
            with self.subTest(url_name=url_name):
                self.assertIn(f"postTempValue(\"{{% url 'core:{url_name}' %}}\", redis_variable_name)", zdroj)

    def _assert_vzor(self, zdroj, vzor):
        """
        Ověří, že zdroj obsahuje vzor bez ohledu na odsazení a zalomení řádků.

        Mezera ve vzoru znamená libovolné (i žádné) bílé znaky, `` ... `` libovolný úsek kódu mezi částmi vzoru.

        :param zdroj: Zdrojový text šablony.
        :param vzor: Hledaný úsek kódu.
        """
        casti = [r"\s*".join(re.escape(token) for token in cast.split()) for cast in vzor.split(" ... ")]
        self.assertRegex(zdroj, re.compile(".*?".join(casti), re.S))

    def test_export_modal_hlasi_neuspesnou_odpoved(self):
        """``postTempValue`` vyhodí chybu u odpovědi mimo 2xx (např. CSRF 403), aby ji zalogoval ``.catch``."""
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self._assert_vzor(zdroj, "const postTempValue = ... .then(response => { if (!response.ok) { throw new Error(")

    def test_export_modal_dokonceni_patri_jen_svemu_exportu(self):
        """
        Dokončení exportu uklidí jen jeho klíč a dotazování; lištu a modal mění jen aktuální export.

        Modal lze během exportu zavřít a spustit další export, proto se nepoužívají globální události
        a novější export zruší dotazování i obsluhu tlačítka Zrušit předchozího.
        """
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self.assertNotIn("dispatchEvent", zdroj)
        self.assertNotRegex(zdroj, r"document\s*\.\s*addEventListener")
        self._assert_vzor(zdroj, "if (currentExport) { currentExport.abort(); }")
        self._assert_vzor(zdroj, "exportSignal.addEventListener('abort', () => clearInterval(intervalId));")
        self._assert_vzor(
            zdroj,
            "const finishExport = () => { clearInterval(intervalId); "
            "postTempValue(\"{% url 'core:delete_temp_value' %}\", redis_variable_name) ... "
            "if (!exportSignal.aborted) { updateProgressBar(100, ... .modal('hide')",
        )
        self._assert_vzor(zdroj, ".then(finishExport)")
        self._assert_vzor(
            zdroj,
            "getElementById('export-progress-modal-button-cancel').addEventListener('click', ... "
            "}, {signal: exportSignal})",
        )

    def test_export_modal_neuspesne_stahovani_zastavi_dotazovani(self):
        """Při chybě stahování (mimo zrušení uživatelem) se zastaví dotazování na průběh exportu."""
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self._assert_vzor(
            zdroj,
            ".catch(error => { if (error === 'AbortedByUser') { ... } else { ... clearInterval(intervalId); ... "
            "console.error('Fetch error:', error);",
        )

    def test_search_list_klic_odpovida_serveru(self):
        """Klient escapuje e-mail pro JavaScript a nahrazuje všechny ``@``, stejně jako server."""
        zdroj = self._zdroj("templates", "search_list.html")
        self.assertIn('"{{ request.user.email|escapejs }}"', zdroj)
        self.assertIn('rawEmail.replaceAll("@", "(at)")', zdroj)
