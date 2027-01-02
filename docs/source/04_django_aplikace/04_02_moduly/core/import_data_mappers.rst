CORE import_data_mappers
========================

Modul import_data_mappers.

.. py:currentmodule:: core.import_data_mappers

Třídy
------

.. py:class:: ImportDataValidationResult

   Datová třída reprezentující výsledek validace jednoho záznamu při importu dat.

   :ivar item_order: Pořadové číslo záznamu v importu.
   :ivar file_name: Název CSV souboru, ze kterého záznam pochází.
   :ivar primary_key_import: Primární klíč záznamu v datovém souboru.
   :ivar primary_key_table: Primární klíč záznamu v databázi.
   :ivar validation_result: Textový popis výsledku validace (úspěch nebo chybová zpráva).

   **Metody:**

   .. py:method:: to_dict()

      Serializuje instanci do slovníku vhodného pro uložení jako JSON.

      :return: Slovník s atributy instance.


.. py:class:: ImportDataError

   Základní výjimka pro chyby při importu dat.

   Výjimky se zprávou z ``format_message`` si pamatují překladové ID a parametry (``message_id``,
   ``message_params``), aby se zpráva do Redis ukládala jako ID a přeložila až při zobrazení.

   **Metody:**

   .. py:method:: _init_message()

      Uloží překladové ID a parametry zprávy a nastaví přeložený text výjimky.

      :param message_id: Překladové ID zprávy označené ``gettext_noop``.
      :param params: Hodnoty pro zástupné znaky ve zprávě.


.. py:class:: ImportDataMessageError

   Chyba dat řádku bez vlastní třídy, určená překladovým ID a parametry zprávy.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param message_id: Překladové ID zprávy označené ``gettext_noop``.
      :param params: Hodnoty pro zástupné znaky ve zprávě.


.. py:class:: ImportDataIncorrectStructureError

   Výjimka vyvolaná při nesouladu struktury importovaných dat s očekávanou strukturou (chybějící nebo přebývající sloupce).

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param missing_columns: Parametr ``missing_columns`` se předává do volání ``__init__()``, ``join()``.
      :param excess_columns: Číselná hodnota ``excess_columns`` použitá při výpočtu nebo transformaci.


.. py:class:: ImportDataIncorrectStructureContentObjectError

   Výjimka vyvolaná při nesouladu struktury obsahu importovaných dat s očekávanou strukturou (neplatná kombinace sloupců).

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param columns: Parametr ``columns`` se předává do volání ``__init__()``, ``join()``.
      :param expected_colummns_options: Parametr ``expected_colummns_options`` se předává do volání ``__init__()``, ``join()``.


.. py:class:: ImportDataMissingReferencedValueError

   Výjimka vyvolaná při chybějící hodnotě referencovaného záznamu — buď v databázi, nebo v importovaných datech.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param missing_value_id: Identifikátor objektu ``missing_value``.
      :param missing_model_name: Název modelu, ve kterém lookup selhal.
      :param missing_field_name: Název pole, ve kterém lookup selhal.


.. py:class:: ImportDataIntegrityError

   Výjimka vyvolaná ve dvou případech:

   při insertu — pokud záznam se stejným primárním klíčem již v databázi existuje,
   při updatu — pokud záznam se zadaným primárním klíčem v databázi neexistuje.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param record_id: Identifikátor objektu ``record``.
      :param model_name: Název modelu používaný pro cílení operace.
      :param performed_action: Parametr ``performed_action`` předává se do volání ``__init__()``, ``format()``.


.. py:class:: ImportDataDuplicateInBatchError

   Výjimka vyvolaná, pokud týž záznam vkládá nebo maže už dřívější řádek téže importní dávky.

   Záznamy se porovnávají podle rozparsovaného primárního klíče, takže ``vedo-13253``
   a ``vedo-013253`` jsou tentýž záznam.


.. py:class:: ImportDataCascadeDeletedInBatchError

   Výjimka vyvolaná, pokud mazaný záznam zmizí už s jiným záznamem, který maže dřívější řádek téže importní dávky.

   Týká se databázové kaskády (předmět smazané komponenty) i mazání v signálech modelů (komponenta smazané
   dokumentační jednotky). Opakovaný DELETE téhož záznamu hlásí ``ImportDataDuplicateInBatchError``.


.. py:class:: SouborImportIntegrityError

   Výjimka vyvolaná při importu souboru, pokud porušuje předpoklad o existenci:

   při insertu — soubor se stejným ``nazev`` navázaný na záznam ``vazba`` již existuje,
   při updatu — žádný takový soubor neexistuje.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param vazba: ``ident_cely`` navázaného záznamu, ke kterému soubor patří.
      :param nazev: Název souboru, kterého se konflikt týká.


.. py:class:: ImportDataFileExtensionNotAllowedError

   Výjimka vyvolaná při importu souboru, jehož přípona neodpovídá žádnému MIME typu
   povolenému pro navázaný záznam.

   Skutečný MIME typ nelze při validaci CSV zjistit (binární obsah není k dispozici);
   kontrola proto vychází pouze z přípony v názvu souboru.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param nazev: Název souboru s nepovolenou příponou.
      :param vazba: ``ident_cely`` navázaného záznamu, pro který přípona není povolena.


.. py:class:: ImportDataReservedDistributionError

   Výjimka vyvolaná při importu alternativní distribuce, jejíž název je vyhrazený.

   Vyhrazené názvy (``orig``, ``paradata``, ``thumb/page`` a vše pod ním) nelze použít jako
   název kontejneru distribuce ve Fedoře.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param distribution: Vyhrazený název distribuce, který nelze použít.


.. py:class:: ImportDataInvalidDistributionError

   Výjimka vyvolaná při importu distribuce nebo paradat s neplatným názvem distribuce.

   Neplatný je název s prázdným segmentem (``ocr//alto-xml``) nebo se segmentem umožňujícím
   opustit kontejner souboru (``ocr/../orig``). Kontrola probíhá už při validaci, aby chyba
   nevznikla až při zápisu do Fedory.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param distribution: Neplatný název distribuce, který nelze použít.


.. py:class:: ImportDataDistributionPrefixCollisionError

   Výjimka vyvolaná při importu distribucí (nebo paradat), jejichž názvy se v cestě kříží.

   Název ``ocr`` je předkem ``ocr/alto-xml``: tentýž název nesmí být zároveň binární distribucí
   a nadřazeným kontejnerem jiné distribuce, protože zápis listu by ve Fedoře vytvořil binární
   uzel tam, kde potomek očekává kontejner. Kontrola probíhá už nad celou dávkou, aby chyba
   nevznikla až při zápisu do repozitáře.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_ref: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
      :param ancestor: Název distribuce, který je předkem ``descendant`` v cestě.
      :param descendant: Název distribuce, který je potomkem ``ancestor`` v cestě.


.. py:class:: ImportDataDistributionPathConflictError

   Výjimka vyvolaná při INSERTu distribuce (nebo paradat), jejíž cesta koliduje se stavem Fedory.

   Doplňuje ``ImportDataDistributionPrefixCollisionError``, která hlídá jen názvy jedné dávky:
   nadřazený segment cesty už ve Fedoře existuje jako binární obsah (``thumb`` pro ``thumb/x``),
   nebo na cestě už je kontejner jiných distribucí (``ocr`` při existujícím ``ocr/alto-xml``).
   Řádek se odmítne už při validaci, aby import neselhal až při zápisu do repozitáře.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_ref: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).
      :param distribution: Název zakládané distribuce.
      :param conflicting_path: Cesta zdroje ve Fedoře (pod souborem), se kterým zápis koliduje.


.. py:class:: DistribuceMissingRepositoryUuidError

   Výjimka vyvolaná, pokud dotčený soubor nemá ve ``path`` uloženou cestu do Fedory.

   Bez UUID kontejneru souboru nelze distribuci ani paradata ve Fedoře umístit; kontrola
   probíhá už při validaci, aby import neselhal až v fázi zápisu do repozitáře.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_id: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).


.. py:class:: DistribuceMissingVazbaError

   Výjimka vyvolaná, pokud dotčený soubor nemá vazbu na nadřazený záznam (``navazany_objekt``).

   Bez navázaného záznamu nelze sestavit kontejner ve Fedoře, protože connector odvozuje cestu
   z ``ident_cely`` nadřazeného záznamu. Kontrola probíhá už při validaci, aby import neselhal
   až v fázi zápisu do repozitáře, a aby byl řádek označen jako neplatný místo pádu celé dávky.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_id: Identifikace dotčeného souboru z importu (``id`` nebo ``path``).


.. py:class:: DistribuceUnsafeFilenameError

   Výjimka vyvolaná, pokud název souboru z importu (``distribution_nazev`` / ``paradata_nazev``)
   není prostý název – obsahuje oddělovač cesty, ``..``, je absolutní, nebo obsahuje uvozovky
   či konec řádku, které by poškodily hlavičku ``Content-Disposition`` ve Fedoře.

   Takový název by se spojil s importním adresářem a mohl by z něj opustit, proto se kontroluje
   už při validaci, aby byl řádek označen jako neplatný místo pádu celé dávky ve fázi zápisu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param nazev: Neplatný název souboru z importu.


.. py:class:: DistribuceImportIntegrityError

   Výjimka vyvolaná při importu alternativní distribuce, pokud porušuje předpoklad o existenci:

   při insertu — distribuce daného názvu pro soubor již existuje,
   při updatu/mazání — žádná taková distribuce neexistuje.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param soubor_id: Identifikátor dotčeného souboru ve formátu importu (např. ``soub-100008``).
      :param distribution: Název distribuce, které se konflikt týká.
      :param performed_action: Prováděná importní akce.


.. py:class:: ImportDataLimitChoicesError

   Výjimka vyvolaná při hodnotě cizího klíče, která nesplňuje omezení limit_choices_to.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param record_id: Identifikátor objektu ``record``.
      :param limit_choices_to: Omezení ``limit_choices_to``, které nalezený záznam nesplňuje.
      :param target_field_verbose_name: Čitelný název cílového modelového pole.
      :param import_field_verbose_name: Název importovaného pole, ve kterém lookup selhal.


.. py:class:: ImportDataMissingHeslarValueError

   Výjimka vyvolaná, pokud hodnota není platnou položkou hesláře určeného omezením ``nazev_heslare``.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param field_name: Název pole, ve kterém lookup selhal.
      :param heslar_name: Název hesláře (hodnota ``nazev_heslare``), do kterého hodnota nepatří.
      :param value: Hodnota, která nebyla v hesláři nalezena.
      :param target_field_verbose_name: Čitelný název cílového modelového pole.
      :param import_field_verbose_name: Název importovaného pole, ve kterém lookup selhal.


.. py:class:: ImportDataUnsupportedFileError

   Výjimka vyvolaná při výskytu nepodporovaného názvu souboru v importovaném archivu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param file_name: Parametr ``file_name`` se předává do volání ``__init__()``, ``format()``.


.. py:class:: ImportDataUnsupportedFilesError

   Výjimka vyvolaná při výskytu jednoho nebo více nepodporovaných názvů souborů v importovaném archivu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param file_names: Parametr ``file_names`` se předává do volání ``__init__()``, ``format()``.


.. py:class:: ImportDataInvalidCsvError

   Výjimka vyvolaná, pokud soubor z importního archivu nejde načíst jako CSV (kódování nebo formát).

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy; volající používají ``encoding`` nebo ``parse``.

      :param message_id: Překladové ID zprávy.
      :param file_name: Název souboru v archivu.
      :param params: Další parametry zprávy.

   .. py:method:: encoding()

      Vytvoří chybu pro soubor, který není v kódování UTF-8.

      :param file_name: Název souboru v archivu.
      :return: Instance výjimky.

   .. py:method:: parse()

      Vytvoří chybu pro soubor, který není platný CSV (prázdný nebo poškozený).

      :param file_name: Název souboru v archivu.
      :param reason: Popis chyby z knihovny pandas (např. řádek a počet polí).
      :return: Instance výjimky.


.. py:class:: ImportDataIncorrectPrimaryKeyFormatError

   Výjimka vyvolaná při nesouladu hodnoty primárního klíče s očekávaným formátem.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param primary_key_value: Textový název nebo klíč ``primary_key_value`` používaný v rámci operace.


.. py:class:: ImportDataActiveUserCannotBeDeleted

   Výjimka vyvolaná při snaze o smazání aktivního uživatele

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku pro pokus o smazání právě aktivního uživatele.

      :param primary_key_value: Hodnota ``ident_cely`` uživatele, který nesmí být smazán.


.. py:class:: ImportDataEmptyError

   Výjimka vyvolaná při pokusu o import ZIP archivu bez platných záznamů.

   Vyvolá se po dokončení validační smyčky, pokud žádný CSV soubor neobsahuje žádný
   záznam k importu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku pro prázdný import.


.. py:class:: ImportDataMissingFileError

   Výjimka vyvolaná při pokusu o import bez přiloženého souboru.

   Vyvolá se v případě, kdy formulář neobsahuje žádný nahraný soubor.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku pro chybějící soubor.


.. py:class:: ImportDataBatchOrderingError

   Výjimka vyvolaná při detekci dopředné reference v self-join poli v rámci jednoho importního souboru.

   Nastane, pokud záznam odkazuje přes pole na jiný záznam ze stejného souboru,
   který je definován až na pozdějším řádku a zároveň v databázi dosud neexistuje.
   Řešením je přesunout nadřazený záznam před podřízený.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku pro dopřednou referenci v rámci dávky.

      :param child_ident_cely: Identifikátor záznamu, který odkazuje na dosud neuvedený nadřazený záznam.
      :param parent_ident_cely: Identifikátor nadřazeného záznamu, který musí v CSV předcházet potomka.
      :param field_name: Název pole, přes které je reference definována.


.. py:class:: ImportDataOrganizationCycleError

   Výjimka vyvolaná při vytvoření cyklu v hierarchii organizací.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje výjimku s identifikátory organizací tvořících cyklus.

      :param cycle: Identifikátory organizací v pořadí průchodu po vazbě
          ``soucast``; první uzel je zopakován na konci.


.. py:class:: BaseImportField

   Základní třída pro importní pole. Neprovádí žádnou validaci ani zpracování hodnoty.

   Používá se především pro textová pole.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

   .. py:method:: set_import_context()

      Nastaví kontext cílového modelového pole pro chybové zprávy importu.

      :param model_class: Modelová třída, do které se importuje.
      :param field_name: Název cílového pole modelu.
      :param import_field_verbose_name: Název importovaného pole.

   .. py:method:: value()

      Provádí operaci value.

      :return: Vrací atribut objektu.

   .. py:method:: instance_value()

      Provádí operaci instance value.

      :return: Vrací atribut objektu.

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací atribut objektu.

   .. py:method:: _process_value()

             Provádí operaci process value.

      :param value: Parametr ``value`` vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.


.. py:class:: FileNameImportField

   Importní pole pro název souboru bez cesty, skrytého prefixu a znaků poškozujících hlavičky.

   **Metody:**

   .. py:method:: _process_value()

      Ověří a normalizuje název souboru pro import.

      Hodnotu typu ``bytes`` dekóduje jako UTF-8, ostatní ne-řetězcové typy převede na ``str``.
      Název ověří funkcí ``validate_import_filename``: odmítne prázdný název, adresářové oddělovače
      (``/``, ``\``), uvozovky, konce řádků a úvodní tečku, protože by vedly k průchodu adresáři,
      skrytým souborům nebo poškozené hlavičce ``Content-Disposition`` ve Fedoře.

      :param value: Název souboru k ověření; může být ``str``, ``bytes`` nebo jiný typ.
      :return: Ověřený název souboru jako řetězec, nebo ``None`` pokud je vstup ``None``.
      :raises ImportDataError: Vyvolá se, pokud název nevyhoví ``validate_import_filename``.


.. py:class:: IntegerImportField

   Importní pole pro hodnoty datového typu integer.

   **Metody:**

   .. py:method:: _process_value()

      Převede hodnotu na celé číslo; celá hodnota musí být číslo, číslice se z textu nevybírají.

      Přijme i zápis s nulovou desetinnou částí (``2010.0``), který vzniká exportem z tabulkových programů.

      :param value: Hodnota buňky nebo už převedené číslo.
      :return: Celé číslo, nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataError: Pokud hodnota není celé číslo (např. ``12.7``, ``1e2``, ``1,923`` nebo ``19x23``).


.. py:class:: PositiveIntegerImportField

   Importní pole pro kladné celočíselné hodnoty. Záporná čísla způsobí vyvolání ImportDataError.

   **Metody:**

   .. py:method:: _process_value()

             Provádí operaci process value.

      :param value: Parametr ``value`` předává se do volání ``_process_value()``, ``ImportDataError()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataError: Vyvolá se při splnění podmínky ``value is not None and value < 0``.


.. py:class:: PrefixedPrimaryKeyImportField

   Importní pole pro číselný primární klíč ve tvaru ``<prefix>-<číslo>`` (např. ``hdtm-769``).

   Text parsuje stejně jako ``ImportModelMapper._parse_primary_key`` při validaci, takže řádek uložený pro datovou
   fázi nese tentýž klíč. Obecný ``IntegerImportField`` by ``hdtm-769`` odmítl.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje pole pro daný prefix klíče.

      :param prefix: Prefix primárního klíče mapperu, např. ``hdtm``.

   .. py:method:: _process_value()

      Převede klíč ``<prefix>-<číslo>`` na číslo; číselnou hodnotu (už převedený klíč) zpracuje jako celé číslo.

      :param value: Hodnota primárního klíče z importního souboru nebo z uloženého řádku.
      :return: Číselná hodnota primárního klíče, nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataIncorrectPrimaryKeyFormatError: Pokud text neodpovídá tvaru ``<prefix>-<číslo>``.


.. py:class:: DecimalImportField

   Importní pole pro desetinná čísla (float).

   **Metody:**

   .. py:method:: _process_value()

             Provádí operaci process value.

      :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``str()``, pracuje se s atributy ``decode``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataError: Vyvolá se při splnění podmínky ``value``.


.. py:class:: BooleanImportField

   Importní pole pro hodnoty datového typu boolean.

   **Metody:**

   .. py:method:: _process_value()

      Převede hodnotu na bool; prázdnou hodnotu vrátí jako ``None``.

      Zda pole prázdnou hodnotu dovoluje, tady není známo: u polí bez ``null`` ji odmítne
      ``check_required_fields`` nebo ``validate_model_records`` mapperu.

      :param value: Hodnota buňky nebo už převedená hodnota.
      :return: ``True``, ``False``, nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataError: Pokud hodnota není ``true``/``1``/``-1``/``1.0`` ani ``false``/``0``/``0.0``.


.. py:class:: DateImportField

   Importní pole pro hodnoty datového typu date.

   **Metody:**

   .. py:method:: value()

      Provádí operaci value.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _process_value()

      Převede vstupní hodnotu na ``date``.

      Podporované formáty jsou ``YYYY-MM-DD``, ``YYYY.MM.DD`` a ``DD.MM.YYYY``.
      Případná časová složka vstupu (např. ``"2026-05-31 13:45:59"``) se ignoruje
      a zpracuje se pouze část s datem. Je-li u formátu ISO uveden posun časového
      pásma (``Z`` nebo ``+HH:MM``), čas se před určením data převede do časové zóny
      aplikace (``TIME_ZONE``), protože posun může datum posunout přes půlnoc.

      :param value: Vstupní hodnota.
      :return: Hodnota ``date`` nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá podporovanému formátu nebo převod
          do časové zóny aplikace přesáhne rozsah ``datetime`` (např. ``9999-12-31T23:30Z``).


.. py:class:: DateTimeImportField

   Importní pole pro hodnoty datového typu datetime.

   Podporované formáty vstupu:

   .. list-table::
      :header-rows: 1
      :widths: 30 35 35

      * - Formát
        - Příklad
        - Výstup
      * - ``YYYY-MM-DD HH:MM:SS``
        - ``2026-05-31 13:45:59``
        - ``2026-05-31 13:45:59``
      * - ``YYYY.MM.DD HH:MM:SS``
        - ``2026.05.31 13:45:59``
        - ``2026-05-31 13:45:59``
      * - ``DD.MM.YYYY HH:MM:SS``
        - ``31.05.2026 13:45:59``
        - ``2026-05-31 13:45:59``

   **Metody:**

   .. py:method:: value()

      Provádí operaci value.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _process_value()

      Převede vstupní hodnotu na ``datetime`` v lokální časové zóně.

      :param value: Vstupní hodnota.
      :return: Hodnota ``datetime`` s časovou zónou, nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá žádnému podporovanému formátu.


.. py:class:: DateRangeImportField

   Importní pole pro hodnoty datového typu date range.

   **Metody:**

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _process_value()

      Převede řetězec ve formátu ``[YYYY-MM-DD, YYYY-MM-DD)`` na ``DateRange``.

      Obě meze musí být existující data a dolní mez musí být menší než horní mez.
      Shodné meze jsou odmítnuty, protože rozsah ``[d, d)`` uloží Postgres jako prázdný
      rozsah a formulář projektu takovou hodnotu nedokáže reprezentovat.

      :param value: Buňka importu ve tvaru ``[YYYY-MM-DD, YYYY-MM-DD)`` nebo ``None``/``nan``
          pro prázdnou hodnotu.
      :return: Hodnota ``DateRange`` nebo ``None`` pro prázdnou hodnotu.
      :raises ImportDataError: Vyvolá se, pokud hodnota neodpovídá formátu, některá z mezí
          není platné datum nebo dolní mez není menší než horní mez.


.. py:class:: LookupImportField

   Importní pole pro hodnoty odkazující na instanci jiného modelu (cizí klíč).

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``isinstance()``, ovlivňuje větvení podmínek.
      :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
      :param limit_choices_to: Parametr ``limit_choices_to`` ovlivňuje větvení podmínek.
      :param verbose_limit_choices_to: Čitelný název pole pro chyby ``limit_choices_to``.

      :raises ValueError: Vyvolá se s textem ``core_admin.LookupImportField.message.limit_choices_to_unsupported_model``.

   .. py:method:: clear_cache()

      Vyčistí cache vyhledaných FK záznamů v aktuálním kontextu.

      :return: Funkce nevrací žádnou hodnotu.

   .. py:method:: clear_records()

      Vyčistí seznam importovaných záznamů v aktuálním kontextu.

      :return: Funkce nevrací žádnou hodnotu.

   .. py:method:: set_records()

      Nastaví seznam dosud připravených importovaných záznamů pro aktuální kontext.

      :param records: Seznam záznamů dostupný pro FK lookup při validaci importu.
      :return: Funkce nevrací žádnou hodnotu.

   .. py:method:: get_records()

      Vrátí seznam importovaných záznamů dostupný v aktuálním kontextu.

      :return: Seznam záznamů nebo prázdný seznam, pokud ještě nebyl nastaven.

   .. py:method:: get_lookup_cache()

      Vrátí cache vyhledaných FK záznamů pro aktuální kontext.

      :return: Slovník s cache lookup výsledků.

   .. py:method:: instance_value()

      Provádí operaci instance value.

      :return: Vrací atribut objektu.

   .. py:method:: _get_record_lookup_value()

      Vrátí hodnotu atributu z importovaného záznamu i pro lookup cesty s oddělovačem ``__``.

      :param record: Parametr ``record`` předává se do volání ``getattr()``.
      :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.

      :return: Vrací hodnotu atributu nebo ``None``, pokud cestu nelze vyhodnotit.

   .. py:method:: _get_cache_key()

      Sestaví klíč pro sdílenou cache vyhledaných instancí.

      :param model_class: Třída modelu použitá pro lookup.
      :param lookup_field_name: Název lookup pole.
      :param value: Vyhledávaná hodnota.
      :return: N-tice použitelná jako klíč cache.

   .. py:method:: _check_limit_choices_to()

      Ověří limit choices to.

      :param record: Parametr ``record`` předává se do volání ``all()``, ``getattr()``, ovlivňuje větvení podmínek.
      :return: Vrací výsledek ověření nebo validačního pravidla.

      :raises ImportDataLimitChoicesError: Vyvolá se při splnění podmínky ``not all((getattr(record, k).pk == v for k, v in self.limit_choices_to.items()))``.

   .. py:method:: _process_value()

             Provádí operaci process value.

             Ověří existenci hodnoty v databázi nebo v importovaných záznamech a vrátí odpovídající záznam.
             Pokud referencovaný záznam neexistuje a lookup je omezen přes ``nazev_heslare``,
             vyvolá ImportDataMissingHeslarValueError; jinak ImportDataMissingReferencedValueError.

      :param value: Parametr ``value`` předává se do volání ``str()``, ``len()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataMissingHeslarValueError: Vyvolá se, pokud hodnota neodpovídá hesláři určenému omezením ``nazev_heslare``.
      :raises ImportDataMissingReferencedValueError: Vyvolá se v ostatních případech, kdy referencovaný záznam nebyl nalezen.


.. py:class:: RuianLookupImportField

   Rozšíření LookupImportField pro import dat z RUIAN. Odstraní prefix "ruian-" a převede hodnotu na integer.


.. py:class:: VazbaLookupImportField

   Importní pole pro referencované modely přes vazbu (relaci). Relace je 1:1 místo 1:N.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``__init__()``.
      :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
      :param read_field_name: Textový název nebo klíč ``read_field_name`` používaný v rámci operace.

   .. py:method:: _process_value()

      Dohledá odkazovaný záznam podle identifikátoru a připraví jeho vazbu (``read_field_name``).

      Identifikátor části dokumentu i komponenty dokumentu vrátí ``get_record_from_ident`` jako dokument,
      proto se část dokumentu dohledává zvlášť. Záznam, který v databázi není, se hledá mezi dřívějšími
      řádky téže dávky (``_get_relation_from_batch``).

      :param value: Identifikátor odkazovaného záznamu, nebo ``None`` pro prázdnou buňku.
      :return: Původní identifikátor, nebo ``None`` pro prázdnou buňku.
      :raises ImportDataMissingReferencedValueError: Pokud odkazovaný záznam neexistuje nebo identifikátor
          patří záznamu jiného typu (např. komponentě místo části dokumentu).

   .. py:method:: _get_relation_from_batch()

      Vrátí vazbu záznamu, který v databázi není, ale vkládá ho dřívější řádek téže importní dávky.

      Vazba takového záznamu vznikne až při jeho uložení v datové fázi. U pole s určenými modely
      (``lookup_model_class_list``) ji proto zastoupí neuložená instance, jejíž chybějící primární klíč
      validace modelu přeskočí; nikdy se neukládá, datová fáze řádek mapuje znovu podle identifikátoru.

      :param value: Identifikátor odkazovaného záznamu.
      :return: Vazba nalezeného záznamu, nebo její neuložený zástupce.
      :raises ImportDataMissingReferencedValueError: Pokud záznam povoleného typu v dávce není nebo jeho vazba
          ještě neexistuje a pole nemá určené modely.


.. py:class:: GeomImportField

   Importní pole pro geometrické hodnoty.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param srid: Souřadnicový systém, ve kterém je geometrie uložena.
      :param dim: Počet rozměrů sloupce v databázi; 3 má jen výškový bod (``VyskovyBod.geom``).

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací výsledek volání ``getattr()``.

   .. py:method:: _process_value()

             Provádí operaci process value.

             Převede řetězec na objekt GEOSGeometry. Pokud převod selže, nebo geometrie nemá stejný počet rozměrů
             jako sloupec v databázi, vyvolá ImportDataError.

      :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``GEOSGeometry()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataError: Vyvolá se v konkrétních chybových větvích této funkce.


.. py:class:: GenericForeignKeyImportField

   Importní pole pro generický cizí klíč.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param lookup_model_classes: Parametr ``lookup_model_classes`` předává se do volání ``__init__()``.
      :param lookup_field_name: Textový název nebo klíč ``lookup_field_name`` používaný v rámci operace.
      :param serialized_attribute: Parametr ``serialized_attribute`` slouží jako vstup pro logiku funkce ``__init__``.

   .. py:method:: serialized_value()

      Provádí operaci serialized value.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``getattr()``, atribut objektu.

   .. py:method:: _process_value()

      Vyhledá objekt generického cizího klíče v databázi a vrátí původní identifikátor.

      Model instanci ukládá do ``self._instance_value`` — stejný kontrakt jako ``LookupImportField``.
      Původní identifikátor (string nebo int) se vrací jako návratová hodnota, čímž je zachován
      LSP kontrakt s rodičovskou třídou.

      :param value: Identifikátor záznamu — string ve formátu ``"<prefix>-<číslo>"`` nebo číslo.
      :return: Původní identifikátor po případné konverzi na int.
      :raises ImportDataMissingReferencedValueError: Vyvolá se, pokud hodnota není nalezena v žádném z modelů.
      :raises ImportDataError: Vyvolá se, pokud textová hodnota nemá tvar ``<prefix>-<číslice>`` nebo ``<číslice>``.


.. py:class:: ImportModelMapper

   Základní třída pro hromadný import dat. Načítá data z importovaného souboru,

   předzpracovává hodnoty podle cílového pole a vytváří záznamy.

   Kontrakt read-only během validace: ve validační fázi
   (``cron.tasks.run_data_import_validation``) se metody mapperu ``map``,
   ``check_required_fields``, ``import_validation`` a ``create_records`` používají výhradně
   read-only. ``create_records`` staví in-memory objekty pouze pro serializaci a nesmí volat
   ``save()``/``delete()`` ani jinak měnit databázi či externí úložiště (Fedora). Kontrakt je
   vynucen dokumentací a testy, nikoli runtime guardem.

   **Metody:**

   .. py:method:: register()

      Dekorátor pro registraci třídy mapperu pod daným klíčem souboru.

      :param file_key: Klíč (název souboru bez přípony), pod kterým se mapper registruje.
      :return: Vrací dekorátor přijímající třídu mapperu.

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param value_dict: Kolekce nebo datová struktura `value_dict` zpracovávaná touto funkcí.

   .. py:method:: get_import_data_mapper_dict()

      Vrátí slovník mapující názvy importních souborů na příslušné třídy mapperů.

      :return: Vrací slovník registrovaných mapperů.

   .. py:method:: get_import_data_mapper()

      Vrátí třídu mapperu odpovídající zadanému názvu souboru (bez přípony).

      :param file_name: Parametr ``file_name`` se předává do volání ``get()``, pracuje se s atributy ``split``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``get()``.

      :raises ImportDataUnsupportedFilesError: Vyvolá se, pokud souboru neodpovídá žádný registrovaný mapper.

   .. py:method:: get_file_name_for_mapper()

      Vrátí název souboru odpovídající zadané třídě mapperu.

      :param mapper_class: Třída mapperu, podle které se vyhledá odpovídající název souboru.

   .. py:method:: get_mapping()

      Vrátí slovník mapování polí pomocí metody map_field.

      :param include_primary_key: Parametr ``include_primary_key`` ovlivňuje větvení podmínek.
      :return: Vrací výsledek operace.

   .. py:method:: load_record_from_db()

      Načte aktuální podobu záznamu z databáze podle jeho primárního klíče.

      Načítá model záznamu, ne ``model_class`` mapperu: doplňkový záznam (např. ``Akce``) sdílí primární
      klíč s hlavním záznamem a podle ``model_class`` by se načetl hlavní záznam.

      :param record: Instance modelu, jejíž aktuální stav má být z databáze znovu načten.
      :return: Nalezený záznam z databáze, jinak ``None`` při chybě nebo nepodporovaném primárním klíči.

   .. py:method:: _get_filter_kwargs_primary_key()

      Vrátí slovník s názvem (názvy) a hodnotou (hodnotami) primárního klíče pro filtrování.

      :return: Vrací hodnotu typu ``dict | None``; podle větve může jít o: None, slovník, hodnotu podle větve zpracování.

   .. py:method:: _parse_primary_key()

             Zpracuje primary key.

      :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``match()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataIncorrectPrimaryKeyFormatError: Vyvolá se při splnění podmínky ``match``.

   .. py:method:: _parse_primary_key_custom_prefix()

             Zpracuje primary key custom prefix.

      :param value: Parametr ``value`` předává se do volání ``isinstance()``, ``int()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param prefix: Číselná hodnota ``prefix`` použitá při výpočtu nebo transformaci.
      :return: Výstup funkce odpovídající implementované logice.

      :raises ImportDataIncorrectPrimaryKeyFormatError: Vyvolá se, pokud ``value`` neodpovídá formátu ``{prefix}-<číslo>``.

   .. py:method:: map_field()

      Namapuje pole modelu na odpovídající instanci BaseImportField nebo její podtřídy.

      :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``BaseImportField()``, výsledek volání ``IntegerImportField()``, výsledek volání ``PositiveIntegerImportField()``.
      :raises ImportDataError: Vyvolá se v konkrétních chybových větvích této funkce.

   .. py:method:: _import_field_for_model_field()

      Vrátí instanci importního pole odpovídající typu pole ``field_name`` v ``model_class``.

      :param model_class: Modelová třída, na které se pole hledá.
      :param field_name: Název pole modelu.
      :return: Instance ``BaseImportField`` nebo její podtřídy, případně ``None`` pro ``ForeignKey``.
      :raises ImportDataError: Pokud typ pole není podporován.

   .. py:method:: is_field_required()

      Určí, zda field required.

      :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.
      :return: Vrací výsledek ověření nebo validačního pravidla.

   .. py:method:: create_records()

      Vytvoří instanci záznamu nebo více instancí modelů připravených k uložení do databáze.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``ImportDataError()``, ovlivňuje větvení podmínek.
      :return: Nově vytvořená hodnota připravená touto funkcí.

      :raises ImportDataError: Vyvolá se při splnění podmínky ``performed_action not in (ImportDataAdminForm.PERFORMED_ACTION_INSERT, ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFO``.

   .. py:method:: validate_batch_ordering()

      Ověří, že záznamy v dávce nejsou v pořadí, které by způsobilo dopřednou referenci v self-join poli.

      Výchozí implementace neprovádí žádnou kontrolu. Podtřídy s self-join FK polem
      tuto metodu přepíší a vyvolají ``ImportDataBatchOrderingError`` při nalezení porušení.

      :param payloads: Seznam surových řádkových slovníků ze CSV souboru v původním pořadí.
      :raises ImportDataBatchOrderingError: Vyvolá se při nalezení dopředné reference.

   .. py:method:: _check_duplicate_key_in_batch()

      Odmítne řádek, jehož záznam už vkládá nebo maže dřívější řádek téže importní dávky.

      Validace ověřuje existenci záznamu v nezměněné DB, takže opakovaný řádek téhož klíče
      by prošel a selhal až při importu: druhý DELETE skončí ``DoesNotExist`` a odvolá celou
      datovou transakci, druhý INSERT u modelu s přirozeným primárním klíčem (např.
      ``HeslarDatace.obdobi``) první záznam tiše přepíše, protože ``save()`` s existujícím pk
      provede UPDATE. Klíčem je rozparsovaný primární klíč (filtrační podmínky), nikoli text
      řádku, takže ``vedo-13253`` a ``vedo-013253`` jsou tentýž záznam.

      :param performed_action: Prováděná importní akce; kontrolují se akce z ``BATCH_UNIQUE_ACTIONS``.
      :param filter_kwargs: Rozparsované filtrační podmínky primárního klíče; ``None`` nebo prázdná
          část klíče (klíč se generuje až při importu) kontrolu vypne.
      :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; ``None`` kontrolu vypne.
      :raises ImportDataDuplicateInBatchError: Pokud týž záznam zpracovává už dřívější řádek dávky.

   .. py:method:: import_validation()

      Provede validaci na základě primárního klíče. Při insertu záznam nesmí existovat,

      při updatu a mazání musí existovat. Při insertu a mazání se navíc nesmí týž záznam opakovat
      v jedné dávce. Vrátí slovník s primárními klíči, nebo vyvolá ImportDataIntegrityError.
      Při insertu se existence ověřuje jen u klíče, který insert zapisuje (složený klíč nebo pole
      v ``get_mapping``); umělý klíč (např. ``id``) insert ignoruje a databáze přidělí nový.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``ImportDataIntegrityError()``, ovlivňuje větvení podmínek.
      :param args: Dodatečné poziční argumenty zachované kvůli jednotné signatuře, metoda je nepoužívá.
      :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; pokud je předána,
          detekuje opakovaný INSERT nebo DELETE téhož záznamu v rámci jednoho importu.
      :param kwargs: Dodatečné pojmenované argumenty zachované kvůli jednotné signatuře, metoda je nepoužívá.
      :return: Vrací výsledek operace.

      :raises ImportDataIntegrityError: Vyvolá se při splnění podmínky ``performed_action == ImportDataAdminForm.PERFORMED_ACTION_INSERT and self.model_class.objects.filter(**self._get_filter_kwargs_primary_key())``; nebo při splnění podmínky ``performed_action in (ImportDataAdminForm.PERFORMED_ACTION_UPDATE, ImportDataAdminForm.PERFORMED_ACTION_DELETE) and (not self.model_class.obj``.
      :raises ImportDataDuplicateInBatchError: Vyvolá se, pokud týž záznam vkládá nebo maže už dřívější řádek dávky.

   .. py:method:: expected_column_set()

      Vrátí množinu sloupců CSV, které import třídy očekává při INSERT.

      Jsou to klíče ``get_mapping`` sjednocené se sloupci primárního klíče. Stejnou množinu používá
      ``_check_column_structure`` i kontrola souladu exportních dotazů kopie DB s importem
      (``core.db_copy.drift``, ověřená testem ``core.tests.test_db_copy_drift``).

      :param include_primary_key: Předává se do ``get_mapping``; výsledek na něm nezávisí, protože
          sloupce primárního klíče jsou v množině vždy.
      :return: Množina názvů sloupců.

   .. py:method:: _check_column_structure()

      Ověří column structure.

      :param performed_action: Parametr ``performed_action`` ovlivňuje větvení podmínek.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``set()``, ``get_mapping()``.
      :return: Vrací výsledek ověření nebo validačního pravidla.

      :raises ImportDataIncorrectStructureError: Vyvolá se při splnění podmínky ``missing_columns or excess_columns``.

   .. py:method:: map()

      Nejprve ověří strukturu sloupců souboru — při nesouladu vyvolá ImportDataIncorrectStructureError.

      Poté vrátí slovník s názvy polí jako klíči a instancemi BaseImportField s načtenými hodnotami jako hodnotami.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``_check_column_structure()``.
      :param instance_values: Parametr ``instance_values`` ovlivňuje větvení podmínek.
      :param serialize: Parametr ``serialize`` slouží jako vstup pro logiku funkce ``map``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``_check_column_structure()``, ``get_mapping()``.
      :return: Vrací výsledek operace.

   .. py:method:: _derived_columns()

      Vrátí sloupce, které mapper dopočítá sám, a proto v řádku nemusí být vyplněné.

      :return: Množina názvů sloupců; výchozí implementace vrací prázdnou.

   .. py:method:: check_required_fields()

      Ověří required fields; sloupce z ``_derived_columns`` nevyžaduje.

      :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``check_required_fields``.

      :raises ImportDataError: Vyvolá se, pokud je povinné pole prázdné (``is_empty_import_value``).

   .. py:method:: map_column_name_to_field_name()

      Provádí operaci map column name to field name.

      Převede název sloupce z importního souboru na název pole Django modelu.
      Používá se, pokud se název pole liší od názvu databázového sloupce.

      :param column_name: Textový název nebo klíč ``column_name`` používaný v rámci operace.

      :return: Vrací výsledek volání ``get()``.

   .. py:method:: create_relations()

      Vytvoří vazební záznamy pro Historie, Komponenty a Soubory, pokud ještě neexistují.

      :param instance: Parametr ``instance`` předává se do volání ``getattr()``, pracuje se s atributy ``historie``, ``soubory``, ovlivňuje větvení podmínek.

   .. py:method:: record_postprocessing()

      Provádí operaci record postprocessing.

      :param record: Parametr ``record`` vstupuje do návratové hodnoty.
      :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``record_postprocessing``.
      :param fedora_transaction: Parametr ``fedora_transaction`` slouží jako vstup pro logiku funkce ``record_postprocessing``.

      :return: Vrací proměnná ``record``.

   .. py:method:: fedora_update_targets()

      Vrátí cíle pro následnou aktualizaci ve Fedoře odvozené z navázaných záznamů.

      :param record: Záznam, po jehož změně se mají vyhledat dotčené objekty s ``ident_cely``.
      :return: Množina dvojic ``(třída, primární_klíč)`` pro záznamy, které mají být ve Fedoře aktualizovány.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí výchozí seznam záznamů, jejichž ``ident_cely`` se má po změně přegenerovat.

      :param record: Záznam zpracovávaný importem.
      :return: Seznam obsahující přímo ``record`` pro modely s metadaty, jinak prázdný seznam.

   .. py:method:: get_record_history()

      Určí výchozí cíl pro zápis historie importované změny.

      :param record: Záznam, pro který se má najít objekt určený pro historii.
      :return: ``None``, pokud mapper nemá definovaný konkrétní cílový objekt historie.

   .. py:method:: get_related_update_targets()

      Vrátí další záznamy, kterých se import záznamu dotkl mimo ``get_record_history``.

      Datová fáze je zařadí mezi cíle historie i Fedory, např. původní archeologický záznam
      při přesunu ADB na dokumentační jednotku jiného záznamu.

      :param record: Záznam zpracovaný importem (instance po ``record_postprocessing``).
      :return: Seznam dotčených záznamů, výchozí implementace vrací prázdný seznam.

   .. py:method:: before_record_delete()

      Připraví smazání záznamu v datové fázi importu těsně před voláním ``record.delete()``.

      Slouží mapperům, jejichž záznam kaskádně maže objekty se signály volajícími Fedoru; takové objekty
      je nutné smazat explicitně s transakcí importu. Výchozí implementace nedělá nic.

      :param record: Záznam, který se bude mazat.
      :param fedora_transaction: Transakce Fedory pro mazání, kterou datová fáze nastaví i mazanému záznamu.

   .. py:method:: after_record_change()

      Zpracuje důsledky uložení nebo smazání záznamu v datové fázi importu, hned po ``save()``/``delete()``.

      Výchozí implementace nedělá nic.

      :param record: Uložený nebo smazaný záznam.

   .. py:method:: validate_model_records()

      Ověří záznamy řádku sestavené ``create_records`` proti pravidlům modelu a databáze.

      U INSERT a UPDATE kontroluje jen pole, která řádek nastavuje: ``null`` u povinných polí a validátory pole
      včetně délky (bez ``blank`` a ``choices``), check a unique constrainty proti DB (``validate_constraints``, ``validate_unique``)
      a unikátnost v rámci dávky. Constrainty se u UPDATE ověřují proti výslednému stavu záznamu.
      U DELETE odmítne záznam, na který odkazuje ``RESTRICT``/``PROTECT`` vazba, pokud odkazující záznam
      nesmaže dřívější řádek dávky, a záznam, který dřívější řádek smaže spolu s jeho rodičem.
      Metoda jen čte, databázi nemění.

      :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
      :param performed_action: Typ prováděné operace importu.
      :param batch_state: Stav sdílený řádky dávky: ``unique_keys`` (klíče unikátních hodnot s primárním klíčem
          záznamu, který je nastavil), ``deleted`` (množina dvojic ``(model, pk)`` mazaných dřívějšími řádky),
          ``cascaded`` (ty z nich, které zmizí jen jako následek smazání jiného záznamu) a ``written_keys``
          (poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky). Chybějící ``cascaded``
          a ``written_keys`` se založí.
      :raises ImportDataCascadeDeletedInBatchError: Vyvolá se u DELETE, pokud záznam smaže už dřívější řádek dávky
          spolu s jeho rodičem; datová fáze by ho už nenašla.
      :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu, opakuje unikátní hodnotu
          v dávce nebo ho nelze smazat kvůli odkazujícím záznamům.

   .. py:method:: _validate_record_fields()

      Spustí validaci modelu na polích, která nastavuje importovaný řádek.

      Vazební pole se kontrolují jen na povinnost (existenci odkazovaného záznamu ověřují importní pole
      a záznam vytvářený v téže dávce ještě nemá primární klíč). Primární klíč ověřuje ``import_validation``.
      Pravidla modelu nad vazbou na záznam z téže dávky se přeskočí: jeho chybějící primární klíč by se
      vyhodnotil jako NULL (např. ``akce_typ_check`` u projektové akce s projektem z dávky). Hlídá je
      databáze při uložení.
      U existujícího záznamu se check a unique constrainty, jejichž některé pole řádek nastavuje, ověřují celé:
      pole, která v řádku chybí, mají hodnotu z databáze (částečný UPDATE). U nového záznamu se constraint
      s chybějícím polem přeskočí, protože hodnotu může doplnit až datová fáze.

      :param record: Instance modelu sestavená z řádku.
      :param row_fields: Názvy polí modelu, které řádek nastavuje.
      :param batch_unique_keys: Klíče unikátních hodnot z dřívějších řádků dávky s primárním klíčem záznamu, který
          je nastavil; doplní se o klíče záznamu. Tentýž existující záznam může hodnotu v dávce zopakovat.
      :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky,
          klíčované ``(model, pole, pk)``; doplní se o hodnoty záznamu. Hodnota v DB, kterou její držitel
          dřívějším řádkem změnil na jinou, se nepočítá jako obsazená, protože datová fáze ukládá řádky
          ve stejném pořadí.
      :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu nebo opakuje unikátní hodnotu.

   .. py:method:: _get_fields_sharing_constraint()

      Vrátí pole všech check a unique constraintů modelu, které obsahují některé ze zadaných polí.

      :param model_class: Model, jehož ``unique_together`` a ``constraints`` se procházejí.
      :param field_names: Názvy polí, která nastavuje importovaný řádek.
      :return: Názvy polí dotčených constraintů včetně těch zadaných, která v nich jsou.

   .. py:method:: _held_only_by_released_values()

      Zjistí, zda unikátní hodnotu záznamu v DB nedrží nikdo, koho dřívější řádek dávky nezměnil na jinou hodnotu.

      Držitel hodnoty se nepočítá, pokud ``batch_written_keys`` ukazuje, že ho dřívější řádek změnil na jinou
      hodnotu. Sám validovaný záznam se mezi držiteli nehledá.

      :param record: Validovaná instance modelu.
      :param model_class: Model, ve kterém platí unikátnost (u zděděných polí rodič ``record``).
      :param field_names: Názvy polí unikátní kontroly.
      :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
      :return: ``True``, pokud hodnotu v DB drží jen záznamy uvolněné dřívějšími řádky nebo nikdo, jinak ``False``.

   .. py:method:: _conflicts_only_with_released_values()

      Zjistí, zda unikátní hodnoty záznamu v DB drží jen záznamy, které dřívější řádek dávky změnil na jinou hodnotu.

      Volá se jen po chybě ``validate_unique``. Prochází stejné kontroly jako ``validate_unique``; kontroly
      ``unique_for_date`` neumí posoudit, proto u nich vrací ``False``.

      :param record: Validovaná instance modelu.
      :param exclude: Pole vyloučená z kontrol, stejná jako u ``validate_unique``.
      :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
      :return: ``True``, pokud každou kolizi s DB uvolnil dřívější řádek dávky, jinak ``False``.

   .. py:method:: _constraints_conflict_only_with_released_values()

      Zjistí, zda všechny porušené constrainty záznamu jsou unikátní a drží je jen uvolněné hodnoty.

      Volá se jen po chybě ``validate_constraints``, která hlásí i check a podmíněné či výrazové constrainty.
      Proto se constrainty ověří jednotlivě a vynechá se jen ``UniqueConstraint`` nad poli bez podmínky; každé
      jiné porušení (včetně ``CheckConstraint``) znamená ``False``.

      :param record: Validovaná instance modelu.
      :param exclude: Pole vyloučená z kontrol, stejná jako u ``validate_constraints``.
      :param batch_written_keys: Poslední unikátní hodnoty existujících záznamů změněných dřívějšími řádky dávky.
      :return: ``True``, pokud každý porušený constraint je unikátní a jeho kolizi uvolnil dřívější řádek dávky.

   .. py:method:: _validate_record_deletion()

      Simuluje smazání záznamu (Django ``Collector``) a odmítne ho, pokud mu brání odkazující záznamy.

      Odkazující záznam nevadí, pokud ho smaže dřívější řádek dávky (přímo nebo kaskádou); datová fáze
      zpracovává řádky ve stejném pořadí jako validace.

      :param record: Instance modelu, která se má smazat.
      :param batch_deleted: Dvojice ``(model, pk)`` mazané dřívějšími řádky; doplní se o záznamy tohoto řádku.
      :param batch_cascaded: Dvojice ``(model, pk)`` smazané jen jako následek smazání jiného záznamu; doplní se
          o záznamy, které databáze nebo signály smažou spolu s ``record``.
      :raises ImportDataError: Vyvolá se, pokud na záznam odkazuje ``RESTRICT``/``PROTECT`` vazba
          ze záznamu, který dávka dříve nesmaže.

   .. py:method:: _get_collected_keys()

      Vrátí záznamy, které smaže databázová kaskáda nasbíraná v ``collector``.

      :param collector: Django ``Collector`` po volání ``collect``.
      :return: Množina dvojic ``(model, pk)``.

   .. py:method:: _get_records_deleted_by_signals()

      Vrátí záznamy, které při mazání smažou signály modelů nebo import, a ``Collector`` je proto nenajde.

      Odpovídá signálům ``pre_delete``/``post_delete`` v aplikacích ``arch_z``, ``core``, ``dj``, ``dokument``,
      ``ez``, ``pas``, ``pian`` a ``uzivatel`` a metodě ``before_record_delete`` mapperů (části dokumentů
      archeologického záznamu); při jejich změně je nutné upravit i tuto metodu.

      :param deleted_instances: Mazané instance podle modelu (``Collector.data``).
      :param deleted_keys: Dvojice ``(model, pk)`` smazané tímto a dřívějšími řádky; rozhodují o osiření PIANu.
      :return: Instance mazané signály nebo importem (části dokumentů, komponenty, soubory, osiřelé PIANy
          a vazby historie).


.. py:class:: GeometryTransformMixin

   Mixin pro mappery s geometrickými poli. Při insertu i updatu zajišťuje konverzi mezi souřadnicovými systémy:

   WGS84 (SRID 4326) → S-JTSK (SRID 5514) a naopak. Zdrojem pravdy je geometrie v systému daném polem
   ``geom_system``; odvozená geometrie se vždy přepočítá, aby update nemohl způsobit nesoulad v souřadnicích.

   **Metody:**

   .. py:method:: _transform_geometry()

      Převede geometrii na WKT a provede transformaci mezi souřadnicovými systémy.

      :param value: Geometrie jako WKT string nebo ``GEOSGeometry``.
      :param transform_function: Funkce ``transform_geom_to_sjtsk`` nebo ``transform_geom_to_wgs84``.
      :return: Dvojice ``(převedený WKT, bool zda transformace uspěla)``.

   .. py:method:: _get_geometry_db_record()

      Vrátí existující záznam z databáze, ze kterého se při updatu doplní geometrické hodnoty
      chybějící v importovaném souboru (``geom``, ``geom_sjtsk``, ``geom_system``).

      :return: Instance modelu s geometrickými poli, nebo ``None``, pokud záznam neexistuje.

   .. py:method:: _geometry_target_model()

      Vrátí model, jehož pole ``geom_system`` je zdrojem výchozí hodnoty, když geometrický
      záznam v databázi ještě neexistuje (viz ``transform_geometries``). Výchozí implementace
      vrací ``model_class`` — mappery, kde geometrii nese jiný model (např. ``DokumentMapper``
      → ``DokumentExtraData``), musí tuto metodu přetížit stejně jako ``_get_geometry_db_record``.

      :return: Třída modelu s polem ``geom_system``.

   .. py:method:: transform_geometries()

      Zajistí konzistenci dvojice ``geom``/``geom_sjtsk`` podle ``geom_system``. Při insertu se odvozená
      geometrie dopočítá z hodnot v souboru; při updatu se hodnoty chybějící v souboru doplní
      z existujícího záznamu v databázi a odvozená geometrie se přepočítá.

      :param mapping_dict: Slovník mapovaných hodnot řádku; může být doplněn o přepočtenou geometrii.
      :param performed_action: Prováděná akce importu (INSERT/UPDATE/DELETE).

      :return: Vrací proměnná ``mapping_dict``.


.. py:class:: MultipleClassImportModelMapper

   Základní třída pro mappery importující data do více modelů najednou.

   **Metody:**

   .. py:method:: _field_to_model()

      Sestaví mapování ``field_name -> model_class`` na základě ``cls.fields``, ``cls.foreign_key_fields``
      a ``cls.classes``. Slouží k tomu, aby typově korektní importní pole bylo zvoleno i tehdy,
      když jeden mapper pokrývá více modelů.

   .. py:method:: map_field()

      Najde správný model pro ``field_name`` napříč všemi modely mapperu a vrátí
      odpovídající importní pole. Pole z ``lookup_fields_mapping`` má přednost.

      :param field_name: Název sloupce importovaného souboru.
      :return: Instance ``BaseImportField`` nebo její podtřídy.

   .. py:method:: import_validation()

      Ověří existenci více-modelového záznamu podle ``ident_cely`` hlavního archeologického záznamu.

      :param performed_action: Typ prováděné operace importu.
      :param args: Další poziční argumenty předané nadřazené implementaci.
      :param seen_in_batch: Množina klíčů záznamů již zpracovaných řádků dávky; pokud je předána,
          detekuje opakovaný INSERT nebo DELETE téhož ``ident_cely`` v rámci jednoho importu.
      :param kwargs: Další klíčové argumenty předané nadřazené implementaci.
      :return: Slovník filtračních podmínek pro dohledání cílového záznamu.
      :raises ImportDataIntegrityError: Vyvolá se, pokud záznam při insertu již existuje nebo při updatu či mazání chybí.
      :raises ImportDataDuplicateInBatchError: Vyvolá se, pokud týž ``ident_cely`` vkládá nebo maže už dřívější řádek dávky.

   .. py:method:: _get_filter_kwargs_primary_key()

      Vrací filter kwargs primary key.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: create_records()

      Vytvoří records. v aplikaci.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ovlivňuje větvení podmínek.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: is_field_required()

      Určí, zda field required.

      :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.
      :return: Vrací výsledek ověření nebo validačního pravidla.


.. py:class:: HeslarMapper

   Mapovač pro model Heslar.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.


.. py:class:: HeslarDataceMapper

   Mapovač pro model HeslarDatace.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí heslářové období navázané na importovanou dataci.

      :param record: Záznam ``HeslarDatace`` po importu.
      :return: Seznam s objektem ``obdobi``, jehož identifikátor se má případně aktualizovat.


.. py:class:: HeslarDokumentTypMaterialMapper

   Mapovač pro model HeslarDokumentTypMaterial.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.


.. py:class:: HeslarHierarchieMapper

   Mapovač pro model HeslarHierarchie.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: validate_batch_ordering()

      Ověří, že ``heslo_nadrazene`` a ``heslo_podrazene`` každého záznamu existují v DB
      nebo v záznamech validovaných dříve ve stejné dávce (např. nové Heslar ze souboru ``heslar.csv``).

      :param payloads: Seznam slovníků odpovídající řádkům souboru ``heslar_hierarchie.csv``.
      :raises ImportDataBatchOrderingError: Vyvolá se, pokud referencovaný Heslar neexistuje
          v DB ani v záznamy dávky zpracovaných před tímto souborem.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí oba heslářové uzly propojené importovanou hierarchií.

      :param record: Záznam ``HeslarHierarchie`` po importu.
      :return: Seznam nadřazeného a podřazeného hesla.


.. py:class:: HeslarOdkazMapper

   Mapovač pro model HeslarOdkaz.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí heslo navázané na importovaný externí odkaz hesláře.

      :param record: Záznam ``HeslarOdkaz`` po importu.
      :return: Seznam s heslem, jehož metadata mohou být změnou odkazu dotčena.


.. py:class:: OrganizaceMapper

   Mapovač pro model Organizace.

   **Metody:**

   .. py:method:: _normalize_organization_identifier()

      Vrátí prázdný identifikátor organizace jako ``None``, jinak text beze změny.

   .. py:method:: __init__()

      Normalizuje explicitní prázdnou vazbu ``soucast`` před zpracováním lookup pole.

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: validate_batch_ordering()

      Ověří dopředné reference a cykly na cestách dotčených změnami v dávce.

      Pro kontrolu cyklů se sestaví výsledný graf z databáze a importovaných řádků, ale
      procházejí se pouze změněné vztahy a jejich dosažitelní předci. Nesouvisející
      historický cyklus proto import neblokuje. Prázdná hodnota ``soucast`` při
      aktualizaci vztah výslovně odstraní.

      :param payloads: Seznam surových řádkových slovníků ze CSV souboru v původním pořadí.
      :param performed_action: Akce importu; při ``DELETE`` se hierarchie nemění.
      :raises ImportDataBatchOrderingError: Vyvolá se, pokud je ``soucast`` dopředná reference.
      :raises ImportDataOrganizationCycleError: Vyvolá se, pokud výsledný graf obsahuje cyklus.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí přímo importovanou organizaci jako cíl pro následné aktualizace.

      :param record: Záznam ``Organizace`` po importu.
      :return: Jednoprvkový seznam obsahující importovanou organizaci.


.. py:class:: OsobaMapper

   Mapovač pro model Osoba.


.. py:class:: ProjektMapper

   Mapovač pro model Projekt.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: map()

             Provádí operaci map.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
      :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
      :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: get_record_history()

      Vrátí projekt jako cíl pro zápis historie.

      :param record: Importovaný záznam ``Projekt``.
      :return: Přímo předaný projekt.


.. py:class:: ProjektKatastrMapper

   Mapovač pro model ProjektKatastr.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí projekt navázaný na importovanou vazbu ke katastru.

      :param record: Záznam ``ProjektKatastr`` po importu.
      :return: Seznam s projektem, jehož identifikátor je potřeba zohlednit.

   .. py:method:: get_record_history()

      Vrátí projekt související s importovanou vazbou na katastr.

      :param record: Záznam ``ProjektKatastr`` po importu.
      :return: Projekt, do jehož historie má být změna propsána.


.. py:class:: ProjektOznamovatelMapper

   Mapovač pro model Oznamovatel.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí projekt, k němuž patří importovaný oznamovatel.

      :param record: Záznam ``Oznamovatel`` po importu.
      :return: Seznam s navázaným projektem.

   .. py:method:: get_record_history()

      Vrátí projekt jako cíl pro historii změn oznamovatele.

      :param record: Záznam ``Oznamovatel`` po importu.
      :return: Projekt, k němuž se oznamovatel vztahuje.


.. py:class:: SamostatnyNalezMapper

   Mapovač pro model SamostatnyNalez.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: map()

             Provádí operaci map.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
      :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
      :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí samostatný nález a jeho projekt pro návaznou aktualizaci identifikátorů.

      :param record: Záznam ``SamostatnyNalez`` po importu.
      :return: Seznam obsahující nález a případně jeho projekt.

   .. py:method:: get_record_history()

      Vrátí samostatný nález jako cíl pro historii změn.

      :param record: Záznam ``SamostatnyNalez`` po importu.
      :return: Přímo předaný nález.


.. py:class:: ArcheologickyZaznamDeletionMixin

   Mixin pro mappery akcí a lokalit, který před smazáním archeologického záznamu smaže navázané záznamy.

   **Metody:**

   .. py:method:: before_record_delete()

      Smaže záznamy navázané na archeologický záznam s transakcí importu, stejně jako mazání v aplikaci.

      Maže dokumentační jednotky, externí odkazy a části dokumentů; samotné dokumenty zůstávají.

      Kaskádně mazané záznamy nemají transakci Fedory, kterou jejich signály potřebují. Signál dokumentační
      jednotky by navíc hledal vazbu komponent, kterou už smazal signál archeologického záznamu. Metadata
      mazaného archeologického záznamu se neaktualizují.

      :param record: Mazaný ``ArcheologickyZaznam``, ``Akce`` nebo ``Lokalita``; navázané záznamy se mažou
          jen u archeologického záznamu.
      :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.


.. py:class:: ArcheologickyZaznamAkceMapper

   Mapovač pro modely ArcheologickyZaznam a Akce.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: import_validation()

      Ověří existenci archeologického záznamu a konzistenci typu akce s projektem.

      :param performed_action: Typ prováděné operace importu.
      :param args: Další poziční argumenty předané nadřazené implementaci.
      :param kwargs: Další klíčové argumenty předané nadřazené implementaci.
      :return: Slovník filtračních podmínek pro dohledání cílového záznamu.
      :raises ImportDataError: Vyvolá se, pokud ``typ`` a ``projekt`` porušují ``akce_typ_check``.

   .. py:method:: record_postprocessing()

      Provádí operaci record postprocessing.

      :param record: Parametr ``record`` předává se do volání ``isinstance()``, ``record_postprocessing()``, pracuje se s atributy ``typ_zaznamu``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param performed_action: Parametr ``performed_action`` předává se do volání ``record_postprocessing()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``record_postprocessing()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``record_postprocessing()``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí archeologický záznam a projekt dotčené akce podle typu importovaného objektu.

      :param record: Záznam ``Akce`` nebo ``ArcheologickyZaznam`` po importu.
      :return: Seznam souvisejícího archeologického záznamu a projektu.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam, do jehož historie se změna akce zapisuje.

      :param record: Záznam ``Akce`` nebo ``ArcheologickyZaznam`` po importu.
      :return: Archeologický záznam odpovídající importované akci.


.. py:class:: LokalitaMapper

   Mapovač pro modely ArcheologickyZaznam a Lokalita.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: record_postprocessing()

      Provádí operaci record postprocessing.

      :param record: Parametr ``record`` předává se do volání ``isinstance()``, ``record_postprocessing()``, pracuje se s atributy ``typ_zaznamu``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param performed_action: Parametr ``performed_action`` předává se do volání ``record_postprocessing()``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``record_postprocessing()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``record_postprocessing()``.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam navázaný na lokalitu.

      :param record: Záznam ``Lokalita`` nebo přímo ``ArcheologickyZaznam`` po importu.
      :return: Archeologický záznam, ke kterému se historie váže.


.. py:class:: AkceVedouciMapper

   Mapovač pro model AkceVedouci.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam akce, k níž je vedoucí navázán.

      :param record: Záznam ``AkceVedouci`` po importu.
      :return: Archeologický záznam nadřazené akce.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí archeologický záznam dotčený změnou vedoucího akce.

      :param record: Záznam ``AkceVedouci`` po importu.
      :return: Seznam s archeologickým záznamem navázané akce.


.. py:class:: ArcheologickyZaznamKatastrMapper

   Mapovač pro model ArcheologickyZaznamKatastr.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí archeologický záznam propojený s importovanou vazbou na katastr.

      :param record: Záznam ``ArcheologickyZaznamKatastr`` po importu.
      :return: Seznam s navázaným archeologickým záznamem.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam jako cíl pro historii vazby na katastr.

      :param record: Záznam ``ArcheologickyZaznamKatastr`` po importu.
      :return: Navázaný archeologický záznam.


.. py:class:: PianMapper

   Mapovač pro model Pian.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: map()

             Provádí operaci map.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
      :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
      :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _derived_columns()

      Vrátí sloupec geometrie v druhém systému, než určuje ``geom_system``; dopočte ho ``transform_geometries``.

      :return: Množina s názvem odvozeného sloupce, prázdná pro chybějící nebo neznámý ``geom_system``.

   .. py:method:: get_record_history()

      Vrátí přímo importovaný PIAN jako cíl pro historii.

      :param record: Záznam ``Pian`` po importu.
      :return: Přímo předaný záznam ``Pian``.


.. py:class:: DokumentacniJednotkaMapper

   Mapovač pro model DokumentacniJednotka.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: record_postprocessing()

      Provádí operaci record postprocessing.

      :param record: Parametr ``record`` předává se do volání ``vytvor_pian()``, pracuje se s atributy ``archeologicky_zaznam``, ``pian``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``record_postprocessing``.
      :param fedora_transaction: Parametr ``fedora_transaction`` předává se do volání ``vytvor_pian()``.

      :return: Vrací proměnná ``record``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí archeologický záznam navázaný na dokumentační jednotku.

      :param record: Záznam ``DokumentacniJednotka`` po importu.
      :return: Seznam s nadřazeným archeologickým záznamem.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam jako cíl pro historii dokumentační jednotky.

      :param record: Záznam ``DokumentacniJednotka`` po importu.
      :return: Archeologický záznam navázaný na dokumentační jednotku.


.. py:class:: AdbMapper

   Mapovač pro model Adb.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: import_validation()

      Ověří existenci záznamu a při UPDATE přesun ADB na jinou dokumentační jednotku.

      Cílová dokumentační jednotka nesmí mít ADB v databázi ani být cílem přesunu jiného řádku dávky.

      :param performed_action: Požadovaná importní akce.
      :param seen_in_batch: Množina klíčů již zpracovaných řádků dávky; ukládají se do ní cílové
          dokumentační jednotky přesunů ve tvaru ``("dokumentacni_jednotka", ident_cely)``.
      :param args: Další poziční argumenty předané bázové validaci.
      :param kwargs: Další pojmenované argumenty předané bázové validaci.
      :return: Slovník s podmínkou pro dohledání záznamu z bázové validace.
      :raises ImportDataError: Vyvolá se, pokud cílová dokumentační jednotka přesunu už ADB má.

   .. py:method:: validate_model_records()

      Ověří záznamy řádku; přesouvaný ADB ověří pod jeho původní dokumentační jednotkou.

      Dokumentační jednotka je primární klíč ADB. Po přiřazení cílové jednotky by kontrola unikátnosti
      nevyloučila původní řádek ADB a jeho ``ident_cely`` by hlásila jako duplicitní. Po dobu bázové
      validace se proto přesouvanému ADB vrátí původní jednotka a poté znovu cílová. Zda cílová jednotka
      nemá ADB, ověřuje ``import_validation``.

      :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
      :param performed_action: Typ prováděné operace importu.
      :param batch_state: Stav sdílený řádky dávky, viz ``ImportModelMapper.validate_model_records``.
      :raises ImportDataError: Vyvolá se, pokud záznam porušuje pravidlo modelu nebo opakuje unikátní hodnotu.

   .. py:method:: record_postprocessing()

      Při UPDATE se změnou dokumentační jednotky přesune ADB i jeho výškové body na novou jednotku.

      Dokumentační jednotka je primární klíč ADB, takže ``save()`` by místo přesunu vložil nový řádek.
      Klíč se proto změní hromadnou aktualizací (ADB i ``VyskovyBod.adb``) a ``save()`` pak aktualizuje
      přesunutý řádek. Původní archeologický záznam se uloží do ``previous_archeologicky_zaznam``.

      :param record: Importovaný záznam ``Adb`` načtený z databáze a doplněný hodnotami z importu.
      :param performed_action: Typ prováděné operace importu.
      :param fedora_transaction: Transakce Fedory datové fáze (nepoužívá se).
      :return: Záznam ``record``.

   .. py:method:: get_related_update_targets()

      Vrátí původní archeologický záznam přesunutého ADB, jinak prázdný seznam.

      :param record: Záznam ``Adb`` po ``record_postprocessing``.
      :return: Seznam s původním archeologickým záznamem, pokud se ADB přesunul na jiný záznam.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí ADB záznam a jeho nadřazený archeologický záznam pro aktualizaci identifikátorů.

      :param record: Záznam ``Adb`` po importu.
      :return: Seznam obsahující ADB záznam a archeologický záznam dokumentační jednotky.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam nadřazený importovanému ADB záznamu.

      :param record: Záznam ``Adb`` po importu.
      :return: Archeologický záznam propojený přes dokumentační jednotku.


.. py:class:: AdbVyskovyBod

   Mapovač pro model VyskovyBod.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí výškový bod nepřímo přes ADB záznam a jeho archeologický kontext.

      :param record: Záznam ``VyskovyBod`` po importu.
      :return: Seznam s ADB záznamem a nadřazeným archeologickým záznamem.

   .. py:method:: get_record_history()

      Vrátí archeologický záznam navázaný na importovaný výškový bod.

      :param record: Záznam ``VyskovyBod`` po importu.
      :return: Archeologický záznam dostupný přes navázaný ADB záznam.


.. py:class:: DokumentLetMapper

   Mapovač pro model Let.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.


.. py:class:: DokumentMapper

   Mapovač pro modely Dokument a DokumentExtraData.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: create_records()

      Vytvoří instanci Dokument a DokumentExtraData s vazbou na Dokument.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ovlivňuje větvení podmínek.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: map()

             Provádí operaci map.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``, ``transform_geometries()``, vstupuje do návratové hodnoty.
      :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
      :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _get_geometry_db_record()

      Vrátí ``DokumentExtraData`` navázaný na aktualizovaný dokument — geometrická pole
      u dokumentu nese tento záznam, nikoli samotný ``Dokument``.

      :return: Instance ``DokumentExtraData``, nebo ``None``, pokud záznam neexistuje.

   .. py:method:: _geometry_target_model()

      Geometrie dokumentu se ukládá do ``DokumentExtraData``, nikoli do ``Dokument``.

      :return: Třída ``DokumentExtraData``.

   .. py:method:: get_record_history()

      Vrátí dokument, do jehož historie se má změna propsat.

      :param record: Záznam ``Dokument`` nebo ``DokumentExtraData`` po importu.
      :return: Přímo dokument nebo dokument navázaný přes extra data.

   .. py:method:: before_record_delete()

      Před smazáním dokumentu smaže jeho části s transakcí importu, stejně jako mazání v aplikaci.

      Kaskádně mazaná část dokumentu nemá transakci Fedory a její signál by při aktualizaci navázaného
      archeologického záznamu nebo projektu selhal. Neidentifikovaná akce části se maže s potlačeným
      signálem, který by jinak po commitu zapsal metadata mazaného dokumentu.

      :param record: Mazaný ``Dokument`` nebo ``DokumentExtraData``; části se mažou jen u dokumentu.
      :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.


.. py:class:: DokumentAutorMapper

   Mapovač pro model DokumentAutor.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou pořadí nebo vazby autora.

      :param record: Záznam ``DokumentAutor`` po importu.
      :return: Seznam s navázaným dokumentem.

   .. py:method:: after_record_change()

      Po uložení nebo smazání vazby přepočítá snapshoty dokumentu.

      :param record: Uložená nebo smazaná vazba ``DokumentAutor``.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii vazby autora.

      :param record: Záznam ``DokumentAutor`` po importu.
      :return: Navázaný dokument.


.. py:class:: DokumentJazykMapper

   Mapovač pro model DokumentJazyk.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou jazykové vazby.

      :param record: Záznam ``DokumentJazyk`` po importu.
      :return: Seznam s navázaným dokumentem.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii jazykové vazby.

      :param record: Záznam ``DokumentJazyk`` po importu.
      :return: Navázaný dokument.


.. py:class:: DokumentOsobaMapper

   Mapovač pro model DokumentOsoba.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou osobní vazby.

      :param record: Záznam ``DokumentOsoba`` po importu.
      :return: Seznam s navázaným dokumentem.

   .. py:method:: after_record_change()

      Po uložení nebo smazání vazby přepočítá snapshoty dokumentu.

      :param record: Uložená nebo smazaná vazba ``DokumentOsoba``.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii osobní vazby.

      :param record: Záznam ``DokumentOsoba`` po importu.
      :return: Navázaný dokument.


.. py:class:: DokumentPosudekMapper

   Mapovač pro model DokumentPosudek.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou vazby na posudek.

      :param record: Záznam ``DokumentPosudek`` po importu.
      :return: Seznam s navázaným dokumentem.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii vazby na posudek.

      :param record: Záznam ``DokumentPosudek`` po importu.
      :return: Navázaný dokument.


.. py:class:: TvarMapper

   Mapovač pro model Tvar.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou tvaru leteckého snímku.

      :param record: Záznam ``Tvar`` po importu.
      :return: Seznam s dokumentem, ke kterému tvar patří.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii tvaru.

      :param record: Záznam ``Tvar`` po importu.
      :return: Navázaný dokument.


.. py:class:: DokumentCastMapper

   Mapovač pro model DokumentCast.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí všechny hlavní entity navázané na importovanou část dokumentu.

      :param record: Záznam ``DokumentCast`` po importu.
      :return: Seznam dokumentu, archeologického záznamu a projektu, pokud jsou navázány.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii části dokumentu.

      :param record: Záznam ``DokumentCast`` po importu.
      :return: Nadřazený dokument.


.. py:class:: NeidentAkceMapper

   Mapovač pro model NeidentAkce.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument navázaný na neidentifikovanou akci přes část dokumentu.

      :param record: Záznam ``NeidentAkce`` po importu.
      :return: Seznam s nadřazeným dokumentem.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii neidentifikované akce.

      :param record: Záznam ``NeidentAkce`` po importu.
      :return: Dokument navázaný přes část dokumentu.


.. py:class:: NeidentAkceVedouciMapper

   Mapovač pro model NeidentAkceVedouci.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí dokument dotčený změnou vedoucího neidentifikované akce.

      :param record: Záznam ``NeidentAkceVedouci`` po importu.
      :return: Seznam s dokumentem navázaným přes neidentifikovanou akci.

   .. py:method:: get_record_history()

      Vrátí dokument jako cíl pro historii vedoucího neidentifikované akce.

      :param record: Záznam ``NeidentAkceVedouci`` po importu.
      :return: Dokument navázaný přes neidentifikovanou akci.


.. py:class:: KomponentaMapper

   Mapovač pro model Komponenta.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _owner()

      Vrátí vlastníka komponent podle typu objektu, na který vazba komponent patří.

      :param komponenta_vazby: Vazba komponent (``KomponentaVazby``).
      :return: Dokument části dokumentu, archeologický záznam dokumentační jednotky, jinak ``None``.

   .. py:method:: record_postprocessing()

      Při UPDATE se změnou vazby uloží původního vlastníka komponenty do ``previous_owner``.

      Vazba je v ``record`` už změněná, původní se proto načte z databáze před uložením.

      :param record: Importovaný záznam ``Komponenta`` načtený z databáze a doplněný hodnotami z importu.
      :param performed_action: Typ prováděné operace importu.
      :param fedora_transaction: Transakce Fedory datové fáze (nepoužívá se).
      :return: Záznam ``record``.

   .. py:method:: get_related_update_targets()

      Vrátí původního vlastníka přesunuté komponenty, jinak prázdný seznam.

      :param record: Záznam ``Komponenta`` po ``record_postprocessing``.
      :return: Seznam s původním vlastníkem, pokud se komponenta přesunula k jinému vlastníkovi.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí záznamy dotčené změnou komponenty podle typu navázaného objektu.

      :param record: Záznam ``Komponenta`` po importu.
      :return: Seznam s dokumentem části dokumentu, nebo s archeologickým záznamem dokumentační jednotky.

   .. py:method:: get_record_history()

      Vrátí objekt, do jehož historie se má změna komponenty propsat.

      :param record: Záznam ``Komponenta`` po importu.
      :return: Dokument části dokumentu, nebo archeologický záznam dokumentační jednotky.


.. py:class:: KomponentaAktivitaMapper

   Mapovač pro model KomponentaAktivita.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí stejné cílové záznamy jako navázaná komponenta.

      :param record: Záznam ``KomponentaAktivita`` po importu.
      :return: Seznam záznamů odvozený z mapperu komponenty.

   .. py:method:: get_record_history()

      Vrátí objekt historie stejný jako u navázané komponenty.

      :param record: Záznam ``KomponentaAktivita`` po importu.
      :return: Cílový objekt historie odvozený z komponenty.


.. py:class:: NalezMapper

   Základní mapper pro nálezy.

   **Metody:**

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí cílové záznamy odvozené z komponenty, ke které nález patří.

      :param record: Záznam ``NalezObjekt`` nebo ``NalezPredmet`` po importu.
      :return: Seznam záznamů získaný z mapperu komponenty.

   .. py:method:: get_record_history()

      Vrátí objekt historie odvozený z komponenty navázané na nález.

      :param record: Záznam ``NalezObjekt`` nebo ``NalezPredmet`` po importu.
      :return: Cílový objekt historie získaný z mapperu komponenty.


.. py:class:: NalezObjektMapper

   Mapovač pro model NalezObjekt.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.


.. py:class:: NalezPredmetMapper

   Mapovač pro model NalezPredmet.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.


.. py:class:: ExterniZdrojMapper

   Mapovač pro model ExterniZdroj.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: get_record_history()

      Vrátí přímo importovaný externí zdroj jako cíl pro historii.

      :param record: Záznam ``ExterniZdroj`` po importu.
      :return: Přímo předaný externí zdroj.


.. py:class:: ExterniZdrojAutorMapper

   Mapovač pro model ExterniZdrojAutor.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí externí zdroj dotčený změnou pořadí nebo vazby autora.

      :param record: Záznam ``ExterniZdrojAutor`` po importu.
      :return: Seznam s navázaným externím zdrojem.

   .. py:method:: after_record_change()

      Po uložení nebo smazání vazby přepočítá snapshoty externího zdroje.

      :param record: Uložená nebo smazaná vazba ``ExterniZdrojAutor``.

   .. py:method:: get_record_history()

      Vrátí externí zdroj jako cíl pro historii vazby autora.

      :param record: Záznam ``ExterniZdrojAutor`` po importu.
      :return: Navázaný externí zdroj.


.. py:class:: ExterniZdrojEditorMapper

   Mapovač pro model ExterniZdrojEditor.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí externí zdroj dotčený změnou pořadí nebo vazby editora.

      :param record: Záznam ``ExterniZdrojEditor`` po importu.
      :return: Seznam s navázaným externím zdrojem.

   .. py:method:: after_record_change()

      Po uložení nebo smazání vazby přepočítá snapshoty externího zdroje.

      :param record: Uložená nebo smazaná vazba ``ExterniZdrojEditor``.

   .. py:method:: get_record_history()

      Vrátí externí zdroj jako cíl pro historii vazby editora.

      :param record: Záznam ``ExterniZdrojEditor`` po importu.
      :return: Navázaný externí zdroj.


.. py:class:: ExterniOdkazMapper

   Mapovač pro model ExterniOdkaz.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí externí zdroj a archeologický záznam propojené importovaným odkazem.

      :param record: Záznam ``ExterniOdkaz`` po importu.
      :return: Seznam navázaného externího zdroje a archeologického záznamu.

   .. py:method:: get_record_history()

      Vrátí externí zdroj jako cíl pro historii externího odkazu.

      :param record: Záznam ``ExterniOdkaz`` po importu.
      :return: Navázaný externí zdroj.


.. py:class:: UzivatelMapper

   Mapovač pro model User.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: get_record_history()

      Vrátí uživatele jako cíl pro historii změn.

      :param record: Záznam ``User`` po importu.
      :return: Přímo předaný uživatel.

   .. py:method:: import_validation()

      Zabrání smazání aktivního uživatele a jinak deleguje běžnou validaci mapperu.

      :param performed_action: Typ prováděné operace importu.
      :param user_id: Primární klíč aktuálně přihlášeného uživatele.
      :param args: Dodatečné poziční argumenty zachované kvůli jednotné signatuře, předávají se rodičovské metodě.
      :param kwargs: Dodatečné pojmenované argumenty zachované kvůli jednotné signatuře, předávají se rodičovské metodě.
      :return: Filtrační podmínky primárního klíče nebo ``None`` podle standardní validace mapperu.
      :raises ImportDataActiveUserCannotBeDeleted: Vyvolá se při pokusu smazat právě aktivního uživatele.


.. py:class:: UzivatelNotifikaceProjektMapper

   Mapovač pro model Pes (notifikace uživatele vázané na projekt či územní jednotku RUIAN).

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``get_mapping``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _ruian_content_object()

      Vrátí objekt RUIAN odpovídající hodnotě v importovaném záznamu.

      Výsledek je cachován per-instance — DB dotaz proběhne nejvýše jednou za řádek CSV,
      i když je ``_ruian_content_object`` voláno z více metod (``_get_filter_kwargs_primary_key``,
      ``map``, ``create_records``).

      :return: Instance modelu ``RuianKatastr``, ``RuianOkres`` nebo ``RuianKraj``.
      :raises ImportDataMissingReferencedValueError: Vyvolá se, pokud hodnota není nalezena v žádném z modelů.

   .. py:method:: _get_filter_kwargs_primary_key()

      Vrací filter kwargs primary key.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: map_field()

      Provádí operaci map field.

      :param field_name: Textový název nebo klíč ``field_name`` používaný v rámci operace.

      :return: Vrací výsledek volání ``map_field()``.

   .. py:method:: create_records()

      Vytvoří záznamy v aplikaci.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: _check_column_structure()

      Ověří column structure.

      :param performed_action: Parametr ``performed_action`` slouží jako vstup pro logiku funkce ``_check_column_structure``.
      :param include_primary_key: Parametr ``include_primary_key`` slouží jako vstup pro logiku funkce ``_check_column_structure``.
      :return: Vrací výsledek ověření nebo validačního pravidla.

      :raises ImportDataIncorrectStructureContentObjectError: Vyvolá se při splnění podmínky ``mapping_column_set != expected_column_set_import and mapping_column_set != expected_column_set_job``.

   .. py:method:: map()

             Provádí operaci map.

      :param performed_action: Parametr ``performed_action`` předává se do volání ``map()``.
      :param instance_values: Parametr ``instance_values`` předává se do volání ``map()``.
      :param serialize: Parametr ``serialize`` předává se do volání ``map()``.
      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``map()``.
      :return: Výstup funkce odpovídající implementované logice.
      :raises ImportDataError: Pokud zadaný ``content_type`` neodpovídá typu objektu podle kódu RÚIAN.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí uživatele dotčeného změnou projektové notifikace.

      :param record: Záznam ``Pes`` po importu.
      :return: Seznam s uživatelem navázaným na notifikaci.

   .. py:method:: get_record_history()

      Vrátí uživatele jako cíl pro historii projektové notifikace.

      :param record: Záznam ``Pes`` po importu.
      :return: Uživatel navázaný na notifikaci.


.. py:class:: UzivatelSpolupraceMapper

   Mapovač pro model UzivatelSpoluprace.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí oba uživatele zapojené do spolupráce.

      :param record: Záznam ``UzivatelSpoluprace`` po importu.
      :return: Seznam vedoucího a spolupracovníka.

   .. py:method:: get_record_history()

      Vrátí vedoucího uživatele jako cíl pro historii spolupráce.

      :param record: Záznam ``UzivatelSpoluprace`` po importu.
      :return: Vedoucí uživatel navázaný na spolupráci.


.. py:class:: UserRelationMapperMixin

   Sdílí import relací uživatele parametrizovaných cílovým modelem a jeho lookupem.

   **Metody:**

   .. py:method:: get_mapping()

      Vrátí mapování uživatele a související hodnoty relace.

      Je to metoda třídy jako u ostatních mapperů, aby ji mohl volat i
      ``ImportModelMapper.expected_column_set``; čte jen atributy třídy.

      :param include_primary_key: Zachovaný parametr jednotného rozhraní mapperů, mapování relace neovlivňuje.
      :return: Slovník importních polí pro uživatele a cílovou relaci.

   .. py:method:: _get_filter_kwargs_primary_key()

      Vrátí podmínku pro dohledání uživatele podle jeho úplného identifikátoru.

   .. py:method:: _get_relation_error_identity()

      Sestaví identifikátor řádku a název relace pro chybu integrity importu.

   .. py:method:: _validate_supported_action()

      Ověří, zda mapper podporuje požadovanou importní akci.

   .. py:method:: create_records()

      Dohledá uživatele, který bude při importu relace uložen nebo upraven.

      :param performed_action: Požadovaná importní akce, která musí patřit mezi podporované akce mapperu.
      :return: Jednoprvkový seznam s dohledaným uživatelem.
      :raises ImportDataError: Pokud mapper nepodporuje požadovanou importní akci.
      :raises ImportDataIntegrityError: Pokud importovaný uživatel neexistuje.

   .. py:method:: validate_model_records()

      Ověří záznamy řádku; u DELETE se maže jen vazba uživatele, ne uživatel.

      DELETE odebere pouze řádek M2M vazby (skupinu nebo typ notifikace), na který nic neodkazuje, a existenci
      vazby ověřuje ``import_validation``. Simulace smazání celého uživatele by řádek chybně odmítla kvůli
      ``RESTRICT`` vazbě ``Historie.uzivatel`` a zapsala by uživatele mezi záznamy mazané dávkou, proto se
      u DELETE přeskočí.

      :param records: Instance modelů vrácené ``create_records`` pro tento řádek.
      :param performed_action: Typ prováděné operace importu.
      :param batch_state: Stav sdílený řádky dávky, viz ``ImportModelMapper.validate_model_records``.
      :raises ImportDataError: Vyvolá se u INSERT, pokud záznam porušuje pravidlo modelu.

   .. py:method:: import_validation()

      Ověří, že import relace uživatele způsobí skutečnou změnu.

      :param performed_action: Požadovaná importní akce, která určuje očekávaný stav relace.
      :param args: Nepoužité poziční argumenty zachované kvůli jednotnému rozhraní mapperů.
      :param kwargs: Nepoužité pojmenované argumenty zachované kvůli jednotnému rozhraní mapperů.
      :return: Podmínka pro dohledání cílového uživatele.
      :raises ImportDataError: Pokud mapper nepodporuje požadovanou importní akci.
      :raises ImportDataIntegrityError: Pokud by import relace nezměnil její aktuální stav.


.. py:class:: UzivatelOpravneniMapper

   Mapovač pro přiřazení skupinových oprávnění uživateli (model User).

   **Metody:**

   .. py:method:: get_record_history()

      Vrátí uživatele jako cíl pro historii změn oprávnění.

      :param record: Záznam ``User`` po importu.
      :return: Přímo předaný uživatel.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí uživatele dotčeného změnou skupinového oprávnění.

      :param record: Záznam ``User`` po importu.
      :return: Jednoprvkový seznam s uživatelem.


.. py:class:: SouborMapper

   Mapovač pro model Soubor.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí objekt navázaný na importovaný soubor.

      :param record: Záznam ``Soubor`` po importu.
      :return: Seznam s objektem dostupným přes vazbu souboru.

   .. py:method:: get_record_history()

      Vrátí přímo soubor jako cíl pro historii změn.

      :param record: Záznam ``Soubor`` po importu.
      :return: Přímo předaný soubor.

   .. py:method:: _validate_extension_allowed_for_vazba()

      Ověří, že přípona souboru může odpovídat MIME typu povolenému pro navázaný záznam.

      Skutečný MIME typ nelze při validaci CSV zjistit (binární obsah není k dispozici);
      kontroluje se proto, zda alespoň jeden MIME typ odpovídající příponě je ve whitelistu
      navázaného záznamu. Neznámé přípony se nekontrolují — rozhodne kontrola obsahu při importu.

      :param nazev: Název importovaného souboru.
      :param vazba_instance: Instance ``SouborVazby`` navázaného záznamu.
      :raises ImportDataFileExtensionNotAllowedError: Vyvolá se, pokud přípona neodpovídá
          žádnému MIME typu povolenému pro navázaný záznam.

   .. py:method:: import_validation()

      Ověří, že při INSERT neexistuje soubor stejného ``nazev`` navázaný na stejný objekt,
      a že stejná kombinace nevyskytuje dvakrát v aktuální importní dávce.

      Při INSERT a UPDATE dále ověří, že přípona souboru může odpovídat MIME typu
      povolenému pro navázaný záznam.

      UPDATE a DELETE pracují s primárním klíčem (id) a delegují se na bázovou validaci.

      :param performed_action: Požadovaná importní akce.
      :param seen_in_batch: Množina klíčů ``(nazev, vazba_pk)`` již zpracovaných řádků dávky;
          pokud je předána, detekuje duplicity v rámci jednoho importu.
      :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní mapperů.
      :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní mapperů.
      :return: Při INSERT slovník s názvem souboru a identifikátorem vlastníka z importu (pro report),
          jinak výsledek bázové validace.
      :raises SouborImportIntegrityError: Při INSERT, pokud soubor stejného jména už existuje v DB nebo v dávce.
      :raises ImportDataFileExtensionNotAllowedError: Při INSERT a UPDATE, pokud přípona souboru
          neodpovídá žádnému MIME typu povolenému pro navázaný záznam.

   .. py:method:: get_related_history_targets()

      Vrátí záznamy, kterým má import binárního souboru zapsat historii.

      Vrátí přímo navázaný objekt souboru (``vazba.navazany_objekt``), pokud
      implementuje ``ModelWithMetadata``, jinak prázdný seznam.

      :param record: Importovaný záznam ``Soubor``.
      :return: Seznam záznamů s historií dotčenou importem souboru.


.. py:class:: DistributionColumnsMixin

   Mixin pro mappery pracující s kontejnery pod souborem (alternativní distribuce, paradata).

   Sloupce těchto importů nejsou průmětem modelu ``Soubor`` — ``distribution`` v modelu vůbec
   neexistuje a ``nazev`` s ``mimetype`` popisují nahrávaný binární obsah, ne řádek souboru.
   Nelze proto použít odvození z ``fields``; mixin definuje sadu sloupců i kontrolu struktury
   na jednom místě, aby se obě varianty importu nemohly rozejít. Odlišuje je jen sloupec
   odkazující na dotčený soubor (``KEY_COLUMN``).

   Mixin musí být v seznamu předků uveden **před** ``ImportModelMapper``, protože jeho metody
   přebíjejí bázové implementace.

   **Metody:**

   .. py:method:: get_mapping()

      Vrátí mapování sloupců importu na importní pole.

      Odkaz na soubor je mapován průchozím polem, aby se hodnota ve formátu importu
      (např. ``soub-100008``) zachovala i po serializaci pro fázi importu.

      :param include_primary_key: Nepoužito — mapper vrací vždy plnou sadu sloupců.
      :return: Slovník sloupec → instance importního pole.

   .. py:method:: _check_column_structure()

      Ověří strukturu sloupců importu podle prováděné akce.

      INSERT/UPDATE očekávají odkaz na soubor, ``nazev``, ``mimetype`` a ``distribution``;
      DELETE očekává pouze odkaz na soubor a ``distribution``, protože ke smazání kontejneru
      není potřeba znát nahrávaný obsah.

      :param performed_action: Prováděná importní akce.
      :param include_primary_key: Nepoužito, zachováno kvůli sjednocenému rozhraní.
      :raises ImportDataIncorrectStructureError: Při nesouladu skutečných a očekávaných sloupců.


.. py:class:: DistribuceMapper

   Mapovač pro alternativní distribuce existujících souborů (``distribution.csv``).

   Distribuce nemá vlastní databázový model — je reprezentována kontejnerem ve Fedoře a
   záznamy v historii dotčeného souboru (``DIST01``/``DIST11``/``DIST10``). Mapper proto
   pouze dohledá existující ``Soubor``, ověří vstup a předá hodnoty pro fázi importu, která
   provede zápis do Fedory a historie. V souladu s kontraktem read-only mapper nic nemění.

   **Metody:**

   .. py:method:: distribution_exists()

      Určí, zda je pro soubor aktuálně dostupná distribuce daného názvu.

      Zdrojem pravdy je Fedora, nikoli historie souboru: dotazem na ``fcr:metadata`` kontejneru
      distribuce se zjistí jeho skutečný stav. Historie je pouze záznamem o provedených změnách
      a mohla by se s repozitářem rozejít (distribuce založená nebo smazaná mimo import, ztracený
      zápis historie), takže validace importu by pak povolila zápis, který ve Fedoře selže.
      Smazaná distribuce po sobě zanechá tombstone a odpoví ``410`` – tedy neexistuje.

      Dotaz je read-only, což je v souladu s kontraktem validační fáze (nesmí měnit databázi
      ani repozitář).

      :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
      :param distribution: Název distribuce.
      :return: ``True``, pokud je distribuce dostupná, jinak ``False``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví – existence se nedá určit
          a validace nesmí pokračovat s nepodloženým předpokladem.

   .. py:method:: path_conflict()

      Zjistí, zda zápis distribuce do Fedory nenarazí na už uložený zdroj na její cestě.

      Dotaz je read-only, v souladu s kontraktem validační fáze.

      :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
      :param distribution: Normalizovaný název zakládané distribuce.
      :return: Cesta konfliktního zdroje pod souborem, nebo ``None``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: _raise_if_path_conflict()

      Při INSERTu odmítne řádek, jehož cesta ve Fedoře koliduje s už uloženým zdrojem.

      UPDATE a DELETE pracují s existujícím binárním obsahem a novou cestu nezakládají.

      :param soubor_ref: Identifikace souboru z importu pro chybové hlášení (``id`` nebo ``path``).
      :param soubor: Dotčený ``Soubor``.
      :param distribution: Normalizovaný název distribuce.
      :param performed_action: Prováděná importní akce.
      :raises ImportDataDistributionPathConflictError: Pokud cesta koliduje se stavem Fedory.

   .. py:method:: _validate_distribution_name()

      Ověří a vrátí normalizovaný název distribuce ze sloupce ``distribution``.

      Používá stejná pravidla jako ``FedoraRepositoryConnector`` (funkce v ``core.distribution_names``),
      aby se neplatná hodnota zachytila už při validaci CSV, a ne až při zápisu do Fedory.

      :param allow_implicit: Pokud ``True``, jsou povoleny názvy kontejnerů vznikajících
          při importu souboru (``orig``, ``thumb``, ``thumb-large``) – využívají paradata.
      :return: Normalizovaný název distribuce.
      :raises ImportDataError: Pokud chybí název distribuce.
      :raises ImportDataInvalidDistributionError: Pokud název obsahuje nepovolený segment.
      :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.

   .. py:method:: _validate_import_filename()

      Ověří, že název souboru z importu je prostý název bez cesty.

      Název souboru (``distribution_nazev`` / ``paradata_nazev``) se ve fázi zápisu spojuje
      s importním adresářem, takže nesmí obsahovat oddělovače cesty ani ``..`` – jinak by
      mohl opustit importní adresář. Zakázání obou oddělovačů (``/`` i ``\``) vylučuje i
      absolutní cestu. Kontroluje se už při validaci, aby se neplatný řádek označil jako
      neplatný místo pádu celé dávky ve fázi zápisu. Odmítnou se i uvozovky a konce řádků,
      protože se název zapisuje do hlavičky ``Content-Disposition`` ve Fedoře, odkud se pak
      čte název pro stažení. Pravidla sdílí s ``FileNameImportField`` přes ``validate_import_filename``,
      takže se odmítne i název začínající tečkou. DELETE se nevyhodnocuje, protože nemaže soubor
      z importního adresáře.

      :raises DistribuceUnsafeFilenameError: Pokud název souboru chybí, obsahuje cestu, uvozovky
          nebo konec řádku, nebo začíná tečkou (včetně ``.`` a ``..``).

   .. py:method:: validate_batch_ordering()

      Ověří, že názvy distribucí jedné dávky nejsou pro tentýž soubor v předko-potomk vztahu.

      Název ``ocr`` je předkem ``ocr/alto-xml``: tentýž název nesmí být zároveň binární distribucí
      (list) i nadřazeným kontejnerem jiné distribuce, protože zápis listu by ve Fedoře
      vytvořil binární uzel tam, kde potomek očekává kontejner. Jmenný prostor kontejnerů je ve
      Fedoře jeden pro každý soubor, takže názvy se sdružují podle sloupce odkazujícího na soubor.
      Stejná kontrola platí pro paradata, která tento mapper dědí.

      :param payloads: Seznam surových řádkových slovníků ze souboru ``distribution.csv``.
      :raises ImportDataDistributionPrefixCollisionError: Pokud jsou dva názvy v předko-potomk
          vztahu pro tentýž soubor.

   .. py:method:: _get_soubor()

      Dohledá dotčený existující ``Soubor`` a ověří, že je uložen ve Fedoře.

      :param missing_value_id: Hodnota z importu použitá v hlášení o nenalezeném souboru.
      :param missing_field_name: Název sloupce, podle kterého se soubor dohledává.
      :return: Nalezený ``Soubor``.
      :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
      :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
      :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam
          (``navazany_objekt`` je ``None``) — bez něj nelze ve Fedoře sestavit kontejner distribuce
          ani paradat.

   .. py:method:: import_validation()

      Ověří vstup pro import alternativní distribuce.

      Kontroluje neprázdný, platný a nevyhrazený název distribuce, existenci dotčeného souboru
      i jeho uložení ve Fedoře a — podle akce — existenci distribuce: INSERT vyžaduje, aby
      distribuce dosud neexistovala, UPDATE/DELETE naopak vyžadují její existenci. Protože
      historie vzniká až ve fázi importu, hlídá se navíc opakování téže dvojice
      (soubor, distribuce) v rámci jedné dávky.

      :param performed_action: Prováděná importní akce.
      :param seen_in_batch: Množina klíčů ``(soubor_pk, distribuce)`` již zpracovaných řádků dávky;
          pokud je předána, detekuje duplicity v rámci jednoho importu.
      :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní.
      :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní.
      :return: Slovník s primárním klíčem pro dohledání souboru.
      :raises ImportDataError: Pokud chybí název distribuce.
      :raises ImportDataInvalidDistributionError: Pokud název distribuce obsahuje nepovolený segment.
      :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.
      :raises DistribuceUnsafeFilenameError: Pokud název souboru (``nazev``) obsahuje cestu
          nebo ``..``; nevyhodnocuje se pro DELETE.
      :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
      :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
      :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam.
      :raises DistribuceImportIntegrityError: Při porušení předpokladu o existenci distribuce
          nebo při opakování téže distribuce v jedné dávce.
      :raises ImportDataDistributionPathConflictError: Pokud cesta INSERTované distribuce koliduje
          se zdrojem, který už je ve Fedoře uložen.

   .. py:method:: _raise_if_existence_mismatched()

      Ověří existenční stav distribuce (nebo paradat) vůči prováděné akci.

      :param id_value: Identifikátor řádku pro chybové hlášení (``id`` nebo ``path``).
      :param distribution: Název distribuce.
      :param performed_action: Prováděná importní akce.
      :param exists: Zda distribuce (nebo paradata) v cíli již existují.
      :raises DistribuceImportIntegrityError: Pokud INSERT naráží na existující cíl, nebo
          UPDATE/DELETE na cíl neexistující.

   .. py:method:: create_records()

      Dohledá existující ``Soubor`` a připojí k němu přechodné atributy distribuce.

      Nevytváří, neupravuje ani nemaže žádný databázový záznam ``Soubor`` — vrací pouze
      existující instanci s hodnotami ``distribution_name``/``distribution_nazev``/
      ``distribution_mimetype`` pro fázi importu, která provede zápis do Fedory a historie.

      :param performed_action: Prováděná importní akce.
      :return: Jednoprvkový seznam s dotčeným souborem.


.. py:class:: ParadataMapper

   Mapovač pro paradata existujících souborů (``paradata.csv``).

   Paradata se ukládají do Fedory jako kontejner ``…/file/{uuid}/paradata/{distribution}`` a nemají
   vlastní řádek v databázi. Mapper sám nic nezapisuje, jen ověří vstup a předá hodnoty fázi importu;
   ta zapíše paradata do historie souboru (poznámka ``paradata/{distribution}``, F37) a ve stejné
   transakci přegeneruje metadata navázaného záznamu.

   Oproti ``DistribuceMapper`` se soubor dohledává podle ``path`` (nikoli ``id``) a sloupec
   ``distribution`` neoznačuje zakládanou distribuci, ale distribuci, ke které paradata patří.
   Proto jsou povoleny i kontejnery vznikající při importu souboru (``orig``, ``thumb``,
   ``thumb-large``); jejich existenci lze ověřit, protože zdrojem pravdy je Fedora.

   **Metody:**

   .. py:method:: import_validation()

      Ověří vstup pro import paradat.

      Kontroluje neprázdnou cestu souboru, platný název distribuce, existenci dotčeného souboru
      i jeho uložení ve Fedoře a existenci distribuce, ke které paradata patří — včetně
      kontejnerů vzniklých při importu souboru (``orig``, ``thumb``, ``thumb-large``), protože
      zdrojem pravdy je Fedora, a ne historie, ve které tyto kontejnery nemají záznam.
      Navíc — stejně jako ``DistribuceMapper`` u distribuce samotné — ověřuje existenční stav
      kontejneru paradat vůči prováděné akci: INSERT vyžaduje, aby paradata dané distribuce
      ještě neexistovala, UPDATE a DELETE naopak vyžadují jejich existenci.
      Duplicitní dvojice (soubor, distribuce) v jedné dávce se odmítá, protože by druhý řádek
      beze stopy přepsal první.

      Při INSERTu se za existující považuje i distribuce, kterou zakládá tentýž import
      (``pending_distributions``): distribuce se zapisují před paradaty v jedné Fedora transakci
      záznamu, takže distribuce i její paradata mohou přijít v jedné dávce.

      :param performed_action: Prováděná importní akce.
      :param seen_in_batch: Množina klíčů ``(soubor_pk, distribuce)`` již zpracovaných řádků dávky;
          pokud je předána, detekuje duplicity v rámci jednoho importu.
      :param pending_distributions: Množina klíčů ``(soubor_pk, distribuce)`` z ``distribution.csv``
          téže dávky; při INSERTu se tyto distribuce považují za existující.
      :param args: Nepoužité poziční argumenty zachované kvůli sjednocenému rozhraní.
      :param kwargs: Nepoužité pojmenované argumenty zachované kvůli sjednocenému rozhraní.
      :return: Slovník s primárním klíčem pro dohledání souboru.
      :raises ImportDataError: Pokud chybí cesta souboru nebo název distribuce.
      :raises ImportDataInvalidDistributionError: Pokud název distribuce obsahuje nepovolený segment.
      :raises ImportDataReservedDistributionError: Pokud je název distribuce vyhrazený.
      :raises DistribuceUnsafeFilenameError: Pokud název souboru (``nazev``) obsahuje cestu
          nebo ``..``; nevyhodnocuje se pro DELETE.
      :raises ImportDataMissingReferencedValueError: Pokud dotčený soubor neexistuje.
      :raises DistribuceMissingRepositoryUuidError: Pokud soubor nemá cestu do Fedory.
      :raises DistribuceMissingVazbaError: Pokud soubor nemá vazbu na nadřazený záznam.
      :raises DistribuceImportIntegrityError: Pokud cílová distribuce není dostupná, existenční
          stav paradat neodpovídá prováděné akci, nebo se táž dvojice (soubor, distribuce)
          v dávce opakuje.
      :raises ImportDataDistributionPathConflictError: Pokud cesta INSERTovaných paradat koliduje
          se zdrojem, který už je ve Fedoře uložen.

   .. py:method:: paradata_exists()

      Určí, zda pro soubor existují paradata dané distribuce.

      Na rozdíl od zděděné ``distribution_exists`` (ta ověřuje rodičovskou distribuci, ke které
      paradata patří) se dotazuje přímo na kontejner paradat, aby INSERT/UPDATE/DELETE mohly
      ověřit stejnou existenční symetrii, jakou ``DistribuceMapper`` uplatňuje nad distribucí
      samotnou.

      :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
      :param distribution: Název distribuce, ke které paradata patří.
      :return: ``True``, pokud paradata dané distribuce existují, jinak ``False``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví — existence se nedá určit
          a validace nesmí pokračovat s nepodloženým předpokladem.

   .. py:method:: path_conflict()

      Zjistí, zda zápis paradat do Fedory nenarazí na už uložený zdroj pod ``paradata/``.

      :param soubor: Dotčený existující ``Soubor`` s vyplněnou cestou do Fedory.
      :param distribution: Normalizovaný název distribuce, ke které paradata patří.
      :return: Cesta konfliktního zdroje pod souborem, nebo ``None``.
      :raises FedoraNoResponseError: Pokud repozitář neodpoví.

   .. py:method:: create_records()

      Dohledá existující ``Soubor`` a připojí k němu přechodné atributy paradat.

      Nemění žádný databázový záznam — vrací pouze existující instanci s hodnotami
      ``paradata_distribution``/``paradata_nazev``/``paradata_mimetype`` pro fázi importu,
      která provede samotný zápis do Fedory.

      :param performed_action: Prováděná importní akce.
      :return: Jednoprvkový seznam s dotčeným souborem.


.. py:class:: UzivatelNotifikaceMapper

   Mapovač pro přiřazení typů notifikací uživateli (model User).

   **Metody:**

   .. py:method:: get_record_history()

      Vrátí uživatele jako cíl pro historii notifikačních preferencí.

      :param record: Záznam ``User`` po importu.
      :return: Přímo předaný uživatel.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí uživatele dotčeného změnou typu notifikace.

      :param record: Záznam ``User`` po importu.
      :return: Jednoprvkový seznam s uživatelem.


.. py:class:: HistorieMapper

   Mapovač pro model Historie.

   **Metody:**

   .. py:method:: get_mapping()

      Vrací mapping. v aplikaci.

      :param include_primary_key: Parametr ``include_primary_key`` předává se do volání ``get_mapping()``.

      :return: Vrací proměnná ``field_mapping``.

   .. py:method:: _get_updated_ident_cely_record_list()

      Vrátí objekty dotčené importovaným historickým záznamem podle typu vazby.

      :param record: Záznam ``Historie`` po importu.
      :return: Seznam objektů navázaných přes ``vazba``, jejichž identifikátory je třeba aktualizovat.


Funkce
------

.. py:function:: is_empty_import_value(value)

   Určí, zda hodnota buňky importu znamená prázdnou hodnotu.

   Které texty jsou prázdné, rozhoduje jen admin v poli ``null_values`` formuláře importu: čtení CSV
   (``cron.tasks.run_data_import_validation``) takové buňky, prázdné buňky i buňky jen s mezerami převede
   na ``None``. Mappery proto žádný text nepovažují za prázdný; ``NaN`` se kontroluje jen pro hodnoty,
   které nepřišly z načteného CSV.

   :param value: Hodnota buňky.
   :return: ``True`` pro ``None`` a ``NaN``, jinak ``False``.

.. py:function:: validate_import_filename(value)

   Ověří, že název souboru z importu je prostý a bezpečný název.

   Jediné pravidlo pro všechny importní cesty (``FileNameImportField`` u souborů i
   ``DistributionColumnsMixin`` u distribucí a paradat), aby se kontroly nerozcházely.
   Odmítne prázdný název, název s oddělovačem cesty, uvozovkami nebo koncem řádku
   (``UNSAFE_IMPORT_FILENAME_CHARS``) a název začínající tečkou – tím vyloučí i ``.`` a ``..``.
   Výjimku nevyvolává; volající ji obalí výjimkou odpovídající své fázi importu.

   :param value: Název souboru z importu.
   :return: ``True``, pokud je název bezpečný, jinak ``False``.

.. py:function:: parse_prefixed_primary_key(value, prefix)

   Převede text ``<prefix>-<číslo>`` (např. ``hdtm-769``) na číslo klíče; mezery kolem textu se ignorují.

   Jediné místo, kde se čte tvar prefixovaného primárního klíče: používá ho importní pole
   ``PrefixedPrimaryKeyImportField`` i validační parsery ``ImportModelMapper``, takže stejná buňka dopadne
   ve všech stejně.

   :param value: Text primárního klíče z importního souboru.
   :param prefix: Prefix klíče mapperu, např. ``hdtm``.
   :return: Číselná část klíče.
   :raises ImportDataIncorrectPrimaryKeyFormatError: Pokud text neodpovídá tvaru ``<prefix>-<číslo>``.

.. py:function:: _delete_dokument_cast(cast, fedora_transaction)

   Smaže část dokumentu s transakcí importu.

   Neidentifikovaná akce části se maže s potlačeným signálem, který by jinak po commitu zapsal metadata dokumentu
   mimo fáze importu.

   :param cast: Mazaná část dokumentu.
   :param fedora_transaction: Transakce Fedory pro mazání, do níž se zaznamenají navázané záznamy.

.. py:function:: _refresh_snapshots(parent, field_names)

   Přepočítá snapshoty nadřazeného záznamu po změně jeho vazeb a uloží jen tato pole.

   Ukládá přes ``QuerySet.update``, aby se nespustily signály nadřazeného záznamu (Fedoru aktualizuje import).

   :param parent: Nadřazený záznam s metodou ``set_snapshots`` (``Dokument`` nebo ``ExterniZdroj``).
   :param field_names: Názvy polí snapshotů, která se mají uložit.
