"""Testy autorizace pohledů pro dočasné hodnoty exportu v Redis (issue #4557)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import views
from core.tests.fake_redis import FakeRedis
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
        """Zavolá pohled s požadovaným uživatelem a vrátí odpověď."""
        request = self.factory.get("/x", {"temp_name": temp_name})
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


class ExportTemplatesTest(SimpleTestCase):
    """Šablony musí klíč exportu sestavit tak, aby odpovídal serverové kontrole (zdrojová kontrola šablon)."""

    WEBCLIENT = Path(__file__).resolve().parents[2]

    def _zdroj(self, *cesta):
        """Načte zdroj šablony relativně ke kořenu ``webclient``."""
        return self.WEBCLIENT.joinpath(*cesta).read_text(encoding="utf-8")

    def test_export_modal_kodovani_temp_name(self):
        """Všechna tři volání ``fetch`` kódují ``temp_name`` přes ``encodeURIComponent``."""
        zdroj = self._zdroj("core", "templates", "core", "export_modal.html")
        self.assertEqual(zdroj.count("temp_name=${encodeURIComponent(redis_variable_name)}"), 3)
        self.assertNotIn("temp_name=${redis_variable_name}", zdroj)

    def test_search_list_klic_odpovida_serveru(self):
        """Klient escapuje e-mail pro JavaScript a nahrazuje všechny ``@``, stejně jako server."""
        zdroj = self._zdroj("templates", "search_list.html")
        self.assertIn('"{{ request.user.email|escapejs }}"', zdroj)
        self.assertIn('rawEmail.replaceAll("@", "(at)")', zdroj)
