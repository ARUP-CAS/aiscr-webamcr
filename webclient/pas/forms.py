import logging

from core.constants import (
    PROJEKT_STAV_UKONCENY_V_TERENU,
    PROJEKT_STAV_ZAHAJENY_V_TERENU,
    ROLE_ADMIN_ID,
    ROLE_ARCHEOLOG_ID,
    ROLE_ARCHIVAR_ID,
)
from core.forms import BaseFilterForm, OptimisticLockingMixin, TwoLevelSelectField
from core.translation import format_message
from core.widgets import AutocompleteModelSelect2, AutocompleteSelect2Multiple
from crispy_forms.bootstrap import AppendedText
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Layout
from django import forms
from django.contrib.auth.models import Group
from django.contrib.gis.forms import ValidationError
from django.db.models import Q
from django.forms import ModelChoiceField
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop
from heslar.hesla import HESLAR_OBDOBI, HESLAR_OBDOBI_KAT, HESLAR_PREDMET_DRUH, HESLAR_PREDMET_DRUH_KAT
from heslar.hesla_dynamicka import TYP_PROJEKTU_PRUZKUM_ID
from heslar.views import heslar_12
from pas.models import SamostatnyNalez, UzivatelSpoluprace
from projekt.models import Projekt
from uzivatel.models import User

logger = logging.getLogger(__name__)


def validate_uzivatel_email(email):
    """
    Funkce pro validaci zadaného emailu uživatele.

    :param email: Uživatel nebo osoba ``email``, v jejímž kontextu se operace provádí.

        :raises ValidationError: Vyvolá se při splnění podmínky ``not user.exists()``; nebo při splnění podmínky ``user[0].hlavni_role not in Group.objects.filter(id__in=(ROLE_ARCHEOLOG_ID, ROLE_ADMIN_ID, ROLE_ARCHIVAR_ID))``.
    """
    user = User.objects.filter(email=email)
    if not user.exists():
        raise ValidationError(
            format_message(gettext_noop("pas.forms.te_uzivatel_email.error.noUser"), email=email),
        )
    if user[0].hlavni_role not in Group.objects.filter(id__in=(ROLE_ARCHEOLOG_ID, ROLE_ADMIN_ID, ROLE_ARCHIVAR_ID)):
        logger.debug(
            "validate_uzivatel_email.ValidationError",
            extra={"email": email, "info": user[0].hlavni_role},
        )
        raise ValidationError(
            format_message(gettext_noop("pas.forms.te_uzivatel_email.error.wrongGroup"), email=email),
        )


class ProjectModelChoiceField(ModelChoiceField):
    """Třída pro správně zobrazení label."""

    def label_from_instance(self, obj):
        """
        Provádí operaci label from instance.

        :param obj: Parametr ``obj`` pracuje se s atributy ``ident_cely``, ``vedouci_projektu``, vstupuje do návratové hodnoty.

            :return: Vrací hodnotu podle větve zpracování.
        """
        return obj.popis_s_vedoucim()


class PresunNalezForm(forms.Form):
    """Formulář pro výběr cílového projektu při přesunu samostatného nálezu."""

    def __init__(self, *args, user=None, nalez=None, **kwargs):
        """
        Inicializuje formulář a omezí nabídku projektů podle standardních pravidel.

        Nabízejí se projekty, které smí uživatel vybírat při zápisu nálezu, bez projektu, do kterého nález už patří.

        :param user: Uživatel, pro kterého se sestavuje nabídka cílových projektů.
        :param nalez: Přesouvaný samostatný nález; jeho aktuální projekt se z nabídky vynechá.
        """
        # Prefix zajistí unikátní id pole (``id_presun-projekt``): detail nálezu už prvek ``id_projekt`` obsahuje.
        kwargs.setdefault("prefix", "presun")
        super().__init__(*args, **kwargs)
        projekt_qs = Projekt.get_pruzkum_projekty_pro_uzivatele(user)
        if nalez is not None:
            projekt_qs = projekt_qs.exclude(pk=nalez.projekt_id)
        self.fields["projekt"] = ProjectModelChoiceField(
            queryset=projekt_qs,
            widget=forms.Select(
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"}
            ),
            help_text=_("pas.forms.presunNalezForm.projekt.tooltip"),
            label=_("pas.forms.presunNalezForm.projekt.label"),
        )
        self.helper = FormHelper(self)
        self.helper.form_tag = False
        self.helper.include_media = False
        self.helper.layout = Layout(Div(Div("projekt", css_class="col-sm-12"), css_class="row"))


class PotvrditNalezForm(forms.ModelForm):
    """Hlavní formulář pro potvrzení nálezu lokality."""

    predano = forms.BooleanField(
        required=False,
        widget=forms.Select(
            attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"},
            choices=(
                (True, _("pas.forms.potvrditNalezForm.prenado.choice.ano")),
                (False, _("pas.forms.potvrditNalezForm.prenado.choice.ne")),
            ),
        ),
        label=_("pas.forms.potvrditNalezForm.prenado.label"),
        help_text=_("pas.forms.potvrditNalezForm.prenado.tooltip"),
        error_messages={
            "required": _("pas.forms.potvrditNalezForm.prenado.errorMessage"),
        },
    )
    old_stav = forms.CharField(required=True, widget=forms.HiddenInput())

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        model = SamostatnyNalez
        fields = ("predano_organizace", "evidencni_cislo", "predano", "pristupnost")
        widgets = {
            "evidencni_cislo": forms.TextInput(),
            "predano_organizace": forms.Select(
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"}
            ),
            "pristupnost": forms.Select(
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"}
            ),
        }
        labels = {
            "evidencni_cislo": _("pas.forms.potvrditNalezForm.evidencniCislo.label"),
            "predano_organizace": _("pas.forms.potvrditNalezForm.predanoOrganizaci.label"),
            "pristupnost": _("pas.forms.potvrditNalezForm.pristupnost.label"),
        }
        help_texts = {
            "evidencni_cislo": _("pas.forms.potvrditNalezForm.evidencniCislo.tooltip"),
            "predano_organizace": _("pas.forms.potvrditNalezForm.predanoOrganizace.tooltip"),
            "pristupnost": _("pas.forms.potvrditNalezForm.pristupnost.tooltip"),
        }

    def __init__(
        self, *args, readonly=False, predano_required=False, predano_hidden=False, predano_prefill=False, **kwargs
    ):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param readonly: Parametr ``readonly`` slouží jako vstup pro logiku funkce ``__init__``.
        :param predano_required: Parametr ``predano_required`` slouží jako vstup pro logiku funkce ``__init__``.
        :param predano_hidden: Parametr ``predano_hidden`` ovlivňuje větvení podmínek; pokud je ``True``, pole ``predano_organizace`` se nezahrne do layoutu formuláře.
        :param predano_prefill: Pokud je ``True`` a formulář nemá odeslaná data, předvyplní pole ``predano_organizace``
            organizací navrženou metodou ``SamostatnyNalez.navrh_predano_organizace()``, nastaví atribut
            ``predano_prefilled`` a pod pole přidá upozornění na předvyplnění. Nic se tím neukládá.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.
        """
        super(PotvrditNalezForm, self).__init__(*args, **kwargs)
        self.predano_prefilled = False
        if predano_prefill and not self.is_bound:
            navrh = self.instance.navrh_predano_organizace()
            if navrh is not None:
                self.initial["predano_organizace"] = navrh.pk
                self.predano_prefilled = True
        self.fields["evidencni_cislo"].required = True
        self.fields["predano_organizace"].required = predano_required
        self.fields["predano"].required = predano_required
        self.fields["pristupnost"].required = True
        self.helper = FormHelper(self)
        if self.predano_prefilled:
            predano_organizace_layout = Div(
                "predano_organizace",
                HTML(
                    format_html(
                        '<div class="predano-organizace-prefill-notice alert alert-info small py-1 px-2" role="status">'
                        "{}</div>",
                        _("pas.forms.potvrditNalezForm.predanoOrganizace.prefillNotice"),
                    )
                ),
                css_class="col-sm-6 col-lg-3",
            )
        else:
            predano_organizace_layout = Div("predano_organizace", css_class="col-sm-6 col-lg-3")
        if not predano_hidden:
            self.helper.layout = Layout(
                Div(
                    predano_organizace_layout,
                    Div("evidencni_cislo", css_class="col-sm-6 col-lg-3"),
                    Div("predano", css_class="col-sm-6 col-lg-3"),
                    Div("pristupnost", css_class="col-sm-6 col-lg-3"),
                    Div("old_stav"),
                    css_class="row",
                ),
            )
        else:
            self.helper.layout = Layout(
                Div(
                    Div("evidencni_cislo", css_class="col-sm-6 col-lg-3"),
                    Div("predano", css_class="col-sm-6 col-lg-3"),
                    Div("pristupnost", css_class="col-sm-6 col-lg-3"),
                    Div("old_stav"),
                    css_class="row",
                ),
            )
        for key in self.fields.keys():
            self.fields[key].disabled = readonly
        self.helper.form_tag = False
        for key in self.fields.keys():
            if isinstance(self.fields[key].widget, forms.widgets.Select):
                self.fields[key].empty_label = ""
                if self.fields[key].disabled is True:
                    self.fields[key].widget.template_name = "core/select_to_text.html"
            if self.fields[key].disabled is True:
                self.fields[key].help_text = ""
                self.fields[key].required = False


class CreateSamostatnyNalezForm(OptimisticLockingMixin, forms.ModelForm):
    """Hlavní formulář pro vytvoření, editaci a zobrazení samostatnýho nálezu."""

    optimistic_lock_instance_fields = ["geom"]

    katastr = forms.CharField(
        label=_("pas.forms.createSamostatnyNalezForm.katastr.label"),
        error_messages={"required": _("pas.forms.createSamostatnyNalezForm.katastr.errorMessage")},
        help_text=_("pas.forms.createSamostatnyNalezForm.katastr.tooltip"),
        required=True,
    )

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        model = SamostatnyNalez
        fields = (
            "projekt",
            "nalezce",
            "datum_nalezu",
            "lokalizace",
            "okolnosti",
            "hloubka",
            "obdobi",
            "druh_nalezu",
            "pocet",
            "presna_datace",
            "specifikace",  # materiál
            "poznamka",
        )
        widgets = {
            "nalezce": AutocompleteModelSelect2(url="heslar:osoba-autocomplete"),
            "okolnosti": forms.Select(
                attrs={
                    "class": "selectpicker",
                    "data-multiple-separator": "; ",
                    "data-live-search": "true",
                    "data-container": ".content-with-table-responsive-container",
                }
            ),
            "specifikace": forms.Select(
                attrs={
                    "class": "selectpicker",
                    "data-multiple-separator": "; ",
                    "data-live-search": "true",
                }
            ),
            "presna_datace": forms.TextInput(),
            "pocet": forms.TextInput(),
            "poznamka": forms.TextInput(),
        }
        labels = {
            "projekt": _("pas.forms.createSamostatnyNalezForm.projekt.label"),
            "nalezce": _("pas.forms.createSamostatnyNalezForm.nalezce.label"),
            "datum_nalezu": _("pas.forms.createSamostatnyNalezForm.datumNalezu.label"),
            "lokalizace": _("pas.forms.createSamostatnyNalezForm.lokalizace.label"),
            "okolnosti": _("pas.forms.createSamostatnyNalezForm.okolnosti.label"),
            "hloubka": _("pas.forms.createSamostatnyNalezForm.hloubka.label"),
            "obdobi": _("pas.forms.createSamostatnyNalezForm.obdobi.label"),
            "druh_nalezu": _("pas.forms.createSamostatnyNalezForm.druhNalezu.label"),
            "pocet": _("pas.forms.createSamostatnyNalezForm.pocet.label"),
            "presna_datace": _("pas.forms.createSamostatnyNalezForm.presnaDatace.label"),
            "specifikace": _("pas.forms.createSamostatnyNalezForm.specifikace.label"),
            "poznamka": _("pas.forms.createSamostatnyNalezForm.poznamka.label"),
        }
        help_texts = {
            "nalezce": _("pas.forms.createSamostatnyNalezForm.nalezce.tooltip"),
            "datum_nalezu": _("pas.forms.createSamostatnyNalezForm.datumNalezu.tooltip"),
            "lokalizace": _("pas.forms.createSamostatnyNalezForm.lokalizace.tooltip"),
            "okolnosti": _("pas.forms.createSamostatnyNalezForm.okolnosti.tooltip"),
            "hloubka": _("pas.forms.createSamostatnyNalezForm.hloubka.tooltip"),
            "obdobi": _("pas.forms.createSamostatnyNalezForm.obdobi.tooltip"),
            "druh_nalezu": _("pas.forms.createSamostatnyNalezForm.druhNalezu.tooltip"),
            "pocet": _("pas.forms.createSamostatnyNalezForm.pocet.tooltip"),
            "presna_datace": _("pas.forms.createSamostatnyNalezForm.presnaDatace.tooltip"),
            "specifikace": _("pas.forms.createSamostatnyNalezForm.specifikace.tooltip"),
            "poznamka": _("pas.forms.createSamostatnyNalezForm.poznamka.tooltip"),
        }

    def __init__(
        self, *args, readonly=False, user=None, required=None, required_next=None, project_ident=None, **kwargs
    ):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param readonly: Parametr ``readonly`` ovlivňuje větvení podmínek.
        :param user: Parametr ``user`` se předává do volání ``ProjectModelChoiceField()``, ``filter()``, pracuje se s atributy ``moje_spolupracujici_organizace``, ``moje_stavy_pruzkumnych_projektu``.
        :param required: Parametr ``required`` ovlivňuje větvení podmínek.
        :param required_next: Parametr ``required_next`` slouží jako vstup pro logiku funkce ``__init__``.
        :param project_ident: Identifikátor ``project_ident`` používaný pro dohledání cílového záznamu.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``, pracuje se s atributy ``pop``.
        """
        projekt_disabled = kwargs.pop("projekt_disabled", False)
        super(CreateSamostatnyNalezForm, self).__init__(*args, **kwargs)
        self.fields["lokalizace"].widget.attrs["rows"] = 2
        self.fields["pocet"].widget.attrs["rows"] = 1
        self.fields["presna_datace"].widget.attrs["rows"] = 1
        self.fields["poznamka"].widget.attrs["rows"] = 1
        projekt_qs = Projekt.get_pruzkum_projekty_pro_uzivatele(user)
        if getattr(self.instance, "projekt_id", None):
            projekt_qs = (
                Projekt.objects.filter(Q(pk__in=projekt_qs.values("pk")) | Q(pk=self.instance.projekt_id))
                .select_related("vedouci_projektu")
                .order_by("ident_cely")
            )
        self.fields["projekt"] = ProjectModelChoiceField(
            queryset=projekt_qs,
            widget=forms.Select(
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"}
            ),
            help_text=_("pas.forms.createSamostatnyNalezForm.projekt.tooltip"),
            label=_("pas.forms.createSamostatnyNalezForm.projekt.label"),
            initial=Projekt.objects.filter(ident_cely=project_ident)[0] if project_ident else None,
        )
        self.fields["katastr"].widget.attrs["readonly"] = True
        self.fields["druh_nalezu"] = TwoLevelSelectField(
            label=_("pas.forms.createSamostatnyNalezForm.druhNalezu.label"),
            widget=forms.Select(
                choices=heslar_12(HESLAR_PREDMET_DRUH, HESLAR_PREDMET_DRUH_KAT),
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"},
            ),
            help_text=_("pas.forms.createSamostatnyNalezForm.druhNalezu.tooltip"),
        )
        self.fields["obdobi"] = TwoLevelSelectField(
            label=_("pas.forms.createSamostatnyNalezForm.obdobi.label"),
            widget=forms.Select(
                choices=heslar_12(HESLAR_OBDOBI, HESLAR_OBDOBI_KAT),
                attrs={"class": "selectpicker", "data-multiple-separator": "; ", "data-live-search": "true"},
            ),
            help_text=_("pas.forms.createSamostatnyNalezForm.obdobi.tooltip"),
        )
        self.fields["druh_nalezu"].required = False
        self.fields["obdobi"].required = False
        if readonly:
            nalezce_div = Div(
                "nalezce",
                css_class="col-sm-4",
            )
        else:
            nalezce_div = Div(
                AppendedText(
                    "nalezce",
                    mark_safe(
                        '<button id="create-nalezce-osoba" class="btn btn-sm app-btn-in-form" type="button" name="button"><span class="material-icons">add</span></button>'
                    ),
                ),
                css_class="col-sm-6 col-lg-4 input-osoba select2-input",
            )
        self.helper = FormHelper(self)
        self.helper.layout = Layout(
            Div(
                Div("projekt", css_class="col-sm-6 col-lg-4"),
                nalezce_div,
                Div("datum_nalezu", css_class="col-sm-6 col-lg-4"),
                Div("lokalizace", css_class="col-sm-12 col-lg-8"),
                Div("katastr", css_class="col-sm-6 col-lg-4"),
                Div("okolnosti", css_class="col-sm-6 col-lg-6"),
                Div("hloubka", css_class="col-sm-6 col-lg-4"),
                Div("obdobi", css_class="col-sm-6 col-lg-4"),
                Div("druh_nalezu", css_class="col-sm-4 col-lg-4"),
                Div("pocet", css_class="col-sm-4 col-lg-4"),
                Div("presna_datace", css_class="col-sm-4 col-lg-4"),
                Div("specifikace", css_class="col-sm-4 col-lg-4"),
                Div("poznamka", css_class="col-sm-4 col-lg-4"),
                css_class="row",
            ),
        )
        self.helper.form_tag = False
        for key in self.fields.keys():
            self.fields[key].disabled = readonly
            if isinstance(self.fields[key].widget, forms.widgets.Select):
                self.fields[key].empty_label = ""
                if self.fields[key].disabled is True:
                    if key == "nalezce":
                        self.fields[key].widget = forms.widgets.Select()
                    self.fields[key].widget.template_name = "core/select_to_text.html"
            if self.fields[key].disabled is True:
                self.fields[key].help_text = ""
                self.fields[key].required = False
            if required:
                self.fields[key].required = True if key in required else False
                if "class" in self.fields[key].widget.attrs.keys():
                    self.fields[key].widget.attrs["class"] = str(self.fields[key].widget.attrs["class"]) + (
                        " required-next" if key in required_next else ""
                    )
                else:
                    self.fields[key].widget.attrs["class"] = "required-next" if key in required_next else ""
        if projekt_disabled:
            self.fields["projekt"].disabled = projekt_disabled
        if self.instance is not None:
            self.fields["katastr"].initial = self.instance.katastr


class CreateZadostForm(forms.Form):
    """Hlavní formulář pro vytvoření, editaci a zobrazení žádosti o spoluprácu."""

    email_uzivatele = forms.EmailField(
        label=_("pas.forms.createZadostForm.emailUzivatele.label"),
        widget=forms.EmailInput(attrs={"placeholder": _("pas.forms.createZadostForm.emailUzivatele.placeholder")}),
        required=True,
        validators=[validate_uzivatel_email],
        help_text=_("pas.forms.createZadostForm.emailUzivatele.tooltip"),
    )
    text = forms.CharField(
        widget=forms.Textarea,
        required=True,
        help_text=_("pas.forms.createZadostForm.text.tooltip"),
        label=_("pas.forms.createZadostForm.text.label"),
    )

    def __init__(self, *args, **kwargs):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.
        """
        super(CreateZadostForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper(self)
        self.helper.form_tag = False


class PasFilterForm(BaseFilterForm):
    """Implementuje komponentu ``PasFilterForm`` v rámci aplikace."""

    list_to_check = ["historie_datum_zmeny_od", "datum_nalezu"]


class DeaktivovatSpolupraciForm(forms.Form):
    """Formulář pro deaktivaci záznamu. Obsahuje jen text pole pro zdůvodnění deaktivace."""

    reason = forms.CharField(
        label=_("pas.forms.DeaktivovatSpolupraciForm.reason.label"),
        required=True,
        help_text=_("pas.forms.DeaktivovatSpolupraciForm.reason.tooltip"),
    )

    def __init__(self, *args, **kwargs):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.
        """
        super(DeaktivovatSpolupraciForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper(self)
        self.helper.form_tag = False


class EditSpolupraceProjektyForm(forms.ModelForm):
    """Formulář pro editaci přiřazených projektů ke spolupráci."""

    class Meta:
        """Implementuje komponentu ``Meta`` v rámci aplikace."""

        model = UzivatelSpoluprace
        fields = ("projekty",)

    def __init__(self, *args, vedouci_organizace=None, **kwargs):
        """
        Inicializuje instanci třídy.

        :param args: Parametr ``args`` se předává do volání ``__init__()``.
        :param vedouci_organizace: Organizace vedoucího spolupráce pro filtrování dostupných projektů.
        :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.
        """
        super().__init__(*args, **kwargs)
        if vedouci_organizace is not None:
            qs = Projekt.objects.filter(
                typ_projektu=TYP_PROJEKTU_PRUZKUM_ID,
                organizace=vedouci_organizace,
                stav__in=[PROJEKT_STAV_ZAHAJENY_V_TERENU, PROJEKT_STAV_UKONCENY_V_TERENU],
            ).order_by("ident_cely")
        else:
            qs = Projekt.objects.none()
        self.fields["projekty"].widget = AutocompleteSelect2Multiple()
        self.fields["projekty"].queryset = qs
        self.fields["projekty"].label_from_instance = Projekt.popis_s_vedoucim
        self.fields["projekty"].required = False
        self.fields["projekty"].label = _("pas.forms.editSpolupraceProjekyForm.projekty.label")
        self.fields["projekty"].help_text = _("pas.forms.editSpolupraceProjekyForm.projekty.tooltip")
        self.helper = FormHelper(self)
        self.helper.form_tag = False
