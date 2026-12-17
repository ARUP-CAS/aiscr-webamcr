"""
Django management příkaz ``aktualizuj_ruian_shp``.

Spouští plnou synchronizaci heslářů RÚIAN ze **dvojice** lokálních souborů:

* **SHP** ``1.zip`` (státní polygony krajů/okresů/KÚ, ~241 MB) –
  https://services.cuzk.gov.cz/shp/stat/epsg-5514/1.zip
* **VFR** ``YYYYMMDD_ST_UZSZ.xml.zip`` (autoritativní definiční body, ~4.5 MB) –
  https://services.cuzk.gov.cz/vfr/<RRRRMM>/<RRRRMMDD>_ST_UZSZ.xml.zip nebo
  https://vdp.cuzk.gov.cz/vdp/ruian/vymennyformat?crKopie=on&casovyRozsah=U&upStatAzZsj=on&uzemniPrvky=ST&dsZakladni=on&datovaSada=Z&vyZakladni=on&vyber=vyZakladni&kodOrp=&search=

Operátor stáhne oba soubory (typicky ručně přes ``wget``) do
``/vol/data-migrace/`` a předá cesty argumenty ``--shp`` a ``--uzsz``.

Syncer (:func:`heslar.ruian_sync.syncer.sync_full`) je sdílený.
Pro běžný plný sync je preferován tento command (jen 2 soubory ~245 MB
namísto tisíců souborů v alternativních zdrojích).

Pro denní inkrementální změny používej :func:`cron.tasks.sync_ruian_changes`
s VFR variantou ``ZKSH`` – beze změny, není dotčeno.

Kotva ``--valid-to`` (poslední den, jehož změny data obsahují) se určuje
**podle obsahu SHP** – viz :mod:`heslar.ruian_sync.kotva_shp`. Příkaz stáhne
několik posledních denních změnových souborů a najde poslední den, jehož
změny hranic SHP obsahuje. Čas vygenerování archivu na to nestačí.

Příklady použití (``RRRR-MM-DD`` je kotva; její následující den musí být
v retenci změnových souborů ČÚZK, tj. nanejvýš 92 dní starý)::

    # kotva se určí podle obsahu 1.zip
    python manage.py aktualizuj_ruian_shp \\
        --shp /vol/data-migrace/1.zip \\
        --uzsz /vol/data-migrace/20260228_ST_UZSZ.xml.zip

    # ručně zadaná kotva se ověří proti obsahu (smí být jen stejná nebo dřívější)
    python manage.py aktualizuj_ruian_shp \\
        --shp /vol/data-migrace/1.zip \\
        --uzsz /vol/data-migrace/20260228_ST_UZSZ.xml.zip \\
        --valid-to RRRR-MM-DD

    # rozbalený adresář: ověření začíná od dneška a sahá 21 dní zpět, starší
    # data ověřit nejde – kotva jen ručně a na odpovědnost operátora
    python manage.py aktualizuj_ruian_shp \\
        --shp /home/admin/ARUP/Katastry/ \\
        --uzsz /vol/data-migrace/20260228_ST_UZSZ.xml.zip \\
        --valid-to RRRR-MM-DD --bez-overeni-obsahu

    # 1.zip bez ověření obsahu (ČÚZK nedostupné) – na rozdíl od adresáře se
    # pořád odmítne kotva pozdější než den vygenerování archivu
    python manage.py aktualizuj_ruian_shp --shp ... --uzsz ... \\
        --valid-to RRRR-MM-DD --bez-overeni-obsahu
"""

import logging
import tempfile
import traceback
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.translation import gettext as _
from heslar.models import RuianSyncRun
from heslar.ruian_sync import ShpUzszSource
from heslar.ruian_sync import syncer as ruian_syncer
from heslar.ruian_sync.kotva_shp import OKNO_OVERENI_DNU, urci_kotvu
from heslar.ruian_sync.shp_importer import NAZVY_VRSTEV
from heslar.ruian_sync.souhrn_varovani import SberVarovani
from heslar.ruian_sync.vfr_download import RUIAN_RETENCE_ZDROJE_DNU, download_change_file, kotva_mimo_retenci
from heslar.ruian_sync.vfr_parser import parse_changes
from heslar.ruian_sync.zamek import ruian_sync_lock

logger = logging.getLogger(__name__)


def _popis_mimo_retenci(valid_to: date) -> str:
    """
    Vysvětlí operátorovi, proč kotva mimo retenci změnových souborů nestačí.

    :param valid_to: Odmítnutá kotva.
    :return: Věta pro chybovou hlášku.
    """
    prvni_den = valid_to + timedelta(days=1)
    return (
        f"Denní sync by navázal změnovým souborem z {prvni_den.isoformat()}, který je starý "
        f"{(_dnes() - prvni_den).days} dnů – mimo retenci ČÚZK ({RUIAN_RETENCE_ZDROJE_DNU} dnů). "
        f"Soubor už na serveru není, kotva by se nikdy neposunula."
    )


def _dnes() -> date:
    """
    Vrátí dnešní datum; samostatně kvůli nahrazení v testech.

    :return: Dnešní datum podle místního času serveru.
    """
    return datetime.now().date()


def _udalosti_a_smaz(cesta: Path):
    """
    Projde události změnového souboru a soubor pak smaže.

    Události jdou z parseru proudem (``iterparse``), nic se nehromadí v paměti;
    smazáním po průchodu drží ověření kotvy na disku vždy jen jeden soubor.

    :param cesta: Stažený změnový soubor v dočasném adresáři.
    :return: Generátor událostí :func:`~heslar.ruian_sync.vfr_parser.parse_changes`.
    """
    try:
        yield from parse_changes(cesta)
    finally:
        cesta.unlink(missing_ok=True)


#: Po kolika dnech odstupu ÚZSZ od ``--valid-to`` se upozorní. ÚZSZ vychází
#: řidčeji než se aktualizuje SHP, takže odstup je normální; teprve delší
#: prodleva znamená, že katastrům vzniklým mezitím budou chybět definiční body
#: a dopočítají se z centroidu hranice (viz ``ShpUzszSource._load_katastry``).
_MAX_ODSTUP_UZSZ_DNU = 60


class Command(BaseCommand):
    """
    Django management příkaz pro plný sync heslářů RÚIAN ze SHP + UZSZ.

    Příkaz otevře předané SHP a UZSZ soubory přes :class:`ShpUzszSource`,
    založí ``RuianSyncRun(mode=full, source="shp_uzsz")`` ve stavu
    ``running`` a deleguje aplikaci dat na sdílený
    :func:`heslar.ruian_sync.syncer.sync_full`. Při úspěchu nastaví
    ``status="success"``, při výjimce uloží traceback do ``error``
    a vrátí exit code 1.

    Cesta k UZSZ se uloží do ``RuianSyncRun.note`` (pole ``source_path``
    nese SHP cestu, protože je primárním nositelem polygonů).
    """

    help = _("heslar.management.commands.aktualizuj_ruian_shp.Command.help")

    def add_arguments(self, parser):
        """
        Registruje argumenty příkazu.

        :param parser: Argumentový parser pro přidání parametrů.
        """
        parser.add_argument(
            "--shp",
            type=str,
            required=True,
            help=_("heslar.management.commands.aktualizuj_ruian_shp.Command.add_arguments.shp_help"),
        )
        parser.add_argument(
            "--uzsz",
            type=str,
            required=True,
            help=_("heslar.management.commands.aktualizuj_ruian_shp.Command.add_arguments.uzsz_help"),
        )
        parser.add_argument(
            "--valid-to",
            type=str,
            required=False,
            help=_("heslar.management.commands.aktualizuj_ruian_shp.Command.add_arguments.valid_to_help"),
        )
        parser.add_argument(
            "--bez-overeni-obsahu",
            action="store_true",
            help=_("heslar.management.commands.aktualizuj_ruian_shp.Command.add_arguments.bez_overeni_obsahu_help"),
        )

    def handle(self, *args, **options):
        """
        Vykoná plnou synchronizaci heslářů RÚIAN ze SHP + UZSZ.

        Kotva se určí podle obsahu SHP (:meth:`_urci_kotvu_podle_obsahu`);
        zadaná ``--valid-to`` se proti ní ověří. S ``--bez-overeni-obsahu`` se
        obsah neověřuje a ``--valid-to`` je povinné.

        :param args: Standardní pozicovaný argument managementu.
        :param options: Slovník s argumenty (``shp``, ``uzsz``, ``valid_to``,
            ``bez_overeni_obsahu``).

        :raises CommandError: Pokud některá vstupní cesta neexistuje,
            ``--valid-to`` má neplatný formát, je pozdější než stav SHP nebo
            chybí u ``--bez-overeni-obsahu``, nebo když kotvu nejde podle
            obsahu určit.
        """
        shp_path = Path(options["shp"])
        uzsz_path = Path(options["uzsz"])
        if not shp_path.exists():
            raise CommandError(f"SHP cesta neexistuje: {shp_path}")
        if not uzsz_path.exists():
            raise CommandError(f"UZSZ cesta neexistuje: {uzsz_path}")

        zadana = self._parsuj_valid_to(options.get("valid_to"))
        bez_overeni = bool(options.get("bez_overeni_obsahu"))
        if bez_overeni and zadana is None:
            raise CommandError(
                "--bez-overeni-obsahu vyžaduje --valid-to: bez ověření obsahu SHP kotvu nic jiného neurčí."
            )
        source = ShpUzszSource(shp_path=shp_path, uzsz_path=uzsz_path)

        # Tentýž advisory lock jako plánovaný denní sync, a bere se dřív, než
        # vznikne audit záznam – odmítnutý pokus nemá co zakládat běh. Bez
        # zámku by cron spuštěný během hodiny trvajícího plného synchu zapsal
        # svou deltu, měl novější ``started_at``, stal se ``last_successful()``
        # – a plný sync by pak přes něj uložil svůj starší snapshot. Změny
        # toho dne by zmizely, aniž by to cokoli ohlásilo. Pod zámkem běží
        # i určení kotvy: čte vrstvy SHP, které se rozbalují do sdíleného
        # adresáře vedle archivu, a dva souběžné příkazy by si je přepisovaly.
        with ruian_sync_lock() as ziskan_zamek:
            if not ziskan_zamek:
                raise CommandError(
                    "Zámek synchronizace RÚIAN drží jiný proces (denní sync RÚIAN, "
                    "anonymizace_dat nebo jiný plný sync). Počkejte na jeho dokončení, nebo zastavte běžící úlohu. "
                    "Souběh plného synchu a denní delty by nenávratně zahodil změny zpracované mezitím."
                )
            if zadana is not None:
                # Zadaná hodnota se zkontroluje dřív, než se cokoli stáhne:
                # budoucí datum nebo kotvu mimo retenci odmítne sama, bez ČÚZK.
                self._zkontroluj_valid_to(shp_path, uzsz_path, zadana, s_uzsz=False)
            valid_to = self._urci_valid_to(source, shp_path, zadana, bez_overeni)

            logger.debug(
                "heslar.management.commands.aktualizuj_ruian_shp.handle.start",
                extra={
                    "file": str(shp_path),
                    "uzsz": str(uzsz_path),
                    "valid_to": valid_to.isoformat(),
                },
            )

            self._zkontroluj_valid_to(shp_path, uzsz_path, valid_to)
            self._proved_sync(source, shp_path, uzsz_path, valid_to)

    @staticmethod
    def _datum_snapshotu(uzsz_path):
        """
        Vyčte datum snapshotu z názvu souboru ``YYYYMMDD_ST_UZSZ.xml.zip``.

        :param uzsz_path: Cesta k souboru ÚZSZ.
        :return: :class:`datetime.date` z názvu, nebo ``None`` když název
            očekávaný tvar nemá (např. ručně přejmenovaný soubor).
        """
        zaklad = uzsz_path.name.split("_", 1)[0]
        if len(zaklad) != 8 or not zaklad.isdigit():
            return None
        try:
            return datetime.strptime(zaklad, "%Y%m%d").date()
        except ValueError:
            return None

    @staticmethod
    def _datum_vygenerovani_shp(shp_path) -> Optional[date]:
        """
        Zjistí den, kdy ČÚZK vygeneroval SHP archiv, z časů souborů v ZIP.

        ``1.zip`` má stálou URL a nedatovaný název, ale soubory vrstev uvnitř
        nesou čas vygenerování (např. ``1/OKRESY_P.shp`` 2026-11-10 20:27).
        Bere se **nejstarší** čas souboru vrstvy ``.shp``, tedy začátek
        generování – nejopatrnější odhad stavu dat.

        U rozbaleného adresáře se datum nezjišťuje: časy souborů tam určuje
        rozbalení, ne ČÚZK. Totéž platí pro archiv, který někdo přebalil –
        nese časy přebalení a kontrola je pak volnější, než by měla být.
        Časy v ZIP jsou místní bez časové zóny; ČÚZK generuje archiv večer
        (kolem 20:30), takže posun o pár hodin den nezmění.

        :param shp_path: Cesta k ``1.zip`` nebo k adresáři s vrstvami.
        :return: Den vygenerování, nebo ``None``, když ho nejde zjistit
            (adresář, poškozený archiv, archiv bez vrstev ``.shp``).
        """
        if not zipfile.is_zipfile(str(shp_path)):
            return None
        try:
            with zipfile.ZipFile(str(shp_path)) as zf:
                casy = [i.date_time for i in zf.infolist() if i.filename.lower().endswith(".shp")]
        except (OSError, zipfile.BadZipFile):
            return None
        if not casy:
            return None
        rok, mesic, den = min(casy)[:3]
        try:
            return date(rok, mesic, den)
        except ValueError:
            return None

    @staticmethod
    def _parsuj_valid_to(zadane: Optional[str]) -> Optional[date]:
        """
        Převede hodnotu ``--valid-to`` na datum.

        :param zadane: Hodnota ``--valid-to`` (``YYYY-MM-DD``), nebo ``None``.
        :return: Datum, nebo ``None``, když hodnota nebyla zadána.
        :raises CommandError: Když má hodnota neplatný formát. Prázdný řetězec
            (např. nenastavená proměnná shellu) je chyba formátu, ne pokyn
            kotvu určit.
        """
        if zadane is None:
            return None
        try:
            return datetime.strptime(zadane, "%Y-%m-%d").date()
        except ValueError as exc:
            raise CommandError(f"Neplatný formát --valid-to (očekáván YYYY-MM-DD): {exc}")

    def _urci_valid_to(self, source, shp_path, zadana: Optional[date], bez_overeni: bool) -> date:
        """
        Určí kotvu: podle obsahu SHP, nebo bez ověření ze zadané hodnoty.

        :param source: Zdroj :class:`~heslar.ruian_sync.ShpUzszSource`.
        :param shp_path: Cesta k ``1.zip`` nebo k adresáři s vrstvami.
        :param zadana: Kotva z ``--valid-to``, nebo ``None``.
        :param bez_overeni: Zda byl zadán ``--bez-overeni-obsahu`` (pak je
            ``zadana`` povinná, ověřuje ``handle``).
        :return: Datum kotvy.
        :raises CommandError: Viz :meth:`_urci_kotvu_podle_obsahu`
            a :meth:`_vyber_kotvu`.
        """
        if bez_overeni and zadana is not None:
            self.stdout.write(
                self.style.WARNING(
                    f"  Obsah SHP se neověřuje, kotva {zadana.isoformat()} je na odpovědnost operátora. Pozdější "
                    f"kotva, než jaký stav SHP opravdu obsahuje, denní sync přeskočí o změny mezi nimi."
                )
            )
            return zadana
        datum_shp = self._datum_vygenerovani_shp(shp_path)
        return self._vyber_kotvu(zadana, self._urci_kotvu_podle_obsahu(source, datum_shp))

    def _urci_kotvu_podle_obsahu(self, source, datum_shp: Optional[date]) -> date:
        """
        Najde poslední den, jehož změny krajů, okresů a katastrů SHP obsahuje.

        Stáhne denní změnové soubory od ``datum_shp`` (u adresáře, kde datum
        nejde zjistit, od dneška) zpět, nejvýš
        :data:`~heslar.ruian_sync.kotva_shp.OKNO_OVERENI_DNU` dní, do dočasného
        adresáře – každý se po zpracování hned smaže – a porovná je se SHP (:func:`~heslar.ruian_sync.kotva_shp.urci_kotvu`).
        Přehled prohlédnutých dní vypíše.

        :param source: Zdroj :class:`~heslar.ruian_sync.ShpUzszSource` se stavem prvků v SHP.
        :param datum_shp: Den vygenerování archivu, nebo ``None``.
        :return: Poslední den, jehož změny SHP obsahuje.
        :raises CommandError: Když stažení změnového souboru selže, nebo když
            SHP neobsahuje změny žádného dne v okně.
        """
        dnes = _dnes()
        posledni_den = min(datum_shp, dnes) if datum_shp else dnes
        self.stdout.write(
            f"  Ověřuji stav SHP podle denních změnových souborů od {posledni_den.isoformat()} zpět "
            f"(nejvýš {OKNO_OVERENI_DNU} dní)..."
        )
        with tempfile.TemporaryDirectory(prefix="ruian_kotva_") as adresar:

            def nacti_den(den):
                try:
                    cesta = download_change_file(den, Path(adresar))
                except Exception as exc:  # noqa: BLE001 — síťová i jiná chyba stahování
                    raise CommandError(
                        f"Stažení změnového souboru z {den.isoformat()} pro ověření stavu SHP selhalo: {exc}. "
                        f"Zkuste to později; když ČÚZK není dostupné, lze kotvu zadat ručně přes --valid-to "
                        f"s --bez-overeni-obsahu."
                    )
                return None if cesta is None else _udalosti_a_smaz(cesta)

            try:
                urceni = urci_kotvu(posledni_den, nacti_den, source.prvky_shp)
            except CommandError:
                raise
            except Exception as exc:  # noqa: BLE001 — vadný změnový soubor nebo vrstva SHP
                raise CommandError(
                    f"Ověření stavu SHP selhalo: {exc}. Poškozený změnový soubor zkuste stáhnout později; "
                    f"u chyby čtení SHP ověřte archiv 1.zip (vrstvy {', '.join(NAZVY_VRSTEV)})."
                ) from exc
            finally:
                source.uvolni_prvky_shp()

        self.stdout.write(urceni.popis())
        if urceni.kotva is None:
            raise CommandError(
                f"SHP neobsahuje změny krajů, okresů a katastrů ze žádného dne mezi "
                f"{(posledni_den - timedelta(days=OKNO_OVERENI_DNU - 1)).isoformat()} a "
                f"{posledni_den.isoformat()} – data jsou starší, než jaký stav lze ověřit. Stáhněte aktuální "
                f"1.zip přímo od ČÚZK."
            )
        return urceni.kotva

    def _vyber_kotvu(self, zadana: Optional[date], kotva: date) -> date:
        """
        Vybere kotvu: určenou podle obsahu SHP, nebo zadanou, pokud není pozdější.

        Dřívější zadaná kotva je bezpečná – denní sync dny navíc jen znovu
        aplikuje. Pozdější by přeskočila změny, které SHP neobsahuje.

        :param zadana: Kotva z ``--valid-to``, nebo ``None``.
        :param kotva: Kotva určená :meth:`_urci_kotvu_podle_obsahu`.
        :return: Datum kotvy.
        :raises CommandError: Když je zadaná kotva pozdější než určená.
        """
        if zadana is None:
            self.stdout.write(self.style.WARNING(f"  Podle obsahu SHP bude kotva {kotva.isoformat()}."))
            return kotva
        if zadana > kotva:
            raise CommandError(
                f"--valid-to {zadana.isoformat()} je pozdější než stav SHP: podle obsahu SHP obsahuje změny "
                f"jen do {kotva.isoformat()}. Pozdější kotva by denní sync přeskočil o změny "
                f"{(kotva + timedelta(days=1)).isoformat()} až {zadana.isoformat()}. Zadejte "
                f"--valid-to {kotva.isoformat()} nebo dřívější, nebo ho vynechte."
            )
        self.stdout.write(
            self.style.WARNING(
                f"  Použije se zadaná kotva {zadana.isoformat()}"
                + (f" (podle obsahu SHP by byla {kotva.isoformat()})." if zadana < kotva else ".")
            )
        )
        return zadana

    def _zkontroluj_valid_to(self, shp_path, uzsz_path, valid_to, *, s_uzsz: bool = True):
        """
        Ověří kotvu proti datům, která o vstupech víme bez porovnání obsahu.

        Hlavní kontrolou je určení kotvy podle obsahu SHP
        (:meth:`_urci_kotvu_podle_obsahu`); tady se kontroluje, co platí
        i pro kotvu zadanou s ``--bez-overeni-obsahu``.

        ``valid_to`` se ukládá jako kotva ``RuianSyncRun.data_valid_to`` a cron
        od ní pokračuje následujícím dnem. Když popisuje pozdější stav, než
        jaký se opravdu nahrál, dny mezi skutečnými daty a kotvou se nikdy
        nestáhnou – a protože kotva vypadá čerstvě, nespustí se ani hlídač
        stáří dat. Taková ztráta je tichá: na testu (plný sync se SHP
        vygenerovaným 12. 10. 2026, který obsahoval změny jen do 2. 10.,
        a kotvou 11. 10.) denní sync nikdy nepoužil změny z 5.–10. 10.
        a pokrytí katastrů se rozpadlo.

        Kontroluje se:

        * ``valid_to`` v budoucnosti je vždy špatně – takový stav nemohl být
          stažen a kotva by přeskočila všechny dny až k němu;
        * ``valid_to`` **nejvýš den vygenerování SHP** (viz
          :meth:`_datum_vygenerovani_shp`) – pozdější změny archiv obsahovat
          nemůže. Den vygenerování sám přípustný je: archivy z 10. 11.
          a 9. 12. 2026 obsahovaly i změnový soubor téhož dne. U adresáře,
          kde datum nejde zjistit, se nekontroluje;
        * kotva, po které by denní sync navazoval změnovým souborem mimo
          retenci ČÚZK (:func:`~heslar.ruian_sync.vfr_download.kotva_mimo_retenci`),
          se odmítne vždy – zadaná, odvozená i u adresáře. Takový soubor už na
          serveru není a kotva by se nikdy neposunula;
        * ÚZSZ **novější** než ``valid_to`` je podezřelé, protože definiční
          body by pocházely z pozdějšího stavu, než jaký se deklaruje;
        * velký odstup ÚZSZ od ``valid_to`` je jen upozornění, že definiční
          body nově vzniklých katastrů mohou chybět. ÚZSZ vychází řidčeji než
          SHP, starší ÚZSZ je proto běžný stav.

        :param shp_path: Cesta k ``1.zip`` nebo k adresáři s vrstvami.
        :param uzsz_path: Cesta k souboru ÚZSZ.
        :param valid_to: Kotva určená podle obsahu nebo zadaná přes ``--valid-to``.
        :param s_uzsz: ``False`` vynechá upozornění k ÚZSZ – pro předběžnou
            kontrolu zadané hodnoty před stahováním, po které se kontroluje
            ještě výsledná kotva.
        :raises CommandError: Když kotva leží v budoucnosti, je pozdější než
            den vygenerování SHP, nebo by po ní denní sync navazoval souborem
            mimo retenci ČÚZK.
        """
        dnes = _dnes()
        if valid_to > dnes:
            raise CommandError(
                f"--valid-to {valid_to.isoformat()} leží v budoucnosti (dnes je {dnes.isoformat()}). "
                f"Kotva by přeskočila denní změny za {(valid_to - dnes).days} dnů a nikdo by se to nedozvěděl."
            )
        if kotva_mimo_retenci(valid_to, dnes):
            # Platí pro každou kotvu – zadanou, odvozenou i u adresáře. Hlídač
            # stáří dat v cronu by tu nepomohl: porovnává nejnovější kotvu
            # s daty, takže starší kotva plného synchu po nedávné deltě projde tiše.
            raise CommandError(
                f"--valid-to {valid_to.isoformat()}: {_popis_mimo_retenci(valid_to)} Použijte čerstvý "
                f"1.zip od ČÚZK a kotvu odpovídající jeho stavu."
            )

        datum_shp = self._datum_vygenerovani_shp(shp_path)
        if datum_shp is not None and valid_to > datum_shp:
            raise CommandError(
                f"--valid-to {valid_to.isoformat()} je pozdější než den, kdy ČÚZK archiv vygeneroval "
                f"({datum_shp.isoformat()}, podle časů souborů v ZIP) – změny z pozdějších dní archiv obsahovat "
                f"nemůže. Pozdější kotva by denní sync přeskočil o změny "
                f"{(datum_shp + timedelta(days=1)).isoformat()} až {valid_to.isoformat()}."
            )

        if not s_uzsz:
            return
        datum_uzsz = self._datum_snapshotu(uzsz_path)
        if datum_uzsz is None:
            self.stdout.write(self.style.WARNING(f"  Z názvu {uzsz_path.name} nejde vyčíst datum vydání ÚZSZ."))
            return

        if datum_uzsz > valid_to:
            self.stdout.write(
                self.style.WARNING(
                    f"  ÚZSZ je vydané {datum_uzsz.isoformat()}, tedy později než --valid-to "
                    f"{valid_to.isoformat()}; definiční body pocházejí z novějšího stavu, "
                    f"než jaký se ukládá jako kotva."
                )
            )
            return

        odstup = (valid_to - datum_uzsz).days
        if odstup > _MAX_ODSTUP_UZSZ_DNU:
            self.stdout.write(
                self.style.WARNING(
                    f"  ÚZSZ je {odstup} dnů staré ({datum_uzsz.isoformat()}) proti --valid-to "
                    f"{valid_to.isoformat()}; katastrům vzniklým mezitím mohou chybět definiční "
                    f"body a dopočítají se z centroidu hranice."
                )
            )

    def _proved_sync(self, source, shp_path, uzsz_path, valid_to):
        """
        Založí audit záznam a provede plný sync pod drženým zámkem.

        :param source: Zdroj dat :class:`~heslar.ruian_sync.ShpUzszSource`.
        :param shp_path: Cesta ke státnímu SHP archivu.
        :param uzsz_path: Cesta k souboru ÚZSZ s definičními body.
        :param valid_to: Datum, ke kterému jsou data platná.
        :raises CommandError: Když synchronizace selže.
        """
        initial_note_parts = [f"uzsz={uzsz_path.name}"]

        run = RuianSyncRun.objects.create(
            mode=RuianSyncRun.MODE_FULL,
            source=source.source_id,
            triggered_by=RuianSyncRun.TRIGGER_MANAGE,
            source_path=str(shp_path),
            data_valid_to=valid_to,
            variant="SHP_UZSZ",
            note=", ".join(initial_note_parts),
        )
        self.stdout.write(self.style.NOTICE(f"Vytvořen RuianSyncRun #{run.pk} (running)..."))
        self.stdout.write(f"  SHP:  {shp_path}")
        self.stdout.write(f"  UZSZ: {uzsz_path}")
        self.stdout.write(f"  valid_to: {valid_to.isoformat()}")

        # Varování z parseru a přepočtu se shrnou do ``run.warnings`` – viz
        # :class:`~heslar.ruian_sync.souhrn_varovani.SberVarovani`.
        sber_varovani = SberVarovani(run).start()
        try:
            ruian_syncer.sync_full(source=source, run=run)
        except Exception as exc:  # noqa: BLE001 — záměrně chytáme vše a logujeme
            run.error = traceback.format_exc()
            run.status = RuianSyncRun.STATUS_FAILED
            run.finished_at = timezone.now()
            run.save(update_fields=["error", "status", "finished_at"])
            logger.error(
                "heslar.management.commands.aktualizuj_ruian_shp.handle.error",
                extra={"run_id": run.pk, "error": str(exc)},
            )
            raise CommandError(f"Synchronizace selhala – RuianSyncRun #{run.pk}: {exc}")
        finally:
            sber_varovani.zapis()

        run.refresh_from_db()
        run.status = RuianSyncRun.STATUS_SUCCESS
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Synchronizace dokončena. RuianSyncRun #{run.pk}: "
                f"kraj +{run.kraj_upserts}/-{run.kraj_deletes}, "
                f"okres +{run.okres_upserts}/-{run.okres_deletes}, "
                f"katastr +{run.katastr_upserts}/-{run.katastr_deletes}, "
                f"přepočítáno: AZ {run.affected_az}, projekt {run.affected_projekt}, SN {run.affected_sn}."
            )
        )
