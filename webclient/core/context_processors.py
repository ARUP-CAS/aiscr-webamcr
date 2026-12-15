import logging
import re
from datetime import datetime

from core.constants import (
    PROJEKT_STAV_ARCHIVOVANY,
    PROJEKT_STAV_NAVRZEN_KE_ZRUSENI,
    PROJEKT_STAV_OZNAMENY,
    PROJEKT_STAV_PRIHLASENY,
    PROJEKT_STAV_UKONCENY_V_TERENU,
    PROJEKT_STAV_UZAVRENY,
    PROJEKT_STAV_ZAHAJENY_V_TERENU,
    PROJEKT_STAV_ZAPSANY,
    PROJEKT_STAV_ZRUSENY,
    ROLE_ADMIN_ID,
)
from core.utils import get_set_maintenance_in_cache, get_timezone, is_maintenance_in_progress
from django.conf import settings
from django.core.cache import cache
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django_auto_logout.utils import now, seconds_until_idle_time_end, seconds_until_session_end

logger = logging.getLogger(__name__)

APP_REPOSITORY_URL = "https://github.com/ARUP-CAS/aiscr-webamcr"
# Tvar tagu vydání bez úvodního ``v``; drží se v souladu se vzorem tagu v ``.github/workflows/new-version.yml``.
RELEASE_VERSION_PATTERN = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?")
# Hash commitu samotný (lokální sestavení, ``scripts/build_prod_image.sh``) nebo za posledním ``_``
# (sestavení přes ``scripts/dev_deploy.sh``, případně s příponou ``_with_uncommitted``).
COMMIT_VERSION_PATTERN = re.compile(r"(?:^|_)([0-9a-f]{7,40})(?:_with_uncommitted)?$")


def constants_import(request):
    """
    Automatický import stavov projektú do kontextu všech template.

    :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

        :return: Vrací proměnná ``constants_dict``.
    """
    constants_dict = {
        "PROJEKT_STAV_OZNAMENY": PROJEKT_STAV_OZNAMENY,
        "PROJEKT_STAV_ZAPSANY": PROJEKT_STAV_ZAPSANY,
        "PROJEKT_STAV_PRIHLASENY": PROJEKT_STAV_PRIHLASENY,
        "PROJEKT_STAV_ZAHAJENY_V_TERENU": PROJEKT_STAV_ZAHAJENY_V_TERENU,
        "PROJEKT_STAV_UKONCENY_V_TERENU": PROJEKT_STAV_UKONCENY_V_TERENU,
        "PROJEKT_STAV_UZAVRENY": PROJEKT_STAV_UZAVRENY,
        "PROJEKT_STAV_ARCHIVOVANY": PROJEKT_STAV_ARCHIVOVANY,
        "PROJEKT_STAV_NAVRZEN_KE_ZRUSENI": PROJEKT_STAV_NAVRZEN_KE_ZRUSENI,
        "PROJEKT_STAV_ZRUSENY": PROJEKT_STAV_ZRUSENY,
    }

    return constants_dict


def digi_links_from_settings(request):
    """
    Automatický import linkov na digitálni archiv zo settings do kontextov všech template.

    :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

        :return: Vrací výsledek volání ``getattr()``.
    """
    return getattr(settings, "DIGI_LINKS")


def app_version_url(version):
    """
    Vrátí odkaz na zdroj verze nasazené aplikace.

    Verze ve tvaru vydání (``X.Y.Z`` s volitelnou příponou) odkazuje na tag vydání ``v<verze>`` na GitHubu.
    Verze, která je hashem commitu nebo jím za posledním ``_`` končí (volitelně s příponou
    ``_with_uncommitted``), odkazuje na tento commit. Jiná verze odkaz nemá.

    :param version: Verze nasazeného obrazu bez okolních mezer; prázdný řetězec znamená neznámou verzi.

        :return: URL tagu vydání nebo commitu v repozitáři aplikace, ``None`` pro prázdnou verzi a verzi jiného tvaru.
    """
    if not version:
        return None
    if RELEASE_VERSION_PATTERN.fullmatch(version):
        return f"{APP_REPOSITORY_URL}/releases/tag/v{version}"
    match = COMMIT_VERSION_PATTERN.search(version)
    if match:
        return f"{APP_REPOSITORY_URL}/commit/{match.group(1)}"
    return None


def app_version(request):
    """
    Předá šablonám verzi nasazené aplikace ze settings ``APP_VERSION`` a odkaz na její zdroj pro patičku.

    :param request: HTTP požadavek; není přímo využit, ale Django jej předává každému context processoru.

        :return: Slovník s klíčem ``app_version`` (prázdný řetězec, když verze není známá) a ``app_version_url``
            (výsledek :func:`app_version_url`).
    """
    version = (getattr(settings, "APP_VERSION", "") or "").strip()
    return {"app_version": version, "app_version_url": app_version_url(version)}


def logout_next_url(request):
    """
    Vrátí do kontextu šablony aktuální cestu požadavku pro použití jako ``next`` parametr po odhlášení.

    :param request: HTTP požadavek, z jehož atributu ``path`` se čte aktuální URL.

        :return: Vrací slovník.
    """
    logger.debug(f"request path: {request.path}")
    return {"logout_next_url": request.path}


# Pro funkci automatického odhlášení přesměruje ihned.
def auto_logout_client(request):
    """
    Automatický výpočet a import kontextu potrebného pro správně zobrzazení automatického logoutu na všech stránkach.

    :param request: Parametr ``request`` se předává do volání ``str()``, ``seconds_until_session_end()``, pracuje se s atributy ``user``, ovlivňuje větvení podmínek.

        :return: Vrací hodnotu podle větve zpracování, typicky: slovník, proměnná ``ctx``.
    """
    user = getattr(request, "user", None)
    # Bez ``request.user`` (chybové stránky z middleware před autentizací, např. DisallowedHost) se chová jako anonym.
    if user is None or user.is_anonymous:
        return {}

    options = getattr(settings, "AUTO_LOGOUT")
    if not options:
        return {}

    ctx = {}
    current_time = now()

    ctx["maintenance_logout_text"] = mark_safe("0")
    maintenance_logout = False
    maintenance = get_set_maintenance_in_cache()
    if maintenance:
        if not is_maintenance_in_progress():
            time_difference = int(
                (
                    get_timezone().localize(datetime.combine(maintenance.datum_odstavky, maintenance.cas_odstavky))
                    - datetime.now(get_timezone())
                ).total_seconds()
            )
        else:
            user_time_cache = str(request.user.id) + "user_time"
            if cache.get(user_time_cache):
                user_datetime = cache.get(user_time_cache)
                time_difference = options["MAINTENANCE_LOGOUT_TIME"] - int(
                    (datetime.now(get_timezone()) - user_datetime).total_seconds()
                )
                if time_difference < 0:
                    time_difference = 0
            else:
                time_difference = options["MAINTENANCE_LOGOUT_TIME"]
                cache.set(user_time_cache, datetime.now(get_timezone()), options["IDLE_TIME"])
            logger.debug(time_difference)
        if time_difference < (options["IDLE_TIME"] + 1):
            maintenance_logout = True

    if "SESSION_TIME" in options:
        ctx["seconds_until_session_end"] = seconds_until_session_end(request, options["SESSION_TIME"], current_time)
    if not maintenance_logout:
        if "IDLE_TIME" in options:
            ctx["seconds_until_idle_end"] = seconds_until_idle_time_end(request, options["IDLE_TIME"], current_time)
        if "IDLE_WARNING_TIME" in options:
            ctx["IDLE_WARNING_TIME"] = mark_safe(options["IDLE_WARNING_TIME"])

        if options.get("REDIRECT_TO_LOGIN_IMMEDIATELY"):
            ctx["redirect_to_login_immediately"] = "logoutFunction"
            ctx["extra_param"] = mark_safe({"logout_type": "autologout"})
        else:
            ctx["redirect_to_login_immediately"] = "showTimeToExpire"
            ctx["extra_param"] = mark_safe(_("core.context_processors.autologout.expired.text"))
        ctx["logout_warning_text"] = mark_safe("AUTOLOGOUT_EXPIRATION_WARNING")
    else:
        logger.debug("core.context_processors.auto_logout_client_maintenance_logout")
        ctx["seconds_until_idle_end"] = time_difference
        ctx["redirect_to_login_immediately"] = "logoutFunction"
        ctx["extra_param"] = mark_safe({"logout_type": "maintenance"})
        user_cache = str(request.user.id) + "logout_warning"
        if cache.get(user_cache, True) and time_difference < (options["MAINTENANCE_LOGOUT_TIME"] + 5):
            cache.set(user_cache, False, options["IDLE_TIME"])
            ctx["IDLE_WARNING_TIME"] = ctx["seconds_until_idle_end"] - 5
            ctx["logout_warning_text"] = mark_safe("MAINTENANCE_LOGOUT_WARNING")
        ctx["maintenance"] = mark_safe("true")

    return ctx


def main_shows(request):
    """
    Připraví do kontextu šablony příznaky viditelnosti hlavních sekcí aplikace podle role přihlášeného uživatele.

    :param request: HTTP požadavek, z jehož atributu ``user`` se čte přihlášený uživatel a jeho role.

        :return: Vrací proměnná ``main_show``.
    """
    main_show = {}
    main_show["show_dark_mode"] = getattr(settings, "SHOW_DARK_MODE", True)
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        if request.user.hlavni_role.id == ROLE_ADMIN_ID:
            main_show["show_administrace"] = True
        if request.user.is_archiver_or_more:
            main_show["show_projekt_schvalit"] = True
            main_show["show_projekt_archivovat"] = True
            main_show["show_projekt_zrusit"] = True
            main_show["show_samakce_archivovat"] = True
            main_show["show_lokalita_archivovat"] = True
            main_show["show_knihovna_archivovat"] = True
            main_show["show_dokumenty_archivovat"] = True
            main_show["show_pas_archivovat"] = True
            main_show["show_ez_archivovat"] = True
            main_show["show_dokumenty_zapsat"] = True
        if request.user.is_archeolog_or_more:
            main_show["show_pas_nase"] = True
            main_show["show_pas_potvrdit"] = True
            main_show["show_projekt"] = True
    return main_show
