Skript test_generate_compose_services.py
========================================

Automaticky generovaná dokumentace skriptu ``scripts/test_generate_compose_services.py``.

.. py:currentmodule:: scripts.test_generate_compose_services

Přehled modulu
--------------

Regresní testy tabulky služeb compose souborů v dokumentaci nasazení.

Třídy
------

.. py:class:: ComposeServiceSourceTests

   Ověří text buňky pro stažený obraz, lokální sestavení a nedefinovaný zdroj.

   **Metody:**

   .. py:method:: test_cell_states_pulled_image_or_local_build()

      Proměnná obrazu zůstane, tag a digest se vynechají a build uvede Dockerfile.

   .. py:method:: test_service_without_build_or_image_has_no_source()

      Služba bez ``build`` i ``image`` nemá z čeho vzít obraz.


.. py:class:: ComposeServicesTableTests

   Ověří obsah tabulky, zachování ručního textu a selhání bez přepsání stránky.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný projekt se soubory všech tří režimů nasazení.

   .. py:method:: write_page()

      Zapíše stránku s ručním textem kolem zadaného bloku.

      :param block: Text mezi úvodem a závěrem stránky.

   .. py:method:: write_inputs()

      Zapíše compose soubory a metadata podle aktuálních slovníků testu.

   .. py:method:: generate()

      Obnoví tabulku a vrátí výstup generátoru.

      :return: Dvojice (návratová hodnota kroku, vypsaný text).

   .. py:method:: assert_fails_naming()

      Ověří selhání, které jmenuje problém a stránku ponechá beze změny.

      :param name: Text, který musí výstup generátoru obsahovat.

   .. py:method:: test_rows_and_cells_follow_compose_files()

      Řádky jdou v pořadí prvního výskytu a buňky popisují zdroj obrazu v každém režimu.

   .. py:method:: test_generation_preserves_authored_text_and_is_idempotent()

      Ruční text kolem bloku zůstane a druhý běh nic nezmění.

   .. py:method:: test_stale_table_is_rewritten()

      Řádek služby, která už v compose není, z tabulky zmizí.

   .. py:method:: test_service_without_description_fails()

      Služba bez popisu v metadatech zastaví generování a je jmenována.

   .. py:method:: test_description_without_service_fails()

      Popis služby, kterou žádný popsaný compose soubor nedefinuje, zastaví generování.

   .. py:method:: test_service_defined_twice_within_one_mode_fails()

      Služba ve dvou souborech jednoho režimu by měla nejednoznačnou buňku.

   .. py:method:: test_non_utf8_compose_file_fails_without_traceback()

      NeUTF-8 compose soubor se ohlásí jako problém a stránku nepřepíše.

   .. py:method:: test_non_string_image_fails_without_traceback()

      Neplatná hodnota image se ohlásí jako problém a stránku nepřepíše.

   .. py:method:: test_invalid_image_with_build_fails_without_traceback()

      Neplatná hodnota image selže i u služby s build.

   .. py:method:: test_page_without_markers_fails()

      Bez značek se blok nevloží na začátek stránky, generování selže.

   .. py:method:: test_full_run_regenerates_table_and_reports_change()

      Plný běh tabulku obnoví a ohlásí kódem 1, aktuální tabulka vrátí 0.

   .. py:method:: test_dependency_docs_only_does_not_touch_the_table()

      Volba pro stránky závislostí tabulku služeb nespouští.


.. py:class:: RepositoryComposeServicesTests

   Ověří, že skutečné compose soubory repozitáře jsou úplně popsané.

   **Metody:**

   .. py:method:: test_repository_services_and_descriptions_match()

      Každá služba popsaných režimů má popis a žádný popis nezůstal bez služby.


Funkce
------

.. py:function:: table_rows(page)

   Vrátí řádky generované tabulky jako seznamy buněk včetně záhlaví.

   :param page: Úplný text stránky s generovaným blokem.
   :return: Seznam řádků; každý řádek je seznam textů buněk.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_generate_compose_services.py
   :language: python
   :linenos:
