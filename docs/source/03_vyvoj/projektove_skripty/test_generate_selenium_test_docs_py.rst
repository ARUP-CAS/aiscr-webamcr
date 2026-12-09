Skript test_generate_selenium_test_docs.py
==========================================

Automaticky generovaná dokumentace skriptu ``scripts/test_generate_selenium_test_docs.py``.

.. py:currentmodule:: scripts.test_generate_selenium_test_docs

Přehled modulu
--------------

Regrese společného seznamu a číslování Selenium testů.

Třídy
------

.. py:class:: SeleniumCatalogTests

   Ověří, že katalog a runner používají stejné moduly a tatáž čísla.

   **Metody:**

   .. py:method:: setUp()

      Připraví dočasné zdroje testů a soubor s generovaným blokem.

   .. py:method:: write_module()

      Zapíše zdrojový modul s dokumentovanými testy.

      :param module: Tečkovaný název modulu.
      :param methods: Dvojice názvů metod a prvních řádků docstringů.
      :return: Cesta k souboru relativní ke kořenu aplikace.

   .. py:method:: run_hook()

      Spustí generátor s dočasným seznamem modulů a odpovědí Gitu.

      :param modules: Moduly zařazené do DEV sady.
      :param tracked: Relativní cesty sledovaných souborů nebo ``None`` pro export bez Gitu.
      :return: Návratový kód a výstup generátoru.

   .. py:method:: test_new_tracked_module_must_be_registered_and_runs_test_1000()

      Po zařazení modulu katalog i runner rozpoznají čtyřmístné číslo.

   .. py:method:: test_catalog_rejects_duplicate_numbers_with_different_padding()

      Čísla 001 a 1 označují stejný testovací identifikátor.

   .. py:method:: test_catalog_rejects_invalid_method_numbers_and_mismatched_summaries()

      Neplatné číslo metody a odlišné číslo v docstringu vyvolají chybu.

   .. py:method:: test_catalog_reports_a_missing_source_for_a_listed_module()

      Chybějící zdroj uvedený v seznamu zastaví generování.

   .. py:method:: test_source_export_checks_files_against_the_same_module_list()

      V exportu bez Gitu se zdroje kontrolují přímo na disku.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_generate_selenium_test_docs.py
   :language: python
   :linenos:
