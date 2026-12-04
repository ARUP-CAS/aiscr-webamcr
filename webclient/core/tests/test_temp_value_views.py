"""Testy autorizace pohledů pro dočasné hodnoty exportu v Redis (issue #4557)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

from core import views
from core.tests.fake_redis import FakeRedis
from django.test import RequestFactory, SimpleTestCase

EMAIL = "uzivatel@example.cz"
VLASTNI = "export_uzivatel(at)example.cz_ABCDEF"
CIZI = "export_jiny(at)example.cz_ABCDEF"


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

    def test_email_s_plusem_a_zakodovany_klic(self):
        """E-mail s ``+`` funguje, pokud klient klíč zakóduje (``encodeURIComponent`` v export_modal.html)."""
        email = "jan+test@example.cz"
        klic = "export_jan+test(at)example.cz_ABCDEF"
        self.redis.set(klic, b'{"percent": 7, "text": "y"}')
        request = self.factory.get("/x", {"temp_name": klic})
        self.assertIn("%2B", request.META["QUERY_STRING"])
        request.user = SimpleNamespace(is_authenticated=True, email=email)
        response = views.ReadTempValueView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["percent"], 7)
