"""
Testy předvyplnění organizace uložení PAS nálezu organizací projektu typu muzeum (#4574).

Pokrývají mapování konstanty ``TYP_ORGANIZACE_MUZEUM_ID``, návrh hodnoty na modelu
(``SamostatnyNalez.navrh_predano_organizace``), volitelné předvyplnění formuláře ``PotvrditNalezForm``
včetně upozornění pod polem a pohledy modalů „Uložení“ a „Potvrdit“. Testy nepotřebují databázi: nálezy
jsou neuložené instance s připojeným projektem a organizací, pohledy dostávají nález přes nahrazené
``get_object_or_404`` a místo vykreslení šablony se zachytí jejich kontext. Kontrolu oprávnění
v ``PermissionMiddleware`` testy neověřují.
"""

from unittest.mock import MagicMock, patch

from core.constants import ROLE_ARCHEOLOG_ID, ROLE_ARCHIVAR_ID, SN_ODESLANY
from crispy_forms.layout import HTML
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.utils.html import escape
from django.utils.translation import gettext
from heslar.hesla_dynamicka import HESLAR_CONSTANTS, get_id_from_database
from pas import views
from pas.forms import PotvrditNalezForm
from pas.models import SamostatnyNalez
from projekt.models import Projekt
from uzivatel.models import Organizace

#: Klíč překladu upozornění na předvyplněnou organizaci uložení.
UPOZORNENI_KLIC = "pas.forms.potvrditNalezForm.predanoOrganizace.prefillNotice"
#: CSS třída, podle které se upozornění hledá v layoutu formuláře.
UPOZORNENI_CSS = "predano-organizace-prefill-notice"
#: Primární klíč typu organizace muzeum, na který testy nastaví konstantu.
MUZEUM_TYP_PK = 990127
#: Primární klíč jiného typu organizace.
JINY_TYP_PK = 990128
#: Primární klíč organizace projektu.
ORGANIZACE_PROJEKTU_PK = 2
#: Primární klíč uložené organizace uložení.
ULOZENA_ORGANIZACE_PK = 3


def _nalez(typ_organizace_id=MUZEUM_TYP_PK, s_organizaci=True, predano_organizace=None):
    """
    Sestaví neuložený odeslaný nález s projektem a případnou organizací projektu.

    :param typ_organizace_id: Primární klíč typu organizace projektu.
    :param s_organizaci: Pokud je ``False``, projekt nemá organizaci.
    :param predano_organizace: Uložená organizace uložení nálezu, nebo ``None``.
    :return: Neuložená instance ``SamostatnyNalez``.
    """
    organizace = Organizace(pk=ORGANIZACE_PROJEKTU_PK, typ_organizace_id=typ_organizace_id) if s_organizaci else None
    projekt = Projekt(pk=1, organizace=organizace)
    return SamostatnyNalez(
        ident_cely="M-209900093A-N00001",
        stav=SN_ODESLANY,
        projekt=projekt,
        predano_organizace=predano_organizace,
    )


def _ulozena_organizace():
    """
    Sestaví uloženou organizaci uložení typu muzeum, odlišnou od organizace projektu.

    :return: Neuložená instance ``Organizace``.
    """
    return Organizace(pk=ULOZENA_ORGANIZACE_PK, typ_organizace_id=MUZEUM_TYP_PK)


def _upozorneni(form):
    """
    Vrátí zdrojové texty prvků ``HTML`` s upozorněním na předvyplnění v layoutu formuláře.

    :param form: Formulář ``PotvrditNalezForm``.
    :return: Seznam textů prvků ``HTML``, které obsahují upozornění.
    """

    def _html_bloky(layout_object):
        bloky = []
        for prvek in getattr(layout_object, "fields", []):
            if isinstance(prvek, HTML):
                bloky.append(str(prvek.html))
            else:
                bloky.extend(_html_bloky(prvek))
        return bloky

    return [blok for blok in _html_bloky(form.helper.layout) if UPOZORNENI_CSS in blok]


def _uzivatel(organizace_id, role_id):
    """
    Sestaví přihlášeného uživatele s danou organizací a hlavní rolí.

    :param organizace_id: Primární klíč organizace uživatele.
    :param role_id: Primární klíč hlavní role uživatele.
    :return: ``MagicMock`` zastupující uživatele.
    """
    user = MagicMock()
    user.is_authenticated = True
    user.organizace_id = organizace_id
    user.hlavni_role.pk = role_id
    return user


@patch("pas.models.TYP_ORGANIZACE_MUZEUM_ID", MUZEUM_TYP_PK)
class NavrhPredanoOrganizaceTests(SimpleTestCase):
    """Testy konstanty muzea a návrhu organizace uložení metodou ``SamostatnyNalez.navrh_predano_organizace``."""

    def test_konstanta_muzea_mapuje_heslo(self):
        """Konstanta ``TYP_ORGANIZACE_MUZEUM_ID`` se dohledá podle ``HES-001127`` a převezme jeho primární klíč."""
        heslar = MagicMock()
        heslar.objects.filter.return_value.values_list.return_value.get.return_value = MUZEUM_TYP_PK

        pk = get_id_from_database(heslar, "TYP_ORGANIZACE_MUZEUM_ID", HESLAR_CONSTANTS["TYP_ORGANIZACE_MUZEUM_ID"], {})

        self.assertEqual(HESLAR_CONSTANTS["TYP_ORGANIZACE_MUZEUM_ID"], "HES-001127")
        heslar.objects.filter.assert_called_once_with(ident_cely="HES-001127")
        self.assertEqual(pk, MUZEUM_TYP_PK)

    def test_muzeum_vrati_organizaci_projektu(self):
        """Pro organizaci projektu typu muzeum vrátí metoda tuto organizaci."""
        nalez = _nalez()

        self.assertIs(nalez.navrh_predano_organizace(), nalez.projekt.organizace)

    def test_jiny_typ_bez_navrhu(self):
        """Pro organizaci projektu jiného typu než muzeum návrh nevznikne."""
        self.assertIsNone(_nalez(typ_organizace_id=JINY_TYP_PK).navrh_predano_organizace())

    def test_projekt_bez_organizace_bez_navrhu(self):
        """Pro projekt bez organizace návrh nevznikne."""
        self.assertIsNone(_nalez(s_organizaci=False).navrh_predano_organizace())

    def test_ulozena_organizace_bez_navrhu(self):
        """Pokud má nález uloženou organizaci uložení, návrh nevznikne ani pro muzeum."""
        self.assertIsNone(_nalez(predano_organizace=_ulozena_organizace()).navrh_predano_organizace())

    def test_nenactena_konstanta_bez_navrhu(self):
        """Pokud se heslo muzea v databázi nenašlo (konstanta je ``None``), návrh nevznikne."""
        with patch("pas.models.TYP_ORGANIZACE_MUZEUM_ID", None):
            self.assertIsNone(_nalez().navrh_predano_organizace())


@patch("pas.models.TYP_ORGANIZACE_MUZEUM_ID", MUZEUM_TYP_PK)
class PotvrditNalezFormPredvyplneniTests(SimpleTestCase):
    """Testy volitelného předvyplnění pole ``predano_organizace`` ve formuláři ``PotvrditNalezForm``."""

    def test_predvyplni_organizaci_muzea(self):
        """S ``predano_prefill`` a nálezem muzea má pole počáteční hodnotu organizace projektu."""
        form = PotvrditNalezForm(instance=_nalez(), predano_prefill=True)

        self.assertEqual(form["predano_organizace"].value(), ORGANIZACE_PROJEKTU_PK)
        self.assertTrue(form.predano_prefilled)

    def test_jiny_typ_nepredvyplni(self):
        """S ``predano_prefill`` a organizací projektu jiného typu zůstane pole prázdné."""
        form = PotvrditNalezForm(instance=_nalez(typ_organizace_id=JINY_TYP_PK), predano_prefill=True)

        self.assertIsNone(form["predano_organizace"].value())
        self.assertFalse(form.predano_prefilled)

    def test_odeslany_formular_nepredvyplni(self):
        """Formulář s odeslanými daty se nepředvyplní a ukáže hodnotu zvolenou uživatelem."""
        form = PotvrditNalezForm(
            data={"predano_organizace": "", "evidencni_cislo": "EV-1", "old_stav": str(SN_ODESLANY)},
            instance=_nalez(),
            predano_prefill=True,
        )

        self.assertFalse(form["predano_organizace"].value())
        self.assertFalse(form.predano_prefilled)
        self.assertEqual(_upozorneni(form), [])

    def test_bez_volby_nepredvyplni(self):
        """Bez ``predano_prefill`` se pole nepředvyplní ani pro nález muzea."""
        form = PotvrditNalezForm(instance=_nalez())

        self.assertIsNone(form["predano_organizace"].value())
        self.assertFalse(form.predano_prefilled)

    def test_karta_detailu_nepredvyplni(self):
        """Formulář jen pro čtení na kartě detailu (bez ``predano_prefill``) ukazuje jen uloženou hodnotu."""
        form = PotvrditNalezForm(instance=_nalez(), readonly=True)

        self.assertIsNone(form["predano_organizace"].value())
        self.assertFalse(form.predano_prefilled)
        self.assertEqual(_upozorneni(form), [])

    def test_upozorneni_hned_za_polem(self):
        """Předvyplněný formulář má upozornění jako samostatný prvek hned za polem ve stejném sloupci."""
        form = PotvrditNalezForm(instance=_nalez(), predano_prefill=True)
        sloupec = form.helper.layout.fields[0].fields[0]

        self.assertEqual(sloupec.fields[0], "predano_organizace")
        self.assertIsInstance(sloupec.fields[1], HTML)
        self.assertIn(UPOZORNENI_CSS, str(sloupec.fields[1].html))
        self.assertIn(escape(gettext(UPOZORNENI_KLIC)), str(sloupec.fields[1].html))
        self.assertEqual(len(_upozorneni(form)), 1)

    def test_bez_predvyplneni_bez_upozorneni(self):
        """Formulář bez předvyplnění upozornění nemá."""
        for pripad, nalez in (
            ("jiny typ", _nalez(typ_organizace_id=JINY_TYP_PK)),
            ("bez organizace", _nalez(s_organizaci=False)),
            ("ulozena organizace", _nalez(predano_organizace=_ulozena_organizace())),
        ):
            with self.subTest(pripad=pripad):
                self.assertEqual(_upozorneni(PotvrditNalezForm(instance=nalez, predano_prefill=True)), [])

    def test_napoveda_pole_se_nemeni(self):
        """Předvyplnění nemění nápovědu pole; upozornění je samostatný prvek layoutu."""
        form = PotvrditNalezForm(instance=_nalez(), predano_prefill=True)

        self.assertEqual(
            str(form.fields["predano_organizace"].help_text),
            str(PotvrditNalezForm._meta.help_texts["predano_organizace"]),
        )


@patch("pas.models.TYP_ORGANIZACE_MUZEUM_ID", MUZEUM_TYP_PK)
class ModalyPredvyplneniTests(SimpleTestCase):
    """Testy pohledů modalů „Uložení“ a „Potvrdit“ s nálezem dodaným bez databáze."""

    def _otevri(self, view, nalez, user=None):
        """
        Otevře modal nálezu požadavkem GET a vrátí formulář z kontextu pohledu.

        :param view: Pohled modalu (``views.edit_ulozeni`` nebo ``views.potvrdit``).
        :param nalez: Nález, který pohled dostane místo načtení z databáze.
        :param user: Uživatel otevírající modal; bez zadání archeolog muzea.
        :return: Formulář ``PotvrditNalezForm`` předaný šabloně.
        """
        request = RequestFactory().get("/")
        request.user = user or _uzivatel(ORGANIZACE_PROJEKTU_PK, ROLE_ARCHEOLOG_ID)
        with (
            patch("pas.views.get_object_or_404", return_value=nalez),
            patch("pas.views.render", return_value=HttpResponse()) as render,
            patch.object(SamostatnyNalez, "check_pred_odeslanim", return_value=[]),
            patch.object(SamostatnyNalez, "save") as save,
        ):
            response = view(request, ident_cely=nalez.ident_cely)

        self.assertEqual(response.status_code, 200)
        save.assert_not_called()
        return render.call_args.args[2]["form"]

    def test_modaly_predvyplni_muzeum(self):
        """Modaly nálezu muzea ukážou organizaci projektu s upozorněním."""
        for view in (views.edit_ulozeni, views.potvrdit):
            with self.subTest(view=view.__name__):
                form = self._otevri(view, _nalez())

                self.assertEqual(form["predano_organizace"].value(), ORGANIZACE_PROJEKTU_PK)
                self.assertTrue(form.predano_prefilled)
                self.assertEqual(len(_upozorneni(form)), 1)

    def test_modaly_bez_predvyplneni(self):
        """Pro organizaci projektu jiného typu nebo projekt bez organizace zůstane pole prázdné bez upozornění."""
        for view in (views.edit_ulozeni, views.potvrdit):
            for pripad, nalez in (
                ("jiny typ", _nalez(typ_organizace_id=JINY_TYP_PK)),
                ("bez organizace", _nalez(s_organizaci=False)),
            ):
                with self.subTest(view=view.__name__, pripad=pripad):
                    form = self._otevri(view, nalez)

                    self.assertIsNone(form["predano_organizace"].value())
                    self.assertEqual(_upozorneni(form), [])

    def test_modaly_ulozena_organizace(self):
        """Uloženou organizaci uložení modaly ukážou beze změny a bez upozornění."""
        for view in (views.edit_ulozeni, views.potvrdit):
            with self.subTest(view=view.__name__):
                form = self._otevri(view, _nalez(predano_organizace=_ulozena_organizace()))

                self.assertEqual(form["predano_organizace"].value(), ULOZENA_ORGANIZACE_PK)
                self.assertEqual(_upozorneni(form), [])

    def test_otevreni_modalu_nic_neulozi(self):
        """Otevření modalů nález neuloží ani nezmění a karta detailu organizaci uložení neukáže."""
        nalez = _nalez()
        for view in (views.edit_ulozeni, views.potvrdit):
            self._otevri(view, nalez)

        self.assertIsNone(nalez.predano_organizace_id)

        request = RequestFactory().get("/")
        request.user = _uzivatel(ORGANIZACE_PROJEKTU_PK, ROLE_ARCHEOLOG_ID)
        with (
            patch("pas.views.CreateSamostatnyNalezForm"),
            patch("pas.views.get_history_dates"),
            patch("pas.views.get_detail_template_shows"),
        ):
            ulozeni_form = views.get_detail_context(nalez, request)["ulozeni_form"]

        self.assertIsNone(ulozeni_form["predano_organizace"].value())
        self.assertFalse(ulozeni_form.predano_prefilled)
        self.assertEqual(_upozorneni(ulozeni_form), [])

    def test_odeslani_nepouzije_predvyplneni(self):
        """Odeslaný modal „Uložení“ sestaví formulář z odeslaných dat bez předvyplnění."""
        request = RequestFactory().post("/", {"edit-ulozeni-old_stav": str(SN_ODESLANY)})
        request.user = _uzivatel(ORGANIZACE_PROJEKTU_PK, ROLE_ARCHEOLOG_ID)
        with (
            patch("pas.views.get_object_or_404", return_value=_nalez()),
            patch("pas.views.render", return_value=HttpResponse()),
            patch("pas.views.PotvrditNalezForm") as form_cls,
        ):
            form_cls.return_value.is_valid.return_value = False
            form_cls.return_value.errors = {}
            views.edit_ulozeni(request, ident_cely="M-209900093A-N00001")

        self.assertIs(form_cls.call_args.args[0], request.POST)
        self.assertFalse(form_cls.call_args.kwargs.get("predano_prefill", False))

    def test_predvyplneni_nezavisi_na_uzivateli(self):
        """Archeolog muzea i archivář jiné organizace dostanou v modalu „Uložení“ stejné předvyplnění."""
        for user in (
            _uzivatel(ORGANIZACE_PROJEKTU_PK, ROLE_ARCHEOLOG_ID),
            _uzivatel(ULOZENA_ORGANIZACE_PK + 1, ROLE_ARCHIVAR_ID),
        ):
            with self.subTest(role=user.hlavni_role.pk):
                form = self._otevri(views.edit_ulozeni, _nalez(), user=user)

                self.assertEqual(form["predano_organizace"].value(), ORGANIZACE_PROJEKTU_PK)
                self.assertTrue(form.predano_prefilled)
