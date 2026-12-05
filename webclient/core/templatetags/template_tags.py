import logging
from datetime import datetime

import core.message_constants as mc
from core.constants import (
    SOUVISEJICI_RADKY_BEZ_LIMITU,
    SOUVISEJICI_RADKY_LIMIT,
    SOUVISEJICI_RADKY_PARAM,
    SOUVISEJICI_RADKY_VYSLEDEK_KLIC,
    SOUVISEJICI_RADKY_VYSLEDEK_RADKY,
    SOUVISEJICI_RADKY_VYSLEDEK_ZBYVAJICI_URL,
)
from core.setting_models import CustomAdminSettings
from core.utils import get_set_maintenance_in_cache
from django import template
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import QueryDict
from django.template import Node, TemplateSyntaxError
from django.utils.html import escape
from django.utils.http import urlencode
from django.utils.safestring import mark_safe
from django_tables2.templatetags.django_tables2 import context_processor_error_msg, token_kwargs

register = template.Library()
logger = logging.getLogger(__name__)


# Získá textovou konstantu zprávy pro automatické odhlášení.
@register.simple_tag
def get_message(message):
    """
    Vrátí bezpečně escapovaný text konstanty podle jejího názvu.

    :param message: Parametr ``message`` předává se do volání ``mark_safe()``, ``str()``, vstupuje do návratové hodnoty.

        :return: Vrací výsledek volání ``mark_safe()``.
    """
    return mark_safe("'%s'" % str(getattr(mc, message, "Message constant not found")))


class QuerystringNodeMulti(Node):
    """Implementuje komponentu ``QuerystringNodeMulti`` v rámci aplikace."""

    def __init__(self, updates, removals, asvar=None):
        """
        Inicializuje instanci třídy.

        :param updates: Časový údaj ``updates`` použitý při filtrování nebo výpočtu.
        :param removals: Kolekce nebo datová struktura `removals` zpracovávaná touto funkcí.
        :param asvar: Parametr ``asvar`` slouží jako vstup pro logiku funkce ``__init__``.
        """
        super().__init__()
        self.updates = updates
        self.removals = removals
        self.asvar = asvar

    def render(self, context):
        """
        Vyrenderuje hodnotu. v aplikaci.

        :param context: Parametr ``context`` se předává do volání ``dict()``, ``resolve()``, ovlivňuje větvení podmínek.

            :return: Vrací hodnotu podle větve zpracování, typicky: str, proměnná ``value``.
            :raises ImproperlyConfigured: Vyvolá se při splnění podmínky ``'request' not in context``.
        """
        if "request" not in context:
            raise ImproperlyConfigured(context_processor_error_msg % "querystring")

        params = dict(context["request"].GET)
        old_params = {}
        for key, value in self.updates.items():
            if isinstance(key, str):
                if key in params and key == "sort":
                    old_params[key] = list(params[key])
                    for index, val in enumerate(params[key]):
                        if val == value or val == str("-" + value):
                            old_params[key].pop(index)
                params[key] = value
                continue
            key = key.resolve(context)
            value = value.resolve(context)

            if key not in ("", None):
                if key in params and key == "sort":
                    old_params[key] = list(params[key])
                    for index, val in enumerate(params[key]):
                        if val == value or val == str("-" + value) or str("-" + val) == str(value):
                            old_params[key].pop(index)
                params[key] = value

        for removal in self.removals:
            params.pop(removal.resolve(context), None)
        value = escape("?" + urlencode(params, doseq=True))
        if old_params:
            value = value + escape("&" + urlencode(old_params, doseq=True))

        if self.asvar:
            context[str(self.asvar)] = value
            return ""
        else:
            return value


@register.tag
def querystring_multi(parser, token):
    """
    Upravuje řetězec dotazu přidáním nebo změnou parametru s více hodnotami.

    Vytvoří URL (obsahující pouze dotazový řetězec [včetně „?“]) odvozený
    z dotazového řetězce aktuální URL, a to jeho aktualizací pomocí zadaných
    klíčových argumentů.

    Příklad (předpokládejme, že URL je „/abc/?gender=male&name=Brad“):
    # {% querystring „name“=„abc“ „age“=15 %}
    ?name=abc&gender=male&age=15
    {% querystring „name“=„Ayers“ „age“=20 %}
    ?name=Ayers&gender=male&age=20
    {% querystring „name“=‚Ayers‘ without „gender“ %}
    ?name=Ayers

    :param parser: Parametr ``parser`` předává se do volání ``token_kwargs()``, pracuje se s atributy ``compile_filter``.
    :param token: Textový nebo strukturální vstup `token` používaný při sestavení nebo zpracování obsahu.

    :return: Vrací výsledek volání ``QuerystringNodeMulti()``.
    :raises TemplateSyntaxError: Vyvolá se při splnění podmínky ``bits and bits.pop(0) != 'without'``.
    """
    bits = token.split_contents()
    tag = bits.pop(0)
    updates = token_kwargs(bits, parser)

    asvar_key = None
    for key in updates:
        if str(key) == "as":
            asvar_key = key

    if asvar_key is not None:
        asvar = updates[asvar_key]
        del updates[asvar_key]
    else:
        asvar = None

    # V této fázi by ``bits`` nemělo obsahovat páry a=b; buď je prázdné,
    # nebo obsahuje argumenty za klíčovým slovem ``without``.
    if bits and bits.pop(0) != "without":
        raise TemplateSyntaxError("Malformed arguments to '%s'" % tag)
    removals = [parser.compile_filter(bit) for bit in bits]
    return QuerystringNodeMulti(updates, removals, asvar=asvar)


# Vrátí informaci o zapnutém režimu údržby.
@register.simple_tag
def get_maintenance():
    """
    Vrátí aktuální odstávku pro zobrazení v šabloně.

    :return: Aktivní instance ``OdstavkaSystemu`` nebo ``False``, pokud není
        aktivní žádná odstávka.
    """
    return get_set_maintenance_in_cache() or False


@register.simple_tag
def get_server_domain():
    """
    Vrátí doménu používanou pro e-mailové odkazy.

    :return: Vrací atribut objektu.
    """
    return settings.EMAIL_SERVER_DOMAIN_NAME


@register.simple_tag
def get_site_url():
    """
    Vrátí základní URL adresu aplikace.

    :return: Vrací atribut objektu.
    """
    return settings.SITE_URL


@register.simple_tag
def get_settings(item_group, item_id):
    """
    Vrací settings. v aplikaci.

    :param item_group: Parametr ``item_group`` předává se do volání ``filter()``, ``error()``.
    :param item_id: Identifikátor objektu ``item``.

        :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, str.
    """
    settings_query = CustomAdminSettings.objects.filter(item_group=item_group, item_id=item_id)
    if settings_query.count() > 0:
        return settings_query.last().value
    logger.error("core.template_tags.get_settings.missing_settings", extra={"group": item_group, "pk": item_id})
    return ""


@register.simple_tag
def message_top(forloop_counter):
    """
    Vypočítá vertikální offset pro vykreslení systémových zpráv.

    :param forloop_counter: Parametr ``forloop_counter`` vstupuje do návratové hodnoty.

        :return: Vrací hodnotu podle větve zpracování.
    """
    # 65 px je výška jedné zprávy včetně okrajů.
    return forloop_counter * 65 + 15


@register.simple_tag
def get_datetime_now():
    """
    Vrátí aktuální datum a čas ve formátu používaném v šablonách.

    :return: Vrací výsledek volání ``strftime()``.
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@register.simple_tag
def get_test_env():
    """
    Vrátí příznak testovacího prostředí.

    :return: Vrací atribut objektu.
    """
    return settings.TEST_ENV


@register.simple_tag
def soubor_nahled_url(soubor, typ_vazby, ident_cely):
    """
    Vrátí verzovanou URL malého náhledu souboru (viz ``Soubor.thumbnail_url``).

    :param soubor: Instance ``Soubor``.
    :param typ_vazby: Typ vazby souboru.
    :param ident_cely: Identifikátor nadřazeného záznamu.
    :return: URL náhledu s parametrem ``?v=``.
    """
    return soubor.thumbnail_url(typ_vazby, ident_cely)


@register.simple_tag(takes_context=True)
def omezit_radky(context, radky, klic, url=None):
    """
    Omezí řádky tabulky souvisejících záznamů na detailu na prvních ``SOUVISEJICI_RADKY_LIMIT`` řádků.

    Bez limitu se vrátí všechny řádky, pokud kontext nese ``SOUVISEJICI_RADKY_BEZ_LIMITU`` (modaly připojení/odpojení)
    nebo v něm chybí ``request``. Pokud ``request.GET[SOUVISEJICI_RADKY_PARAM]`` je rovno ``klic``,
    vrátí se jen řádky za limitem — odpověď tlačítka „Načíst zbývající záznamy“. Jinak se načte
    o jeden řádek víc než limit, aby šlo bez dalšího ``count()`` poznat, zda zbývají další.

    URL zbytku vede na ``url``, pokud je zadané — tabulky vložené přímo do detailu tak zbytek
    načtou z pohledu, který vrací jen tabulku, místo opětovného vykreslení celého detailu.
    Bez ``url`` vede na ``request.path`` se zachovanými GET parametry (tabulky vykreslené
    vlastním pohledem).

    :param context: Kontext šablony; čte se z něj ``request`` a ``SOUVISEJICI_RADKY_BEZ_LIMITU``.
    :param radky: Queryset nebo seznam řádků tabulky; řeže se jen pro zobrazení.
    :param klic: Identifikátor tabulky na stránce, shodný s ``data-radky`` u jejího ``tbody``.
    :param url: Cesta pohledu, který vrací jen tuto tabulku; prázdná hodnota znamená ``request.path``.
    :return: Slovník s klíči ``SOUVISEJICI_RADKY_VYSLEDEK_RADKY`` (řádky k vykreslení),
        ``SOUVISEJICI_RADKY_VYSLEDEK_KLIC`` a ``SOUVISEJICI_RADKY_VYSLEDEK_ZBYVAJICI_URL``
        (URL pro načtení zbytku, nebo ``None``, pokud žádný zbytek není).
    """

    def vysledek(vykreslene_radky, zbyvajici_url=None):
        return {
            SOUVISEJICI_RADKY_VYSLEDEK_RADKY: vykreslene_radky,
            SOUVISEJICI_RADKY_VYSLEDEK_KLIC: klic,
            SOUVISEJICI_RADKY_VYSLEDEK_ZBYVAJICI_URL: zbyvajici_url,
        }

    request = context.get("request")
    if radky is None or context.get(SOUVISEJICI_RADKY_BEZ_LIMITU) or request is None:
        return vysledek(radky)
    if request.GET.get(SOUVISEJICI_RADKY_PARAM) == klic:
        return vysledek(radky[SOUVISEJICI_RADKY_LIMIT:])
    prvni = list(radky[: SOUVISEJICI_RADKY_LIMIT + 1])
    if len(prvni) <= SOUVISEJICI_RADKY_LIMIT:
        return vysledek(prvni)
    if url:
        query = QueryDict(mutable=True)
    else:
        url = request.path
        query = request.GET.copy()
    query[SOUVISEJICI_RADKY_PARAM] = klic
    return vysledek(prvni[:SOUVISEJICI_RADKY_LIMIT], url + "?" + query.urlencode())
