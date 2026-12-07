CORE translation
================

Modul translation.

.. py:currentmodule:: core.translation

Třídy
------

.. py:class:: CatalogRevisionPublicationError

   Zveřejnění revize po uložení katalogu selhalo.


Funkce
------

.. py:function:: format_message(message_id, **params)

   Přeloží zprávu s pojmenovanými zástupnými znaky a dosadí do ní parametry.

   Překlad drží celou větu (``{child}``, ``{field}`` …), takže pořadí slov řídí překladatel,
   ne skládání fragmentů v kódu. Chybí-li překlad (``gettext`` vrátí ID doslova), parametry se
   připojí za ID ve tvaru ``klíč=hodnota``, aby se informace ze zprávy neztratila. Překlad
   s neznámým zástupným znakem se vrátí bez dosazení místo vyvolání výjimky.

   Volající označí ID pomocí ``gettext_noop``, aby ho ``makemessages`` extrahoval.

   :param message_id: Překladové ID zprávy.
   :param params: Hodnoty pro zástupné znaky v přeložené zprávě.
   :return: Přeložená zpráva s dosazenými hodnotami.

.. py:function:: _catalog_paths()

   Vrátí cesty k runtime katalogům ``django.mo`` pro všechny jazyky z ``settings.LANGUAGES``.

   Prochází každou cestu z ``settings.LOCALE_PATHS`` a pro každý jazyk sestaví cestu
   ``<cesta>/<locale>/LC_MESSAGES/django.mo``; existenci souborů neověřuje.

   :return: Seznam absolutních nebo relativních cest tak, jak vyplývají z nastavení.

.. py:function:: _catalog_fingerprint()

   Sestaví otisk runtime katalogů z metadat souborů.

   Pro každý katalog uloží ``(st_mtime_ns, st_size, st_ino)``; inode zachytí i atomické
   nahrazení souboru přejmenováním, u kterého by změna času nemusela být rozlišitelná.
   Chybějící nebo nedostupný soubor má v otisku hodnotu ``None``.

   :return: N-tice dvojic ``(cesta, metadata)`` v pořadí podle ``_catalog_paths``.

.. py:function:: _catalog_revision_metadata()

   Přečte metadata existujících záznamů revize bez přístupu ke katalogům.

   :return: Slovník cest k revizím a jejich metadat. Starší svazek bez záznamu se vynechá.
   :raises OSError: Chyba při kontrole existujícího záznamu.

.. py:function:: _read_catalog_revision(path)

   Načte identifikátor zveřejněné revize ze záznamu.

   :param path: Cesta k záznamu revize.
   :return: Identifikátor revize.
   :raises OSError: Záznam se nedá přečíst.
   :raises ValueError: Záznam neobsahuje platný identifikátor.

.. py:function:: _read_catalog_revisions(revision_metadata)

   Načte hodnoty revizí pro právě ověřované zveřejnění.

   :param revision_metadata: Mapování cest k existujícím záznamům na jejich metadata.
   :return: Posloupnost identifikátorů záznamů v daném pořadí.
   :raises OSError: Záznam zmizel nebo se nedá přečíst.
   :raises ValueError: Záznam neobsahuje platný identifikátor.

.. py:function:: _ordered_language_codes()

   Vrátí kódy jazyků z ``settings.LANGUAGES`` s výchozím jazykem na prvním místě.

   Výchozí jazyk se sestavuje jako první, aby případné záložní katalogy dalších jazyků
   (Django je bere z výchozího jazyka) vznikly už z nově načteného katalogu.

   :return: Seznam kódů jazyků bez duplicit.

.. py:function:: _reload_translation_catalogs(fingerprint, revision_metadata, revisions)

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

.. py:function:: reload_translation_catalogs_if_changed(*, throttle)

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

.. py:function:: _reload_translation_catalogs_in_uwsgi(signal_number)

   Ověří revizi při startu workeru uWSGI nebo po doručení signálu.

   :param signal_number: Číslo interního signálu uWSGI, při startu workeru se nepředává.

.. py:function:: connect_uwsgi_catalog_reload()

   Připojí kontrolu revize k životnímu cyklu webových workerů uWSGI.

   Master sleduje adresáře s revizemi a předá oznámení všem workerům. Sledování adresáře
   zachytí i atomické nahrazení záznamu. Nový worker zkontroluje revizi po forku. Časovač
   zajistí kontrolu i při zmeškaném oznámení a další pokus po chybě načtení.

.. py:function:: reload_translation_catalogs_on_task_prerun(sender, **kwargs)

   Přijímač signálu Celery ``task_prerun`` ověří revizi katalogů před spuštěním úlohy.

   Díky tomu úlohy (např. notifikační e-maily) překládají podle aktuálních katalogů
   i ve workeru, který katalogy načetl před nasazením nebo před úpravou na serveru.
   Pomocná funkce zachytí chyby kontroly i aktivace a zachová původní překlady.
   Celery navíc zachytává výjimky přijímačů signálů; samotná výjimka přijímače
   proto automaticky neoznačuje úlohu jako neúspěšnou.

   :param sender: Úloha, která se spouští (signál ji předává, kontrola ji nepoužívá).
   :param kwargs: Další argumenty signálu ``task_prerun`` (``task_id``, ``task``, ``args`` …).

.. py:function:: _prepare_temporary_file(target_path, write_content, mode_source)

   Připraví obsah pro pozdější atomickou náhradu souboru ``target_path``.

   Funkce ``write_content`` zapíše obsah do dočasného souboru ve stejném adresáři jako cíl
   (jen tak je následné přejmenování atomické). Dočasný soubor převezme práva souboru
   ``mode_source`` (výchozí je cílový soubor); když neexistuje, dostane ``0o644``. Při chybě
   se dočasný soubor smaže a výjimka se předá dál.

   :param target_path: Cesta k souboru, který se má později nahradit.
   :param write_content: Funkce, která dostane cestu dočasného souboru a zapíše do něj obsah.
   :param mode_source: Soubor, jehož práva dočasný soubor převezme; ``None`` = cílový soubor.
   :return: Cesta k připravenému dočasnému souboru.

.. py:function:: current_catalog_revision(locale_root)

   Zjistí revizi pro porovnání před uložením katalogu v Rosettě a po něm.

   :param locale_root: Kořen runtime katalogů na sdíleném svazku.
   :return: Identifikátor revize nebo ``None``, pokud se revizi nepodaří zjistit.

.. py:function:: compiled_catalog_content(po_file_path)

   Vrátí skutečné překlady z binárního katalogu pro porovnání před uložením a po něm.

   Gettext načte i kontexty a množná čísla. Jeho záznam s prázdným klíčem obsahuje záhlaví
   jako autora nebo datum uložení. Pro porovnání ze záhlaví stačí pravidlo pro množná čísla.

   :param po_file_path: Cesta ke zdrojovému katalogu vybranému v Rosettě.
   :return: Dvojice mapy překladů a pravidla pro množná čísla, nebo ``None`` u nečitelného katalogu.

.. py:function:: publish_catalog_revision(locale_root)

   Zveřejní novou revizi úspěšně zapsaných runtime katalogů.

   Jedinečnou hodnotu připraví ve stejném adresáři a zveřejní atomickým přejmenováním.
   Pokud přejmenování selže, zůstane čitelný původní záznam revize a dočasný soubor se uklidí.

   :param locale_root: Kořen runtime katalogů na sdíleném svazku.
   :raises OSError: Chyba přípravy nebo nahrazení záznamu revize.

.. py:function:: import_translation_catalog(po_file_path, uploaded_file)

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

.. py:function:: connect_translation_catalog_signals()

   Připojí kontrolu revize runtime katalogů na signál Celery ``task_prerun``.

   Volá se z ``CoreConfig.ready()``; díky ``dispatch_uid`` je opakované volání bez účinku.
