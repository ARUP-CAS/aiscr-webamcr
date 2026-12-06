CORE db_copy.drift
==================

Modul db_copy.drift.

.. py:currentmodule:: core.db_copy.drift

Přehled modulu
--------------

Kontrola souladu exportních dotazů kopie DB s hromadným importem.

Modul nepotřebuje Django ani připojení k databázi, aby ho mohl spouštět pre-commit hook
``scripts/check_db_copy_drift.py`` při každém pull requestu. Výstupní sloupce exportních dotazů čte
pomocí ``sqlparse`` z nejvnějšího ``SELECT``; sloupce, které import dané třídy vyžaduje při INSERT,
odvozuje staticky ze zdrojového kódu ``core/import_data_mappers.py`` pomocí ``ast``. Statické
odvození proti skutečnému chování importu ověřuje test ``core.tests.test_db_copy_drift``.

Třídy
------

.. py:class:: MapperColumns

   Sloupce, které import třídy registrované pod klíčem vyžaduje při INSERT.

   :ivar key: Klíč importní třídy (název CSV souboru bez přípony).
   :ivar class_name: Název třídy mapperu.
   :ivar columns: Množina názvů sloupců očekávaných importem.
   :ivar primary_key: Sloupce primárního klíče v pořadí, v jakém je mapper deklaruje.


.. py:class:: _ClassInfo

   Literálové atributy jedné třídy mapperu získané z AST.


Funkce
------

.. py:function:: read_sql(path)

   Načte exportní dotaz ze souboru bez koncového středníku.

   :param path: Cesta k souboru ``.sql``.
   :return: Text dotazu připravený k vložení do ``COPY (...)`` nebo ``CREATE VIEW``.

.. py:function:: sql_output_columns(text)

   Vrátí názvy výstupních sloupců nejvnějšího ``SELECT`` dotazu.

   Úvodní ``WITH`` se přeskočí; u každé položky výběru se použije alias, jinak poslední
   identifikátor výrazu (``adb.ident_cely`` → ``ident_cely``).

   :param text: Text jednoho dotazu ``SELECT``.
   :return: Názvy sloupců v pořadí výběru.
   :raises ValueError: Pokud dotaz nemá nejvnější ``SELECT`` se seznamem sloupců před ``FROM``.

.. py:function:: _column_name(token)

   Vrátí název výstupního sloupce jedné položky výběru.

.. py:function:: _literal(node)

   Vrátí hodnotu literálu z AST, nebo ``None`` pro jiný výraz.

.. py:function:: _class_info(node)

   Posbírá z těla třídy literálové atributy a klíče přiřazované v ``get_mapping``.

.. py:function:: mapper_insert_columns(source)

   Odvodí staticky sloupce, které import vyžaduje při INSERT, pro každou registrovanou třídu.

   Odpovídá množině z ``ImportModelMapper.expected_column_set``: klíče ``get_mapping`` (pole z ``fields``,
   u víceúčelových mapperů druhý prvek dvojice, klíče ``lookup_fields_mapping`` a literálové klíče
   přiřazené v ``get_mapping`` včetně předků volaných přes ``super()``) sjednocené s primárním klíčem.

   :param source: Zdrojový kód modulu ``core/import_data_mappers.py``.
   :return: Slovník klíč importní třídy → sloupce a primární klíč.

.. py:function:: load_manifest(path)

   Načte manifest tabulek kopie DB.

   :param path: Cesta k ``manifest.toml``.
   :return: Slovník s klíči ``tables`` a ``no_db_model``.

.. py:function:: _sql_files(directory)

   Vrátí soubory ``*.sql`` adresáře podle klíče (názvu bez přípony).

.. py:function:: collect_errors(sql_dir, views_dir, manifest_path, mappers_path)

   Porovná exportní dotazy, pohledy a manifest s importními mappery.

   :param sql_dir: Adresář se základními exportními dotazy.
   :param views_dir: Adresář s pohledy rozšířené varianty.
   :param manifest_path: Cesta k manifestu tabulek.
   :param mappers_path: Cesta ke zdrojovému kódu importních mapperů.
   :return: Seznam popisů nalezených rozporů; prázdný seznam znamená soulad.

.. py:function:: _manifest_errors(tables, columns, mappers, no_db_model)

   Ověří, že manifest popisuje právě exportované tabulky a že jeho klíče sedí na jejich sloupce.

.. py:function:: _foreign_key_errors(key, foreign_key, tables, columns)

   Ověří jeden cizí klíč manifestu proti sloupcům a primárnímu klíči cílové tabulky.

.. py:function:: _view_errors(views_dir, columns)

   Ověří, že každý pohled rozšířené varianty vybírá všechny sloupce své základní tabulky.

.. py:function:: main(argv)

   Spustí kontrolu a vypíše rozpory.

   :param argv: Argumenty příkazové řádky (nepoužívají se; cesty jsou pevné vůči modulu).
   :return: ``0`` při souladu, ``1`` při nalezených rozporech.
