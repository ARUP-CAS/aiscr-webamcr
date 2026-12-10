import contextlib
import gettext as gettext_module
import logging
import os
import shutil
import struct
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import polib
from django.conf import settings
from django.utils import translation as django_translation
from django.utils.translation import gettext, trans_real

logger = logging.getLogger(__name__)

# Každý proces si pamatuje metadata převzaté a neúspěšné revize a časy kontrol.
_catalog_state = {"revision_metadata": {}, "failed_revision_metadata": None, "last_check": None, "failed_at": None}
_catalog_lock = threading.Lock()
_UNKNOWN_REVISION = object()
_CATALOG_DEFAULT_CHECK_INTERVAL = 60
_CATALOG_RETRY_COOLDOWN = 300
CATALOG_REVISION_FILENAME = ".amcr-catalog-revision"


class CatalogRevisionPublicationError(OSError):
    """Zveřejnění revize po uložení katalogu selhalo."""


def format_message(message_id, **params) -> str:
    """
    Přeloží zprávu s pojmenovanými zástupnými znaky a dosadí do ní parametry.

    Překlad drží celou větu (``{child}``, ``{field}`` …), takže pořadí slov řídí překladatel,
    ne skládání fragmentů v kódu. Chybí-li překlad (``gettext`` vrátí ID doslova), parametry se
    připojí za ID ve tvaru ``klíč=hodnota``, aby se informace ze zprávy neztratila. Překlad
    s neznámým zástupným znakem se vrátí bez dosazení místo vyvolání výjimky.

    Volající označí ID pomocí ``gettext_noop``, aby ho ``makemessages`` extrahoval.

    :param message_id: Překladové ID zprávy.
    :param params: Hodnoty pro zástupné znaky v přeložené zprávě.
    :return: Přeložená zpráva s dosazenými hodnotami.
    """
    text = str(gettext(message_id))
    if text == message_id:
        return " ".join([message_id] + [f"{key}={value}" for key, value in params.items()])
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):
        return text


def _catalog_paths():
    """
    Vrátí cesty k runtime katalogům ``django.mo`` pro všechny jazyky z ``settings.LANGUAGES``.

    Prochází každou cestu z ``settings.LOCALE_PATHS`` a pro každý jazyk sestaví cestu
    ``<cesta>/<locale>/LC_MESSAGES/django.mo``; existenci souborů neověřuje.

    :return: Seznam absolutních nebo relativních cest tak, jak vyplývají z nastavení.
    """
    return [
        os.path.join(str(locale_path), trans_real.to_locale(language_code), "LC_MESSAGES", "django.mo")
        for locale_path in settings.LOCALE_PATHS
        for language_code, _name in settings.LANGUAGES
    ]


def _catalog_fingerprint():
    """
    Sestaví otisk runtime katalogů z metadat souborů.

    Pro každý katalog uloží ``(st_mtime_ns, st_size, st_ino)``; inode zachytí i atomické
    nahrazení souboru přejmenováním, u kterého by změna času nemusela být rozlišitelná.
    Chybějící nebo nedostupný soubor má v otisku hodnotu ``None``.

    :return: N-tice dvojic ``(cesta, metadata)`` v pořadí podle ``_catalog_paths``.
    """
    fingerprint = []
    for path in _catalog_paths():
        try:
            stat_result = os.stat(path)
        except OSError:
            fingerprint.append((path, None))
            continue
        fingerprint.append((path, (stat_result.st_mtime_ns, stat_result.st_size, stat_result.st_ino)))
    return tuple(fingerprint)


def _catalog_revision_metadata():
    """
    Přečte metadata existujících záznamů revize bez přístupu ke katalogům.

    :return: Slovník cest k revizím a jejich metadat. Starší svazek bez záznamu se vynechá.
    :raises OSError: Chyba při kontrole existujícího záznamu.
    """
    metadata = {}
    for locale_path in settings.LOCALE_PATHS:
        path = Path(locale_path) / CATALOG_REVISION_FILENAME
        try:
            record = os.stat(path)
        except FileNotFoundError:
            continue
        metadata[path] = (record.st_mtime_ns, record.st_ctime_ns, record.st_size, record.st_ino)
    return metadata


def _read_catalog_revision(path):
    """
    Načte identifikátor zveřejněné revize ze záznamu.

    :param path: Cesta k záznamu revize.
    :return: Identifikátor revize.
    :raises OSError: Záznam se nedá přečíst.
    :raises ValueError: Záznam neobsahuje platný identifikátor.
    """
    return UUID(path.read_text(encoding="ascii").strip())


def _read_catalog_revisions(revision_metadata):
    """
    Načte hodnoty revizí pro právě ověřované zveřejnění.

    :param revision_metadata: Mapování cest k existujícím záznamům na jejich metadata.
    :return: Posloupnost identifikátorů záznamů v daném pořadí.
    :raises OSError: Záznam zmizel nebo se nedá přečíst.
    :raises ValueError: Záznam neobsahuje platný identifikátor.
    """
    return tuple(_read_catalog_revision(path) for path in revision_metadata)


def _ordered_language_codes():
    """
    Vrátí kódy jazyků z ``settings.LANGUAGES`` s výchozím jazykem na prvním místě.

    Výchozí jazyk se sestavuje jako první, aby případné záložní katalogy dalších jazyků
    (Django je bere z výchozího jazyka) vznikly už z nově načteného katalogu.

    :return: Seznam kódů jazyků bez duplicit.
    """
    codes = [settings.LANGUAGE_CODE]
    for language_code, _name in settings.LANGUAGES:
        if language_code not in codes:
            codes.append(language_code)
    return codes


def _reload_translation_catalogs(fingerprint, revision_metadata, revisions):
    """
    Znovu načte překladové katalogy procesu metodou „sestavit, pak vyměnit“.

    Před sestavením uloží obě mezipaměti, výchozí katalog a přesný stav aktivního jazyka.
    Sestaví každý jazyk (výchozí jako první) a znovu ověří katalogy i jejich revize. Zjistí-li změnu,
    kandidáta odmítne. Jinak vynuluje výchozí katalog a obnoví aktivaci stejného jazyka nad
    novými objekty. Při chybě včetně dokončení aktivace obnoví celý původní stav a výjimku
    předá volajícímu, který ji zachytí a zapíše varování.

    :param fingerprint: Otisk očekávaných katalogů pořízený před sestavením.
    :param revision_metadata: Metadata záznamů revize pořízená před sestavením.
    :param revisions: Hodnoty záznamů revize načtené před sestavením.
    :return: ``True`` při úspěšném načtení.
    :raises Exception: Chyba sestavení nebo dokončení aktivace; původní stav se obnoví.
    """
    previous_gettext_cache = gettext_module._translations
    previous_django_cache = trans_real._translations
    previous_default = trans_real._default
    missing_active = object()
    active = getattr(trans_real._active, "value", missing_active)
    active_language = getattr(active, "to_language", lambda: None)()

    new_django_cache = {}
    try:
        gettext_module._translations = {}
        trans_real._translations = new_django_cache
        for language_code in _ordered_language_codes():
            trans_real.translation(language_code)
        if _catalog_fingerprint() != fingerprint:
            raise OSError("Translation catalog metadata changed while loading")
        if _catalog_revision_metadata() != revision_metadata or _read_catalog_revisions(revision_metadata) != revisions:
            raise OSError("Translation catalog revision changed while loading")
        trans_real._default = None
        if active_language is not None:
            django_translation.activate(active_language)
        logger.info("core.translation.reload_catalogs.reloaded", extra={"languages": list(new_django_cache)})
    except Exception:
        gettext_module._translations = previous_gettext_cache
        trans_real._translations = previous_django_cache
        trans_real._default = previous_default
        if active is missing_active:
            with contextlib.suppress(AttributeError):
                del trans_real._active.value
        else:
            trans_real._active.value = active
        raise
    return True


def reload_translation_catalogs_if_changed(*, throttle=True):
    """
    Převezme dosud nenačtenou revizi runtime překladových katalogů.

    Před úlohou Celery kontroluje metadata záznamu revize nejvýše jednou za
    ``settings.TRANSLATION_CATALOG_CHECK_INTERVAL`` sekund (``0`` před každou úlohou).
    uWSGI určuje okamžik kontroly při startu workeru a doručení signálu. Hodnota ``None``
    vypne automatické kontroly. Na starším svazku čeká na první zveřejnění revize a do té doby
    ponechá běžné načítání Djangem. Samotné katalogy ověřuje až při pokusu o převzetí revize.

    Při chybě ponechá načtené katalogy a zapíše varování. Stejnou neúspěšnou revizi zkusí
    nejdříve za 300 sekund, další selhání stejného stavu proběhnou bez opakovaného varování.
    Novou revizi zkusí při další způsobilé kontrole.

    :param throttle: Použít časový odstup mezi kontrolami Celery.
    :return: ``True``, pokud se katalogy znovu načetly, jinak ``False``.
    """
    with _catalog_lock:
        revision_metadata = _UNKNOWN_REVISION
        now = None
        try:
            now = time.monotonic()
            failed_at = _catalog_state["failed_at"]
            cooling_down = failed_at is not None and now - failed_at < _CATALOG_RETRY_COOLDOWN
            interval = getattr(settings, "TRANSLATION_CATALOG_CHECK_INTERVAL", _CATALOG_DEFAULT_CHECK_INTERVAL)
            if interval is None:
                return False
            if throttle:
                last_check = _catalog_state["last_check"]
                if last_check is not None and now - last_check < interval:
                    return False
                _catalog_state["last_check"] = now
            revision_metadata = _catalog_revision_metadata()
            adopted = _catalog_state["revision_metadata"]
            if revision_metadata == adopted:
                _catalog_state["failed_revision_metadata"] = None
                _catalog_state["failed_at"] = None
                return False
            repeated_failure = revision_metadata == _catalog_state["failed_revision_metadata"]
            if repeated_failure and cooling_down:
                return False
            if adopted.keys() - revision_metadata.keys():
                raise FileNotFoundError("An adopted translation catalog revision is missing")

            revisions = _read_catalog_revisions(revision_metadata)
            fingerprint = _catalog_fingerprint()
            missing_paths = [path for path, metadata in fingerprint if metadata is None]
            if missing_paths:
                _catalog_state["failed_revision_metadata"] = revision_metadata
                _catalog_state["failed_at"] = now
                if not repeated_failure:
                    logger.warning("core.translation.reload_catalogs.missing", extra={"paths": missing_paths})
                return False
            _reload_translation_catalogs(fingerprint, revision_metadata, revisions)
            _catalog_state["revision_metadata"] = revision_metadata
            _catalog_state["failed_revision_metadata"] = None
            _catalog_state["failed_at"] = None
            return True
        except Exception as error:
            repeated_failure = revision_metadata == _catalog_state["failed_revision_metadata"]
            _catalog_state["failed_revision_metadata"] = revision_metadata
            _catalog_state["failed_at"] = now
            if not repeated_failure:
                with contextlib.suppress(Exception):
                    logger.warning("core.translation.reload_catalogs.failed", extra={"error": repr(error)})
            return False


def _reload_translation_catalogs_in_uwsgi(signal_number=None):
    """
    Ověří revizi při startu workeru uWSGI nebo po doručení signálu.

    :param signal_number: Číslo interního signálu uWSGI, při startu workeru se nepředává.
    """
    reload_translation_catalogs_if_changed(throttle=False)


def connect_uwsgi_catalog_reload():
    """
    Připojí kontrolu revize k životnímu cyklu webových workerů uWSGI.

    Master sleduje adresáře s revizemi a předá oznámení všem workerům. Sledování adresáře
    zachytí i atomické nahrazení záznamu. Nový worker zkontroluje revizi po forku. Časovač
    zajistí kontrolu i při zmeškaném oznámení a další pokus po chybě načtení.
    """
    interval = getattr(settings, "TRANSLATION_CATALOG_CHECK_INTERVAL", _CATALOG_DEFAULT_CHECK_INTERVAL)
    if interval is None:
        return
    try:
        import uwsgi
    except ImportError:
        return
    if not uwsgi.masterpid():
        return

    from uwsgidecorators import get_free_signal, postfork

    signal_number = get_free_signal()
    uwsgi.register_signal(signal_number, "workers", _reload_translation_catalogs_in_uwsgi)
    for locale_path in settings.LOCALE_PATHS:
        uwsgi.add_file_monitor(signal_number, str(locale_path))
    uwsgi.add_timer(signal_number, interval or _CATALOG_DEFAULT_CHECK_INTERVAL)
    postfork(_reload_translation_catalogs_in_uwsgi)


def reload_translation_catalogs_on_task_prerun(sender=None, **kwargs):
    """
    Přijímač signálu Celery ``task_prerun`` ověří revizi katalogů před spuštěním úlohy.

    Díky tomu úlohy (např. notifikační e-maily) překládají podle aktuálních katalogů
    i ve workeru, který katalogy načetl před nasazením nebo před úpravou na serveru.
    Pomocná funkce zachytí chyby kontroly i aktivace a zachová původní překlady.
    Celery navíc zachytává výjimky přijímačů signálů; samotná výjimka přijímače
    proto automaticky neoznačuje úlohu jako neúspěšnou.

    :param sender: Úloha, která se spouští (signál ji předává, kontrola ji nepoužívá).
    :param kwargs: Další argumenty signálu ``task_prerun`` (``task_id``, ``task``, ``args`` …).
    """
    reload_translation_catalogs_if_changed()


def _prepare_temporary_file(target_path, write_content, mode_source=None):
    """
    Připraví obsah pro pozdější atomickou náhradu souboru ``target_path``.

    Funkce ``write_content`` zapíše obsah do dočasného souboru ve stejném adresáři jako cíl
    (jen tak je následné přejmenování atomické). Dočasný soubor převezme práva souboru
    ``mode_source`` (výchozí je cílový soubor); když neexistuje, dostane ``0o644``. Při chybě
    se dočasný soubor smaže a výjimka se předá dál.

    :param target_path: Cesta k souboru, který se má později nahradit.
    :param write_content: Funkce, která dostane cestu dočasného souboru a zapíše do něj obsah.
    :param mode_source: Soubor, jehož práva dočasný soubor převezme; ``None`` = cílový soubor.
    :return: Cesta k připravenému dočasnému souboru.
    """
    directory = os.path.dirname(os.path.abspath(target_path))
    file_descriptor, temp_path = tempfile.mkstemp(
        dir=directory, prefix=f".{os.path.basename(target_path)}.", suffix=".tmp"
    )
    os.close(file_descriptor)
    try:
        write_content(temp_path)
        mode_source = mode_source or target_path
        if os.path.exists(mode_source):
            shutil.copymode(mode_source, temp_path)
        else:
            os.chmod(temp_path, 0o644)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_path)
        raise
    return temp_path


def current_catalog_revision(locale_root):
    """
    Zjistí revizi pro porovnání před uložením katalogu v Rosettě a po něm.

    :param locale_root: Kořen runtime katalogů na sdíleném svazku.
    :return: Identifikátor revize nebo ``None``, pokud se revizi nepodaří zjistit.
    """
    try:
        return _read_catalog_revision(Path(locale_root) / CATALOG_REVISION_FILENAME)
    except (OSError, ValueError):
        return None


def compiled_catalog_content(po_file_path):
    """
    Vrátí skutečné překlady z binárního katalogu pro porovnání před uložením a po něm.

    Gettext načte i kontexty a množná čísla. Jeho záznam s prázdným klíčem obsahuje záhlaví
    jako autora nebo datum uložení. Pro porovnání ze záhlaví stačí pravidlo pro množná čísla.

    :param po_file_path: Cesta ke zdrojovému katalogu vybranému v Rosettě.
    :return: Dvojice mapy překladů a pravidla pro množná čísla, nebo ``None`` u nečitelného katalogu.
    """
    try:
        with Path(po_file_path).with_suffix(".mo").open("rb") as source:
            catalog = gettext_module.GNUTranslations(source)
    except (OSError, ValueError, LookupError, struct.error):
        return None

    catalog._catalog.pop("", None)
    return catalog._catalog, catalog.info().get("plural-forms")


def publish_catalog_revision(locale_root):
    """
    Zveřejní novou revizi úspěšně zapsaných runtime katalogů.

    Jedinečnou hodnotu připraví ve stejném adresáři a zveřejní atomickým přejmenováním.
    Pokud přejmenování selže, zůstane čitelný původní záznam revize a dočasný soubor se uklidí.

    :param locale_root: Kořen runtime katalogů na sdíleném svazku.
    :raises OSError: Chyba přípravy nebo nahrazení záznamu revize.
    """
    revision_path = Path(locale_root) / CATALOG_REVISION_FILENAME
    revision = uuid4().hex + "\n"
    temporary_path = _prepare_temporary_file(
        revision_path, lambda path: Path(path).write_text(revision, encoding="ascii", newline="\n")
    )
    try:
        os.replace(temporary_path, revision_path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary_path)
        raise


def import_translation_catalog(po_file_path, uploaded_file):
    """
    Nahradí runtime katalog nahraným souborem a zkompiluje k němu ``.mo``.

    Import probíhá ve dvou fázích. Při přípravě se v adresáři katalogu vytvoří tři dočasné
    soubory: nahraný soubor (zapsaný jen jednou a z tohoto souboru načtený knihovnou
    ``polib``), ``.mo`` zkompilovaný z něj a kopie stávajícího ``.po`` pro zálohu. Selže-li
    cokoli z toho (včetně souboru, který ``polib`` nedokáže načíst), dočasné soubory se smažou
    a katalog ani seznam záloh se nezmění. Teprve když je vše připravené, přejmenují se
    dočasné soubory bezprostředně po sobě na zálohu ``<název>_backup_<ddmmYYYYHHMMSSffffff>.po``
    (název rozpozná seznam záloh), na ``.po`` a na sousední ``.mo``. Po náhradě souborů zveřejní
    revizi v kořeni runtime katalogů. Běžící procesy změnu převezmou při další způsobilé kontrole. Časové razítko
    zálohy má rozlišení mikrosekund, takže dva importy v téže sekundě vytvoří dvě zálohy;
    záloha se stejným názvem by se přepsala jen při importech v téže mikrosekundě.

    Každé přejmenování je atomické samostatně; nejde o transakci nad dvojicí katalogů.
    Selže-li náhrada ``.po``, publikovaná záloha zůstane. Selže-li následná náhrada ``.mo``,
    zůstane nové ``.po``, původní ``.mo`` a záloha původního ``.po``. Při chybě zveřejnění revize
    zůstanou už nahrazené katalogy na disku. Při zachycené chybě se zbývající dočasné soubory smažou.
    Obnova po ukončení procesu není zaručena.

    :param po_file_path: Cesta ke katalogu ``<kořen>/<jazyk>/LC_MESSAGES/django.po``.
    :param uploaded_file: Nahraný soubor (``UploadedFile``), jehož obsah se zapíše do ``.po``.
    :return: Cesta k vytvořené záloze ``.po``.
    :raises CatalogRevisionPublicationError: Chyba zveřejnění revize po náhradě obou souborů.
    :raises Exception: Chyba načtení nahraného souboru, kompilace ``.mo`` nebo zápisu na disk;
        katalog zůstane beze změny, pokud chyba nastala před přejmenováním.
    """
    path = Path(po_file_path)
    mo_path = path.with_suffix(".mo")
    backup_path = path.with_name(f"{path.stem}_backup_{datetime.now().strftime('%d%m%Y%H%M%S%f')}{path.suffix}")

    def write_uploaded_po(temp_path):
        """
        Zapíše obsah nahraného souboru do dočasného souboru.

        :param temp_path: Cesta k dočasnému souboru.
        """
        with open(temp_path, "wb") as destination:
            for chunk in uploaded_file.chunks():
                destination.write(chunk)

    def copy_current_po(temp_path):
        """
        Zkopíruje stávající ``.po`` a nastaví čas zálohy na okamžik jejího vytvoření.

        :param temp_path: Cesta k dočasnému souboru.
        """
        shutil.copy2(path, temp_path)
        os.utime(temp_path, None)

    prepared = []
    try:
        po_temp = _prepare_temporary_file(str(path), write_uploaded_po)
        prepared.append(po_temp)
        po_file = polib.pofile(po_temp)
        mo_temp = _prepare_temporary_file(str(mo_path), po_file.save_as_mofile)
        prepared.append(mo_temp)
        backup_temp = _prepare_temporary_file(str(backup_path), copy_current_po, mode_source=str(path))
        prepared.append(backup_temp)
        for temp_path, target in ((backup_temp, backup_path), (po_temp, path), (mo_temp, mo_path)):
            os.replace(temp_path, target)
            prepared.remove(temp_path)
    finally:
        for temp_path in prepared:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)
    try:
        publish_catalog_revision(path.parents[2])
    except OSError as error:
        raise CatalogRevisionPublicationError(str(error)) from error
    return str(backup_path)


def connect_translation_catalog_signals():
    """
    Připojí kontrolu revize runtime katalogů na signál Celery ``task_prerun``.

    Volá se z ``CoreConfig.ready()``; díky ``dispatch_uid`` je opakované volání bez účinku.
    """
    from celery.signals import task_prerun

    task_prerun.connect(
        reload_translation_catalogs_on_task_prerun,
        weak=False,
        dispatch_uid="core.translation.reload_translation_catalogs_on_task_prerun",
    )
