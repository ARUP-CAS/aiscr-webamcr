Autorizace
==========

Hlavní a doplňkové role
-----------------------

Matice oprávnění pracuje se čtyřmi hlavními rolemi: badatel, archeolog,
archivář a administrátor (ID skupin 1–4, sloupce B–E matice). Hlavní role
se vybírá pouze z těchto skupin. Aktivní uživatel bez některé z nich používá
roli badatele. Ostatní členství jsou doplňková: nemění hlavní roli a mohou
zpřístupňovat samostatně chráněné funkce, například úpravu překladů.

Překladové adresy
-----------------

Adresy překladů deklaruje aplikace sama, balíčkový ``rosetta.urls`` se
nepřipojuje. Import a mazání záložního souboru jsou v
``webclient/core/urls.py``, ostatní adresy ve
``webclient/webclient/urls.py``. Každá adresa má jediný vzor, a tím i jediný
řádek matice.

Přihlášenému uživateli verzovaná matice povoluje všechny překladové adresy jen
s hlavní rolí administrátora. Vlastní kontrola adresy se vyhodnocuje navíc:

.. list-table::
   :header-rows: 1
   :widths: 60 40

   * - Adresa
     - Vlastní kontrola
   * - ``rosetta/``, ``rosetta/files/``
     - Žádná; přesměrují na chráněný seznam souborů.
   * - ``rosetta/files/<str:po_filter>/``
     - Skupina ``ROLE_UPRAVA_TEXTU`` (ID 6).
   * - ``rosetta/files/<str:po_filter>/<str:lang_id>/<int:idx>/``
     - Skupina ``ROLE_UPRAVA_TEXTU``.
   * - ``rosetta/files/<str:po_filter>/<str:lang_id>/<int:idx>/download/``
     - Skupina ``ROLE_UPRAVA_TEXTU``.
   * - ``rosetta/files/<str:po_filter>/<str:lang_id>/<int:idx>/smazat/``
     - Skupina ``ROLE_UPRAVA_TEXTU``.
   * - ``rosetta/files/import/<str:po_filter>/<str:lang_id>/<int:idx>/``
     - Skupina ``ROLE_UPRAVA_TEXTU``; bez ní pohled přesměruje na přihlášení.
       Neznámý jazyk nebo katalog, který nelze importovat, vrací chybu 404.
   * - ``rosetta/translate/``
     - Skupina ``ROLE_UPRAVA_TEXTU``.

Administrátor bez skupiny pro překlady proto neprojde kontrolou Rosetty.
Badatel, archeolog ani archivář neprojdou kontrolou matice, ani když doplňkovou
skupinu mají. Adresa formuláře nebo stažení s indexem zapsaným jinými než
ASCII číslicemi neexistuje.

Při aktualizaci balíčku ``django-rosetta`` porovnejte jeho ``urls.py`` s
aplikací. Adresa, kterou aplikace nedeklaruje, se neobsluhuje a šablona balíčku
s odkazem na ni se nevykreslí. Novou adresu doplňte do
``webclient/webclient/urls.py`` i do matice. Chybějící název odhalí test
``TranslationRouteTest``.

Vyhodnocení matice
------------------

Matice v ``webclient/core/resources/uzivatelska_prava.csv`` obsahuje pravidla
pro URL vzory a případně také pojmenované akce. Prázdná akce je platné pravidlo
pouze pro URL. Jedna akce se může vyskytovat u více URL. URL se porovnává se
vzorem z Django resolveru včetně převodníků a koncového lomítka.

Pravidla pro URL vyhodnocuje ``PermissionMiddleware`` jen u přihlášených
uživatelů. Na nepřihlášeného návštěvníka se matice nevztahuje a rozhoduje pouze
vlastní kontrola adresy, například vyžadované přihlášení.

Při importu se některé neomezené povolující záznamy záměrně odstraní
kompakcí. Pokud pro hlavní roli a URL nebo akci nezůstane žádný odpovídající
záznam, současné vyhodnocení přístup **povolí**. Existuje-li více odpovídajících
záznamů, stačí splnění jednoho z nich; pokud všechny selžou, přístup se zamítne.
Jednotlivé podmínky mohou zohledňovat stav, vlastnictví, přístupnost a existující
výjimky pro záznamy či soubory.

Kontrola zdrojové matice není běhovou politikou „vše chybějící zakázat“.
Chybějící databázový záznam zůstává povolující i po přímé ruční úpravě nebo
neúplném importu mimo tuto službu. Pokrytí parametrického URL vzoru také
nedokazuje existenci pravidla pro každou jednotlivou hodnotu parametru,
například ``typ_vazby``.

Kontrola zdroje
---------------

Z kořene repozitáře lze celou matici ověřit bez zápisu do databáze::

    python webclient/manage.py check_permission_policy --settings=webclient.settings.permissions_check

Volba ``--file cesta/soubor.csv`` nebo ``--file cesta/soubor.xlsx`` ověří jiný
úplný soubor. Příkaz kontroluje hlavičky, role a jejich podmínky, známé a
nepokryté akce a chybějící i zastaralé URL vzory. Při chybách vypíše jejich
umístění a skončí s nenulovým kódem.
Řádky, jejichž buňky jsou všechny prázdné (například prázdný řádek nebo samé
čárky z exportu tabulky), se přeskočí a čísla ostatních řádků odpovídají
souboru. Prázdný řádek nad hlavičkou CSV se ale hlásí jako chybná hlavička.
Chybové buňky XLSX a vzorce bez uloženého výsledku se odmítnou; u ostatních
vzorců se použije uložený výsledek. Přijímají se jen soubory CSV a XLSX. Starší
formát XLS se odmítne, protože v něm nelze chybové buňky odhalit a načetly by
se jako prázdné.
Izolované nastavení načte stejný produkční URL strom včetně Rosetty, ale
neotevírá spojení s PostgreSQL, Redisem ani Fedorou.

Lokální běh vyžaduje instalované projektové Python závislosti podle verzovaného
``webclient/requirements.txt`` a
nativní knihovny GDAL, GEOS a libmagic. Na Ubuntu je poskytují balíčky
``libgdal-dev``, ``libgeos-dev`` a ``libmagic1``.

Stejnou kontrolu spouštějí tři místa:

* Workflow ``.github/workflows/permission_policy.yml`` (job ``permission-policy``)
  ji spouští pro každé PR do ``test`` a ``main``, tedy i pro PR automatizace
  (Dependabot, obnova pinů, opravná PR), která workflow ``Pre-commit`` vynechává,
  dále při pushi do ``main`` a ručně. U PR ověřuje sloučený commit. V ochraně
  větví ``test`` a ``main`` musí být ``permission-policy`` mezi požadovanými
  checky vedle ``pre-commit``, jinak neplatná matice sloučení neblokuje.
* Sestavení runtime obrazu: neplatná matice zastaví sestavení před publikací
  obrazu.
* Hook ``permission-policy`` v ``.pre-commit-config.yaml``. Je ve fázi ``manual``,
  takže běžný ``git commit`` ani ``pre-commit run --all-files`` ho nespouští.
  Důvodem jsou výše uvedené nativní knihovny a plné závislosti, mimo jiné
  ``uwsgi``, které na čistém Windows nelze nainstalovat. Na Linuxu nebo ve WSL
  s nativními knihovnami ho spustíte ručně::

      pre-commit run --hook-stage manual permission-policy --all-files

Řádek matice vyžaduje každá adresa kromě administrace a debug toolbaru; jiné
výjimky nejsou. Administrace a debug toolbar se vynechávají pouze v jejich
vlastních URL konfiguracích. V administraci musí být každý chráněný pohled
obalený přes ``admin_view`` nebo standardní modelovou administraci.

Import a obnova
---------------

Uživatel s oprávněním měnit záznamy oprávnění může nahrát úplnou CSV/XLSX matici v administraci nebo znovu
načíst verzovaný CSV soubor. Příkazový import se spouští z adresáře
``webclient/`` s nastavením daného prostředí. Například pro produkci::

    python manage.py import_permissions --settings=webclient.settings.production

Všechny vstupy používají stejnou validaci matice před smazáním stávajících záznamů.
Soubor XLSX, jehož obsah má po rozbalení více než 20 MB, se odmítne bez čtení.
Matice v CSV i XLSX smí mít nejvýše 5000 datových řádků včetně prázdných.
Nahrazení a kompakce probíhají v jedné transakci: neplatný soubor, chybějící
standardní skupina nebo chyba zápisu zachovají předchozí politiku. CLI vrátí
nenulový kód a administrace zobrazí chybu místo potvrzení úspěchu. Administrace
vypíše každou chybu jako samostatnou zprávu, nejvýše prvních deset; u dalších
uvede jen jejich počet a odkáže na příkaz ``check_permission_policy`` (u
nahraného souboru s volbou ``--file``) a na log aplikace. Úplný výčet je přímo
v textu logové zprávy, tedy v konzolovém logu kontejneru i v Logstash.
Texty chyb matice jsou záměrně jen české, i v anglickém rozhraní
administrace, protože matici importují pouze čeští správci. Překládá se jen
souhrnná zpráva o počtu nezobrazených chyb. Stejné texty vypisují příkazy, CI
a logy, takže nezávisí na zkompilovaných překladových katalozích.
Po opravě zdroje spusťte kontrolu znovu a ověřte přístup dotčených hlavních i
doplňkových rolí.

Kopie matice uložená mimo repozitář může ještě obsahovat řádky
``rosetta,files/<po_filter>/…``, které patřily zrušeným adresám balíčku.
Takový soubor se odmítne a chyby tyto řádky pojmenují; odstraňte je.

Nahrání výjimek oprávnění (``PermissionsSkip``) v administraci nahrazuje celý
jejich seznam. Nahrát soubor a zobrazit výsledek smí jen uživatel s oprávněním
tyto výjimky měnit; ostatním se odkaz na nahrání nenabízí.

Importy je nutné provozně koordinovat: administrátoři spouštějí nahrání,
opětovné načtení a CLI import jednotlivě a mimo nasazení či restarty, které
rovněž importují matici. Transakce sama souběžné importy neřadí. Při selhání
startovního importu se webový proces nespustí; předcházející migrace již mohly
proběhnout. Nasazení, které obchází standardní entrypoint, musí úspěšný import
nebo již nainstalovanou politiku ověřit před zahájením provozu.

Připravenost služeb po nasazení, tedy i po startovním importu, ověřuje skript
popsaný na stránce :doc:`/03_vyvoj/projektove_skripty/check_stack_ready_py`.
