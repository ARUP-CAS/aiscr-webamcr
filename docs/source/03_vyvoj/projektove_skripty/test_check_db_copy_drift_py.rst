Skript test_check_db_copy_drift.py
==================================

Automaticky generovaná dokumentace skriptu ``scripts/test_check_db_copy_drift.py``.

.. py:currentmodule:: scripts.test_check_db_copy_drift

Přehled modulu
--------------

Testy pre-commit hooku ``check_db_copy_drift``: na kopiích definic v dočasném adresáři ověřují, že
kontrola souladu exportních dotazů kopie DB s importem projde na repozitáři a selže na každém
záměrně rozbitém případu. Spuštění bez Djanga a bez databáze:
``python -m unittest discover -s scripts -p test_check_db_copy_drift.py``.

Třídy
------

.. py:class:: _DriftFixture

   Kopie ``sql/``, ``views/`` a ``manifest.toml`` v dočasném adresáři a pomocné metody nad ní.

   **Metody:**

   .. py:method:: setUp()

      Zkopíruje definice kopie DB do dočasného adresáře, který jednotlivé testy upravují.

   .. py:method:: errors()

      Spustí kontrolu nad dočasnou kopií definic a skutečnými mappery.

   .. py:method:: edit()

      Nahradí v souboru dočasné kopie text ``old`` textem ``new``; selže, pokud ``old`` chybí.

   .. py:method:: assertErrorMentions()

      Ověří, že některá chyba obsahuje všechny zadané fragmenty.


.. py:class:: DriftCheckTest

   Kontrola driftu exportních dotazů a manifestu.

   **Metody:**

   .. py:method:: test_repository_definitions_pass()

      Definice v repozitáři jsou v souladu s importem i manifestem.

   .. py:method:: test_missing_column_fails_with_class_and_column()

      Chybějící sloupec exportu selže s názvem třídy i sloupce.

   .. py:method:: test_undeclared_extra_column_fails()

      Sloupec navíc, který import nepřijímá a manifest nedeklaruje, selže.

   .. py:method:: test_unmatched_definition_fails()

      Dotaz bez importní třídy, který není referenční tabulkou, selže.

   .. py:method:: test_soubory_extras_need_declaration()

      Vypočtené sloupce ``soubory`` projdou jen díky deklaraci v manifestu.

   .. py:method:: test_classes_without_model_are_declared_exceptions()

      ``distribution`` a ``paradata`` nemají export a projdou jen díky deklaraci.

   .. py:method:: test_foreign_key_to_undeclared_table_fails()

      Cizí klíč na nedeklarovanou tabulku selže.

   .. py:method:: test_foreign_key_on_unexported_column_fails()

      Cizí klíč na sloupec, který export neobsahuje, selže.

   .. py:method:: test_foreign_key_must_reference_target_primary_key()

      Cizí klíč musí mířit na primární klíč cílové tabulky.

   .. py:method:: test_primary_key_must_match_import()

      Primární klíč importní tabulky se musí shodovat s mapperem.


.. py:class:: ViewCheckTest

   Kontrola pohledů rozšířené varianty.

   **Metody:**

   .. py:method:: test_view_missing_base_column_fails()

      Pohled, který vynechá sloupec základní tabulky, selže.

   .. py:method:: test_view_label_without_base_column_fails()

      Popisek ``*_pom`` bez odpovídajícího sloupce základní tabulky selže.


.. py:class:: SqlOutputColumnsTest

   Čtení výstupních sloupců nejvnějšího ``SELECT``.

   **Metody:**

   .. py:method:: test_cte_and_aliases()

      CTE se přeskočí, alias má přednost a bez aliasu se bere poslední identifikátor.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_check_db_copy_drift.py
   :language: python
   :linenos:
