import logging
from contextvars import ContextVar
from functools import cached_property

from core.connectors import RedisConnector
from core.constants import (
    ARCHIVACE_SN,
    ODESLANI_SN,
    POTVRZENI_SN,
    ROLE_ADMIN_ID,
    ROLE_ARCHIVAR_ID,
    SN_ARCHIVOVANY,
    SN_ODESLANY,
    SN_POTVRZENY,
    SN_ZAPSANY,
    SPOLUPRACE_AKTIVACE,
    SPOLUPRACE_AKTIVNI,
    SPOLUPRACE_DEAKTIVACE,
    SPOLUPRACE_NEAKTIVNI,
    VRACENI_SN,
    ZAPSANI_SN,
)
from core.models import ModelWithMetadata, Permissions, SouborVazby, check_permissions, prvni_soubor_dle_nazvu
from django.conf import settings
from django.contrib.gis.db import models as pgmodels
from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.db.models import CheckConstraint, Prefetch, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy as _
from django_prometheus.models import ExportModelOperationsMixin
from heslar.hesla import (
    HESLAR_NALEZOVE_OKOLNOSTI,
    HESLAR_OBDOBI,
    HESLAR_PREDMET_DRUH,
    HESLAR_PREDMET_SPECIFIKACE,
    HESLAR_PRISTUPNOST,
)
from heslar.hesla_dynamicka import TYP_ORGANIZACE_MUZEUM_ID, TYP_PROJEKTU_PRUZKUM_ID
from heslar.models import Heslar, RuianKatastr
from historie.models import Historie, HistorieVazby
from projekt.models import Projekt
from uzivatel.models import Organizace, Osoba, User

logger = logging.getLogger(__name__)

# Při kontrole oprávnění k přesunu nálezu do jiného projektu se nesmí přihlížet k organizaci ``predano_organizace``,
# jinak by si cílové muzeum mohlo nálezy "krást" do svých projektů.
_ignore_predano_organizace = ContextVar("pas_ignore_predano_organizace", default=False)


class PresunNalezuNeniMozny(Exception):
    """Nález už není ve výchozím projektu (souběžný nebo opakovaný přesun), proto se nepřesouvá znovu."""


def _zaradit_skryti_igsn(pk, puvodni_ident, puvodni_igsn):
    """
    Zařadí po commitu přesunu úlohu, která skryje původní IGSN v DataCite (s opakováním při chybě).

    Selhání zařazení (např. nedostupný broker) se zaloguje jako chyba s původním identem a IGSN; přesun je už hotový.

    :param pk: Primární klíč přesunutého nálezu (stabilní i při dalším přesunu).
    :param puvodni_ident: Ident nálezu před přesunem.
    :param puvodni_igsn: IGSN nálezu před přesunem.
    """
    from pas.tasks import skryt_igsn_po_presunu

    try:
        skryt_igsn_po_presunu.delay(pk, puvodni_ident, puvodni_igsn)
    except Exception:
        logger.exception(
            "pas.models.presun.igsn_task_enqueue_failed",
            extra={"pk": pk, "puvodni_ident": puvodni_ident, "igsn": puvodni_igsn},
        )


def check_presun_permission(user, sn):
    """
    Ověří, zda může uživatel přesunout samostatný nález do jiného projektu.

    Platí samostatné oprávnění ``pas_presunout`` (pravidla v ``uzivatelska_prava.csv``, ve výchozím stavu shodná s
    ``pas_edit``), ale vlastnictví odvozené z pole ``predano_organizace`` se při kontrole ignoruje.

    :param user: Uživatel, jehož oprávnění se ověřuje.
    :param sn: Samostatný nález, který se má přesunout.
    :return: ``True``, pokud uživatel nález smí přesunout, jinak ``False``.
    """
    token = _ignore_predano_organizace.set(True)
    try:
        return check_permissions(Permissions.actionChoices.pas_presunout, user, sn.ident_cely)
    finally:
        _ignore_predano_organizace.reset(token)


class SamostatnyNalez(ExportModelOperationsMixin("samostatny_nalez"), ModelWithMetadata):
    """Databázový model samostatného nálezu."""

    PAS_STATES = [
        (SN_ZAPSANY, _("pas.models.samostatnyNalez.states.zapsany.label")),
        (SN_ODESLANY, _("pas.models.samostatnyNalez.states.odeslany.label")),  # Odeslaný
        (SN_POTVRZENY, _("pas.models.samostatnyNalez.states.potvrzeny.label")),  # Potvrzeny
        (SN_ARCHIVOVANY, _("pas.models.samostatnyNalez.states.archivovany.label")),
    ]

    PREDANO_BOOLEAN = (
        (True, _("pas.models.samostatnyNalez.predano.ano")),
        (False, _("pas.models.samostatnyNalez.predano.ne")),
    )

    evidencni_cislo = models.TextField(blank=True, null=True)
    projekt = models.ForeignKey(
        Projekt,
        models.RESTRICT,
        db_column="projekt",
        related_name="samostatne_nalezy",
        limit_choices_to={"typ_projektu": TYP_PROJEKTU_PRUZKUM_ID},
    )
    katastr = models.ForeignKey(
        RuianKatastr,
        models.RESTRICT,
        db_column="katastr",
        blank=True,
        null=True,
        related_name="samostatne_nalezy",
    )
    lokalizace = models.TextField(blank=True, null=True)
    hloubka = models.PositiveIntegerField(blank=True, null=True)
    okolnosti = models.ForeignKey(
        Heslar,
        models.RESTRICT,
        db_column="okolnosti",
        blank=True,
        null=True,
        related_name="samostatne_nalezy_okolnosti",
        limit_choices_to={"nazev_heslare": HESLAR_NALEZOVE_OKOLNOSTI},
    )
    geom = pgmodels.PointField(blank=True, null=True, srid=4326)
    geom_sjtsk = pgmodels.PointField(blank=True, null=True, srid=5514)
    geom_system = models.TextField(default="5514")
    pristupnost = models.ForeignKey(
        Heslar,
        models.RESTRICT,
        db_column="pristupnost",
        limit_choices_to={"nazev_heslare": HESLAR_PRISTUPNOST},
    )
    obdobi = models.ForeignKey(
        Heslar,
        models.RESTRICT,
        db_column="obdobi",
        blank=True,
        null=True,
        related_name="samostatne_nalezy_obdobi",
        limit_choices_to={"nazev_heslare": HESLAR_OBDOBI},
    )
    presna_datace = models.TextField(blank=True, null=True)
    druh_nalezu = models.ForeignKey(
        Heslar,
        models.RESTRICT,
        db_column="druh_nalezu",
        blank=True,
        null=True,
        related_name="samostatne_nalezy_druhu_predmetu",
        limit_choices_to={"nazev_heslare": HESLAR_PREDMET_DRUH},
    )
    specifikace = models.ForeignKey(
        Heslar,
        models.RESTRICT,
        db_column="specifikace",
        blank=True,
        null=True,
        related_name="samostatne_nalezy_specifikace",
        limit_choices_to={"nazev_heslare": HESLAR_PREDMET_SPECIFIKACE},
    )
    poznamka = models.TextField(blank=True, null=True)
    nalezce = models.ForeignKey(Osoba, models.RESTRICT, db_column="nalezce", blank=True, null=True)
    datum_nalezu = models.DateField(blank=True, null=True)
    stav = models.SmallIntegerField(choices=PAS_STATES)
    predano = models.BooleanField(blank=True, null=True, default=False, choices=PREDANO_BOOLEAN)
    predano_organizace = models.ForeignKey(
        Organizace,
        models.RESTRICT,
        db_column="predano_organizace",
        blank=True,
        null=True,
    )
    ident_cely = models.TextField(unique=True)
    pocet = models.TextField(blank=True, null=True)
    soubory = models.OneToOneField(
        SouborVazby,
        models.SET_NULL,
        db_column="soubory",
        blank=True,
        null=True,
        related_name="samostatny_nalez_souboru",
    )
    historie = models.OneToOneField(
        HistorieVazby,
        models.SET_NULL,
        db_column="historie",
        blank=True,
        null=True,
        related_name="sn_historie",
    )
    igsn = models.CharField(max_length=255, blank=True, null=True, db_index=True)

    @property
    def initial_pristupnost(self):
        """
        Vrací výchozí hodnotu dostupnosti.

        :return: Vrací atribut objektu.
        """
        if hasattr(self, "_initial_pristupnost"):
            return self._initial_pristupnost
        if hasattr(self, "pristupnost"):
            self._initial_pristupnost = self.pristupnost
        else:
            self._initial_pristupnost = None
        return self._initial_pristupnost

    @initial_pristupnost.setter
    def initial_pristupnost(self, value):
        """
        Provádí operaci initial pristupnost.

        :param value: Parametr ``value`` slouží jako vstup pro logiku funkce ``initial_pristupnost``.
        """
        self._initial_pristupnost = value

    def save(self, *args, **kwargs):
        """
        Uloží změny objektu.

        :param args: Parametr ``args`` se předává do volání ``save()``.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``save()``.
        """
        if self.pk is not None:
            previous = SamostatnyNalez.objects.get(pk=self.pk)
            if previous.pristupnost != self.pristupnost:
                self.initial_pristupnost = previous.pristupnost
        super(SamostatnyNalez, self).save(*args, **kwargs)

    def set_zapsany(self, user):
        """
        Metoda pro nastavení stavu zapsaný a uložení změny do historie pro samostatný nález.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        """
        self.stav = SN_ZAPSANY
        Historie(
            typ_zmeny=ZAPSANI_SN,
            uzivatel=user,
            vazba=self.historie,
        ).save()
        self.save()

    def set_vracen(self, user, new_state, poznamka):
        """
        Metoda pro vrácení o jeden stav méně a uložení změny do historie pro samostatný nález.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        :param new_state: Stavová nebo časová hodnota `new_state` používaná při rozhodování logiky.
        :param poznamka: Parametr ``poznamka`` se předává do volání ``Historie()``.
        """
        self.stav = new_state
        Historie(
            typ_zmeny=VRACENI_SN,
            uzivatel=user,
            poznamka=poznamka,
            vazba=self.historie,
        ).save()
        self.save()

    def set_odeslany(self, user):
        """
        Metoda pro nastavení stavu odeslaný a uložení změny do historie pro samostatný nález.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        """
        self.stav = SN_ODESLANY
        Historie(
            typ_zmeny=ODESLANI_SN,
            uzivatel=user,
            vazba=self.historie,
        ).save()
        self.save()

    def set_potvrzeny(self, user):
        """
        Metoda pro nastavení stavu potvrzený a uložení změny do historie pro samostatný nález.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        """
        self.stav = SN_POTVRZENY
        Historie(
            typ_zmeny=POTVRZENI_SN,
            uzivatel=user,
            vazba=self.historie,
        ).save()
        self.save()

    def set_archivovany(self, user):
        """
        Metoda pro nastavení stavu archivovaný a uložení změny do historie pro samostatný nález.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        """
        self.stav = SN_ARCHIVOVANY
        Historie(
            typ_zmeny=ARCHIVACE_SN,
            uzivatel=user,
            vazba=self.historie,
        ).save()
        self.save()

    def get_absolute_url(self):
        """
        Metoda pro získaní absolut url záznamu podle identu.

        :return: Vrací výsledek volání ``reverse()``.
        """
        return reverse("pas:detail", kwargs={"ident_cely": self.ident_cely})

    def check_pred_archivaci(self):
        """
        Ověří pred archivaci.

        :return: Vrací proměnná ``resp``.
        """
        resp = []
        if not self.soubory.soubory.exists():
            resp.append(_("pas.models.samostatnyNalez.checkPredArchivaci.soubory.text"))
        resp = [str(x) for x in resp]
        return resp

    def check_pred_potvrzenim(self, skip_soubory_check: bool = False):
        """
        Ověří pred potvrzenim.

        :param skip_soubory_check: Pokud ``True``, kontrola přítomnosti souborů se přeskočí,
            což prakticky způsobí, že metoda neprovede žádnou kontrolu. Parametr je přidán
            pro zachování konzistence s :meth:`check_pred_odeslanim` a může být užitečný
            v budoucnu.
        :return: Vrací proměnná ``resp``.
        """
        resp = []
        if not skip_soubory_check and not self.soubory.soubory.exists():
            resp.append(_("pas.models.samostatnyNalez.checkPredPotvrzenim.soubory.text"))
        resp = [str(x) for x in resp]
        return resp

    def check_pred_odeslanim(self, skip_soubory_check: bool = False):
        """
        Metoda na kontrolu prerekvizit pred posunem do stavu odeslaný:

        polia: obdobi, datum_nalezu, lokalizace, okolnosti, specifikace, druh_nalezu, nalezce, geom, hloubka, katastr jsou vyplněna.

        Samostaný nález má připojený alespoň jeden soubor (pokud ``skip_soubory_check`` není ``True``).

        :param skip_soubory_check: Pokud ``True``, kontrola přítomnosti souborů se přeskočí.

            :return: Vrací proměnná ``resp``.
        """
        resp = []
        if not self.obdobi:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.obdobi.text"))
        if not self.datum_nalezu:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.datumNalezu.text"))
        if not self.lokalizace:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.lokalizace.text"))
        if not self.okolnosti:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.okolnosti.text"))
        if not self.specifikace:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.specifikace.text"))
        if not self.druh_nalezu:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.druhNalezu.text"))
        if not self.nalezce:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.nalezce.text"))
        if not self.geom:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.geom.text"))
        if self.hloubka is None:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.hloubka.text"))
        if not self.katastr:
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.katastr.text"))
        if not skip_soubory_check and not self.soubory.soubory.exists():
            resp.append(_("pas.models.samostatnyNalez.checkPredOdeslanim.soubory.text"))
        resp = [str(x) for x in resp]
        return resp

    @property
    def nahled_soubor(self):
        """
        Vrací náhledový soubor (první podle názvu, shodně s výpisem souborů).

        :return: První soubor nebo None, pokud žádný neexistuje.

        """
        return prvni_soubor_dle_nazvu(self.soubory.soubory.all())

    @cached_property
    def large_thumbnail(self):
        """
        Vrací cestu k velké miniaturě obrázku.

        :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, None.
        """
        soubor = self.nahled_soubor
        if soubor:
            return soubor.large_thumbnail
        return None

    @cached_property
    def small_thumbnail(self):
        """
        Vrací cestu k malé miniaturě obrázku.

        :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, None.
        """
        soubor = self.nahled_soubor
        if soubor:
            return soubor.small_thumbnail
        return None

    def generate_coord_forms_initial(self):
        """
        Vygeneruje coord forms initial.

        :return: Vrací slovník.
        """
        geom = "0 0"
        if self.geom:
            geom = str(self.geom).split("(")[1].replace(", ", ",").replace(")", "")
        geom_sjtsk = "0 0"
        if self.geom_sjtsk:
            geom_sjtsk = str(self.geom_sjtsk).split("(")[1].replace(", ", ",").replace(")", "")
        if self.geom_system == "4326":
            system = "4326"
        elif self.geom_system == "5514":
            system = "5514"
        else:
            system = "4326"
        x1_wgs = geom.split(" ")[0]
        x2_wgs = geom.split(" ")[1]
        x1_sjtsk = geom_sjtsk.split(" ")[0]
        x2_sjtsk = geom_sjtsk.split(" ")[1]
        x1 = x1_wgs if system == "4326" else x1_sjtsk
        x2 = x2_wgs if system == "4326" else x2_sjtsk
        return {
            "visible_x1": x1,
            "visible_x2": x2,
            "coordinate_wgs84_x1": x1_wgs,
            "coordinate_wgs84_x2": x2_wgs,
            "coordinate_sjtsk_x1": x1_sjtsk,
            "coordinate_sjtsk_x2": x2_sjtsk,
            "coordinate_system": system,
        }

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        db_table = "samostatny_nalez"
        constraints = [
            CheckConstraint(
                condition=(
                    (Q(geom_system="5514") & Q(geom_sjtsk__isnull=False))
                    | (Q(geom_system="4326") & Q(geom__isnull=False))
                    | (Q(geom_sjtsk__isnull=True) & Q(geom__isnull=True))
                ),
                name="samostatny_nalez_geom_check",
            ),
        ]

    def __str__(self):
        """
               Vrací textovou reprezentaci objektu.

        Textová reprezentace objektu.

            :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, str.
        """
        if self.ident_cely:
            return self.ident_cely
        else:
            return "Samostatny nalez [ident_cely not yet assigned]"

    def get_permission_object(self):
        """
        Vrací permission object.

        :return: Vrací proměnná ``self``.
        """
        return self

    def get_create_user(self):
        """
        Vrací create user.

        :return: Vrací n-tici.
        """
        try:
            return (self.historie.historie_set.filter(typ_zmeny=ZAPSANI_SN)[0].uzivatel,)
        except Exception:
            return ()

    def get_create_org(self):
        """
        Vrací create org.

        Zahrnuje organizaci projektu i cílovou organizaci nálezu (``predano_organizace``), pokud je nastavena
        a nejde o kontrolu oprávnění k přesunu nálezu (viz ``check_presun_permission``).

        :return: Vrací n-tici.
        """
        orgs = []
        proj_org = self.projekt.organizace
        if proj_org:
            orgs.append(proj_org)
        if self.predano_organizace and self.predano_organizace != proj_org and not _ignore_predano_organizace.get():
            orgs.append(self.predano_organizace)
        return tuple(orgs)

    def navrh_predano_organizace(self):
        """
        Vrátí organizaci projektu navrženou k předvyplnění pole „Předáno organizaci“.

        Návrh vznikne jen tehdy, když nález nemá uloženou organizaci uložení (``predano_organizace``),
        jeho projekt má organizaci a typ této organizace je muzeum (``TYP_ORGANIZACE_MUZEUM_ID``).
        Metoda nic neukládá; zda návrh použít jako počáteční hodnotu formuláře, rozhoduje volající.

        :return: Organizace projektu, nebo ``None``, pokud návrh nevznikne.
        """
        if self.predano_organizace_id is not None or self.projekt_id is None:
            return None
        organizace = self.projekt.organizace
        if organizace is not None and organizace.typ_organizace_id == TYP_ORGANIZACE_MUZEUM_ID:
            return organizace
        return None

    @property
    def redis_snapshot_id(self):
        """
        Vrací identifikátor snímku v Redisu.
        """
        from pas.views import SamostatnyNalezListView

        return f"{SamostatnyNalezListView.redis_snapshot_prefix}_{self.ident_cely}"

    def generate_redis_snapshot(self):
        """
        Vygeneruje Redis snapshot tohoto záznamu (deleguje na :meth:`generate_redis_snapshots`).

        :return: N-tice (klíč, data); data jsou ``None``, pokud záznam v databázi neexistuje.
        """
        key = self.redis_snapshot_id
        return key, SamostatnyNalez.generate_redis_snapshots([self]).get(key)

    @classmethod
    def generate_redis_snapshots(cls, records):
        """
        Vygeneruje Redis snapshoty více záznamů jednou tabulkou ``SamostatnyNalezTable``.

        Související záznamy zobrazované v tabulce se načítají hromadně (``select_related`` /
        ``prefetch_related``), takže počet dotazů nezávisí na počtu záznamů.

        :param records: Instance modelu, pro které se snapshoty generují.
        :return: Slovník ``{redis_snapshot_id: data}`` pro záznamy nalezené v databázi.
        """
        from pas.tables import SamostatnyNalezTable

        data = (
            cls.objects.filter(pk__in=[record.pk for record in records])
            .select_related(
                "katastr__okres__kraj",
                "nalezce",
                "predano_organizace",
                "obdobi",
                "druh_nalezu",
                "specifikace",
                "pristupnost",
                "okolnosti",
            )
            .defer(
                "katastr__hranice",
                "katastr__definicni_bod",
                "katastr__okres__hranice",
                "katastr__okres__definicni_bod",
                "katastr__okres__kraj__hranice",
                "katastr__okres__kraj__definicni_bod",
            )
        )
        return RedisConnector.prepare_models_for_redis(SamostatnyNalezTable(data=data))

    def presun_do_projektu(self, novy_projekt, user, fedora_transaction):
        """
        Přesune nález do jiného projektu.

        Nález dostane nový ident podle cílového projektu, v databázi zůstává stejný záznam (tím se zachová historie
        nálezu i jeho souborů). Kontejner a soubory ve Fedoře se přesunou přes ``record_ident_change`` s
        ``delete_container=False`` (původní kontejner se označí jako smazaný a nový dostane ``dcterms:replaces``).
        Již přidělené IGSN se v nálezu vyprázdní a nové se přidělí při další archivaci. Skrytí původního záznamu
        v DataCite (nevratné) se po commitu DB a Fedory zařadí jako Celery úloha s opakováním, takže při selhání
        nezůstane nález s mrtvým IGSN. Před výpočtem identu se ve stálém pořadí zamknou oba projekty a přesouvaný
        nález se znovu načte z DB, aby se neuložila zastaralá data. Údaj ``původní ident -> nový ident`` se doplní
        do poznámky záznamu SN01 v historii. Fedora transakci uzavírá až poslední ``save()`` (callback po commitu DB).

        :param novy_projekt: Cílový projekt typu průzkum.
        :param user: Uživatel provádějící přesun (nepoužívá se; historie přesunu se doplňuje do existujícího záznamu SN01).
        :param fedora_transaction: Aktivní Fedora transakce nálezu.
        :raises MaximalIdentNumberError: Pokud cílový projekt již dosáhl maxima nálezů.
        :raises PresunNalezuNeniMozny: Pokud už nález není ve výchozím projektu.
        """
        from core.ident_cely import get_sn_ident

        puvodni_projekt_id = self.projekt_id
        # Oba projekty se zamykají najednou ve stálém pořadí (podle pk): souběžné přesuny tam a zpět se nezablokují
        # a nikdo si nevezme stejný ident. Poté se zamkne a znovu načte přesouvaný nález i oba projekty, aby se
        # neuložila zastaralá data (např. souběžná úprava uložení nebo stavu projektu).
        list(
            Projekt.objects.select_for_update()
            .filter(pk__in={puvodni_projekt_id, novy_projekt.pk})
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        SamostatnyNalez.objects.select_for_update().get(pk=self.pk)
        self.refresh_from_db()
        if self.projekt_id != puvodni_projekt_id or self.projekt_id == novy_projekt.pk:
            # Souběžný nebo opakovaný přesun už nález přesunul; nesmí se přečíslovat podruhé.
            raise PresunNalezuNeniMozny(self.ident_cely)
        old_projekt = self.projekt
        novy_projekt.refresh_from_db()
        old_ident = self.ident_cely
        new_ident = get_sn_ident(novy_projekt)
        self.active_transaction = fedora_transaction
        puvodni_igsn = self.igsn
        self.igsn = None
        self.projekt = novy_projekt
        self.ident_cely = new_ident
        self.save()
        if puvodni_igsn:
            # Registrováno jako první ``on_commit`` callback, před zápisy do Fedory (``record_ident_change``,
            # metadata projektů, zavření transakce): Django po výjimce v callbacku už další nespustí, takže selhání
            # Fedory po commitu DB nesmí zabránit skrytí původního IGSN (selhání commitu DB callbacky nespustí vůbec).
            transaction.on_commit(lambda: _zaradit_skryti_igsn(self.pk, old_ident, puvodni_igsn))
        self.record_ident_change(old_ident, fedora_transaction, delete_container=False)
        # Čas je až za dvojicí identů: odkazy ``/id/<starý ident>`` hledají v historii text ``starý ident ->``.
        poznamka = f"{old_ident} -> {new_ident} ({date_format(timezone.localtime(), 'j. n. Y H:i')})"
        zapsani = self.historie.historie_set.filter(typ_zmeny=ZAPSANI_SN).order_by("datum_zmeny", "pk").first()
        if zapsani is not None:
            zapsani.poznamka = f"{zapsani.poznamka}; {poznamka}" if zapsani.poznamka else poznamka
            zapsani.save()
        else:
            # Záznam SN01 se nevytváří: jeho uživatel určuje vlastníka nálezu a přesouvající uživatel by jím neoprávněně
            # (trvale) získal vlastnická práva.
            logger.warning("pas.models.presun.zapsani_sn_chybi", extra={"ident_cely": new_ident})
        for projekt in (old_projekt, novy_projekt):
            projekt.set_pristupnost()
            projekt.active_transaction = fedora_transaction
            projekt.save()
        # Zavření Fedora transakce se zaregistruje až jako poslední ``on_commit`` callback, jinak by se předchozí
        # zápisy (``dcterms:replaces``, metadata projektů) spouštěly na už uzavřené transakci.
        self.close_active_transaction_when_finished = True
        self.save()

    def set_igsn(self):
        """Nastaví igsn. v aplikaci."""
        self.igsn = f"{settings.IGSN_PREFIX}/{self.ident_cely}"

    def _get_igsn_client(self):
        """
        Vrací igsn client.

        :return: Načtená data odpovídající zadaným vstupům.
        """
        from pid.client import DigitalObjectIdentifierClient

        return DigitalObjectIdentifierClient(self)

    def igsn_exists(self):
        """
        Určuje, zda existuje IGSN identifikátor.
        """
        return self._get_igsn_client().check_record_exists()

    def igsn_delete(self, check_status=True):
        """
        Provádí operaci igsn delete.

        :param check_status: Parametr ``check_status`` předává se do volání ``delete_record()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``delete_record()``.
        """
        if self.igsn:
            return self._get_igsn_client().delete_record(check_status)

    def igsn_hide(self, check_status=True):
        """
        Provádí operaci igsn hide.

        :param check_status: Parametr ``check_status`` předává se do volání ``hide_record()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``hide_record()``.
        """
        if self.igsn:
            return self._get_igsn_client().hide_record(check_status)

    def igsn_publish(self, check_status=True):
        """
        Provádí operaci igsn publish.

        :param check_status: Parametr ``check_status`` předává se do volání ``publish_record()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``publish_record()``.
        """
        return self._get_igsn_client().publish_record(check_status)

    def igsn_update(self, check_status=True, reload_record=False):
        """
        Provádí operaci igsn update.

        :param check_status: Parametr ``check_status`` předává se do volání ``update_record()``, vstupuje do návratové hodnoty.
        :param reload_record: Parametr ``reload_record`` předává se do volání ``update_record()``, vstupuje do návratové hodnoty.

            :return: Vrací výsledek volání ``update_record()``.
        """
        if self.igsn:
            return self._get_igsn_client().update_record(check_status, reload_record)

    @property
    def igsn_url(self):
        """
        Vrací URL odkaz na nález v IGSN databázi.
        """
        return self._get_igsn_client().get_record_url()


class UzivatelSpoluprace(ExportModelOperationsMixin("uzivatel_spoluprace"), models.Model):
    """Databázový model spolupráce."""

    SPOLUPRACE_STATES = [
        (SPOLUPRACE_NEAKTIVNI, _("pas.models.uzivatelSpoluprace.states.neaktivni.label")),
        (SPOLUPRACE_AKTIVNI, _("pas.models.uzivatelSpoluprace.states.aktivni.label")),
    ]

    spolupracovnik = models.ForeignKey(
        User,
        models.RESTRICT,
        db_column="spolupracovnik",
        related_name="spoluprace_badatelu",
    )
    vedouci = models.ForeignKey(
        User,
        models.RESTRICT,
        db_column="vedouci",
        related_name="spoluprace_archeologu",
    )
    stav = models.SmallIntegerField(choices=SPOLUPRACE_STATES)
    historie = models.OneToOneField(
        HistorieVazby,
        models.SET_NULL,
        db_column="historie",
        blank=True,
        null=True,
        related_name="spoluprace_historie",
    )
    projekty = models.ManyToManyField(
        "projekt.Projekt",
        blank=True,
        related_name="spoluprace_projektu",
        limit_choices_to={"typ_projektu": TYP_PROJEKTU_PRUZKUM_ID},
        verbose_name=_("pas.models.uzivatelSpoluprace.projekty.label"),
    )

    def __init__(self, *args, **kwargs):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.
        """
        super().__init__(*args, **kwargs)
        self.suppress_signal = False
        self.active_transaction = None
        self.close_active_transaction_when_finished = False

    @property
    def aktivni(self):
        """
        Vrací hodnotu určující, zda je spolupráce aktivní.
        """
        return self.stav == SPOLUPRACE_AKTIVNI

    def muze_potvrdit(self, user):
        """
        Zjišťuje, zda smí uživatel potvrdit žádost o spolupráci.

        Potvrdit smí určený vedoucí, uživatel ze stejné organizace jako vedoucí a archivář či administrátor.

        Větev pro stejnou organizaci záměrně nekontroluje roli: omezení na archeologa zajišťuje matice práv
        (``uzivatelska_prava.csv``, trasy ``spoluprace/aktivace-email/<int:pk>`` a ``spoluprace/aktivovat/<int:pk>``), která
        badateli přístup zakazuje (``Základní_B = X``) a archeologovi povoluje jen vlastní organizaci (``US.ours``).
        Metodu proto nelze volat z tras mimo matici práv bez vlastní kontroly role; závislost hlídá test
        ``MaticePravSpolupraceTest``.

        :param user: Uživatel, který žádost potvrzuje.
        :return: ``True``, pokud je uživatel vedoucí, archivář, administrátor nebo patří do organizace vedoucího, jinak ``False``.
        """
        if not getattr(user, "is_authenticated", False):
            return False
        if user.pk == self.vedouci_id or user.hlavni_role.pk in (ROLE_ADMIN_ID, ROLE_ARCHIVAR_ID):
            return True
        return user.organizace_id is not None and user.organizace_id == self.vedouci.organizace_id

    def set_aktivni(self, user):
        """
        Metoda pro nastavení stavu aktivní a uložení změny do historie pro spolupráci.

        :param user: Uživatel zapisovaný do historie jako aktér, musí splňovat ``muze_potvrdit()``.
        :raises PermissionDenied: Pokud uživatel nesmí žádost potvrdit.
        """
        if not self.muze_potvrdit(user):
            raise PermissionDenied()
        self.stav = SPOLUPRACE_AKTIVNI
        Historie(
            typ_zmeny=SPOLUPRACE_AKTIVACE,
            uzivatel=user,
            vazba=self.historie,
        ).save()
        self.save()

    def set_neaktivni(self, user, duvod):
        """
        Metoda pro nastavení stavu neaktivní a uložení změny do historie pro spolupráci.

        :param user: Parametr ``user`` se předává do volání ``Historie()``.
        :param duvod: Textový důvod prováděné operace.
        """
        self.stav = SPOLUPRACE_NEAKTIVNI
        Historie(
            typ_zmeny=SPOLUPRACE_DEAKTIVACE,
            uzivatel=user,
            vazba=self.historie,
            poznamka=duvod,
        ).save()
        self.save()

    def check_pred_aktivaci(self):
        """
        Metoda na kontrolu prerekvizit pred posunem do stavu aktivní.

        Kontrola že stav není aktivný.

            :return: Vrací proměnná ``result``.
        """
        result = []
        if self.stav == SPOLUPRACE_AKTIVNI:
            result.append(str(_("pas.models.uzivatelSpoluprace.checkPredAktivaci.stav.text")))
        return result

    def check_pred_deaktivaci(self):
        """
        Metoda na kontrolu prerekvizit pred posunem do stavu neaktivní.

        Kontrola že stav není neaktivný.

            :return: Vrací proměnná ``result``.
        """
        result = []
        if self.stav == SPOLUPRACE_NEAKTIVNI:
            result.append(str(_("pas.models.uzivatelSpoluprace.checkPredDeaktivaci.stav.text")))
        return result

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        db_table = "uzivatel_spoluprace"
        unique_together = (("vedouci", "spolupracovnik"),)

    def __str__(self):
        """
               Vrací textovou reprezentaci objektu.

        Textová reprezentace objektu.

            :return: Vrací hodnotu podle větve zpracování.
        """
        return self.spolupracovnik.last_name + " + " + self.vedouci.last_name

    def get_create_user(self):
        """
        Vrací create user.

        :return: Vrací n-tici.
        """
        return (self.spolupracovnik,)

    def get_create_org(self):
        """
        Vrací create org.

        :return: Vrací n-tici.
        """
        return (self.vedouci.organizace,)

    @property
    def redis_snapshot_id(self):
        """
        Vrací identifikátor snímku v Redisu.
        """
        from pas.views import UzivatelSpolupraceListView

        return f"{UzivatelSpolupraceListView.redis_snapshot_prefix}_{self.pk}"

    def generate_redis_snapshot(self):
        """
        Vygeneruje Redis snapshot tohoto záznamu (deleguje na :meth:`generate_redis_snapshots`).

        :return: N-tice (klíč, data); data jsou ``None``, pokud záznam v databázi neexistuje.
        """
        key = self.redis_snapshot_id
        return key, UzivatelSpoluprace.generate_redis_snapshots([self]).get(key)

    @classmethod
    def generate_redis_snapshots(cls, records):
        """
        Vygeneruje Redis snapshoty více záznamů jednou tabulkou ``UzivatelSpolupraceTable``.

        Související záznamy zobrazované v tabulce se načítají hromadně (``select_related`` /
        ``prefetch_related``), takže počet dotazů nezávisí na počtu záznamů.

        :param records: Instance modelu, pro které se snapshoty generují.
        :return: Slovník ``{redis_snapshot_id: data}`` pro záznamy nalezené v databázi.
        """
        from pas.tables import UzivatelSpolupraceTable

        data = (
            cls.objects.filter(pk__in=[record.pk for record in records])
            .select_related("vedouci__organizace", "spolupracovnik__organizace")
            .prefetch_related(Prefetch("projekty", queryset=Projekt.objects.order_by("ident_cely")))
        )
        return RedisConnector.prepare_models_for_redis(UzivatelSpolupraceTable(data=data))

    @classmethod
    def get_by_ident_cely(cls, pk):
        """
        Vrací by ident cely.

        :param pk: Primární klíč zpracovávaného záznamu.

            :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``get()``, None.
        """
        try:
            return cls.objects.get(pk=pk)
        except Exception:
            return None
