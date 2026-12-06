Skript test_generate_module_pages.py
====================================

Automaticky generovaná dokumentace skriptu ``scripts/test_generate_module_pages.py``.

.. py:currentmodule:: scripts.test_generate_module_pages

Přehled modulu
--------------

Regrese formátování docstringů a údržby stránek, které generátor dokumentace zapisuje.

Třídy
------

.. py:class:: DocstringFormatTests

   Ověří, že formátovač docstringů zachová doslovné bloky, direktivy a hranice sekcí.

   **Metody:**

   .. py:method:: test_literal_block_passes_through_unchanged()

      Řádky za ``::`` se předají beze změny, ani ``Notes:`` uvnitř ukázky se nečte jako sekce.

   .. py:method:: test_directive_content_passes_through_unchanged()

      Volby a obsah direktivy ``.. list-table::`` si ponechají své odsazení.

   .. py:method:: test_literal_block_after_a_section_is_kept()

      Prázdný řádek ukončí sekci, takže následující doslovný blok se zachová celý.

   .. py:method:: test_blank_line_between_arguments_keeps_the_section()

      Prázdný řádek, za kterým pokračuje odsazený argument, sekci Args neukončí.

   .. py:method:: test_blank_line_ends_a_returns_like_section()

      Odsazený text za prázdným řádkem v sekci Returns, Raises či Yields není další položka sekce.


.. py:class:: ModulePageTests

   Ověří obsah, který generátor vypisuje o třídách na stránce modulu.

   **Metody:**

   .. py:method:: setUp()

      Zapíše ukázkový modul do dočasného adresáře.

   .. py:method:: test_property_setter_and_deleter_are_not_listed()

      Vlastnost se vypíše jednou, s docstringem getteru; setter a deleter se vynechají.

   .. py:method:: test_setter_of_an_inherited_property_is_not_listed()

      Setter a deleter vlastnosti předka (``@Vzorek.hodnota.setter``) se vynechají také.

   .. py:method:: test_page_places_its_objects_into_the_module()

      Stránka nastaví modul direktivou ``py:currentmodule`` před první třídou.


.. py:class:: StalePageTests

   Ověří, že generátor smaže stránky, jejichž zdroj zmizel, a ostatní ponechá.

   **Metody:**

   .. py:method:: setUp()

      Připraví dočasný kořen a utiší výpis generátoru.

   .. py:method:: write()

      Zapíše soubor a vytvoří jeho adresář.

      :param path: Cesta relativní k dočasnému kořeni.
      :param text: Obsah souboru.
      :return: Absolutní cesta k zapsanému souboru.

   .. py:method:: remaining()

      Vrátí názvy stránek RST, které v adresáři zůstaly.

      :param directory: Cesta relativní k dočasnému kořeni.
      :return: Seřazené názvy souborů ``*.rst``.

   .. py:method:: toctree()

      Vrátí položky všech toctree z ``index.rst`` v adresáři.

      :param directory: Cesta relativní k dočasnému kořeni.
      :return: Položky toctree v pořadí, v jakém je index uvádí.

   .. py:method:: use_module_dirs()

      Přesměruje zdroje modulů do ``webclient/`` a jejich stránky do ``out/`` v dočasném kořeni.

   .. py:method:: test_module_page_without_source_is_removed()

      Stránka smazaného modulu zmizí, stránka existujícího modulu a ``index.rst`` zůstanou.

   .. py:method:: test_page_of_a_source_that_failed_to_generate_is_kept()

      Selže-li generování stránky, její dosavadní verze zůstane; smaže se jen stránka bez zdroje.

   .. py:method:: test_index_lists_the_pages_that_remain()

      Index uvede ponechanou stránku zdroje, jehož generování selhalo, ale ne stránku, která nevznikla.

   .. py:method:: test_page_of_an_unparseable_source_is_kept()

      Zdroj, který nejde naparsovat, si ponechá svou stránku i položku v indexu.

   .. py:method:: test_module_without_documented_sources_loses_its_index()

      Nezbude-li modulu žádná stránka, smaže se i jeho ``index.rst`` a modul se nehlásí jako zpracovaný.

   .. py:method:: test_subpackage_pages_are_kept_and_listed()

      Stránka modulu podbalíčku z ``DOCUMENTED_PACKAGES`` zůstane a index ji uvede.

   .. py:method:: test_module_run_drops_a_module_without_pages_from_the_top_level_index()

      Běh pro jeden modul, kterému nezbyla žádná stránka, ho vyřadí i z nadřazeného indexu.

   .. py:method:: test_module_run_lists_a_new_module_beside_the_others()

      Běh pro nový modul ho uvede v nadřazeném indexu a ostatní moduly v něm ponechá.

   .. py:method:: test_pages_of_a_removed_module_are_removed()

      Plný běh smaže stránky i adresář aplikace, která ze zdrojů zmizela, a nadřazený index ji neuvede.

   .. py:method:: test_docs_script_page_without_source_is_removed()

      Stránka smazaného skriptu z ``docs/`` zmizí i z indexu.

   .. py:method:: test_project_script_page_without_source_is_removed()

      Stránka smazaného souboru ze ``scripts/`` zmizí, stránky ostatních souborů zůstanou.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_generate_module_pages.py
   :language: python
   :linenos:
