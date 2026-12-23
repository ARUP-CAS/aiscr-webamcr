Skript test_generate_docker_images.py
=====================================

Automaticky generovaná dokumentace skriptu ``scripts/test_generate_docker_images.py``.

.. py:currentmodule:: scripts.test_generate_docker_images

Přehled modulu
--------------

Regrese čtení odkazů na container image, které generátor dokumentace vypisuje v přehledu image.

Třídy
------

.. py:class:: DockerImageReferenceTests

   Ověří, že připnutý digest nezmění název image ani zobrazenou verzi.

   **Metody:**

   .. py:method:: test_digest_is_ignored_for_name_and_version()

      Odkaz s digestem i bez něj dá stejný název a stejnou verzi.

   .. py:method:: test_pinned_compose_images_keep_their_metadata_key()

      Připnuté image v compose souboru se spárují se záznamem metadat podle názvu bez tagu.

   .. py:method:: test_versions_of_built_images_come_from_their_dockerfiles()

      Verze image služby, která má v compose jen ``build:``, se čte z ``FROM`` jejího Dockerfile.

   .. py:method:: test_from_syntax_variants_yield_only_external_images()

      Příznaky, velikost písmen, ``scratch`` a odkazy na dřívější stage nezkreslí seznam základních image.

   .. py:method:: test_wrapped_image_value_is_read_whole()

      Hodnota ``image:`` zalomená na další řádek se načte celá, ne jako prázdný název.

   .. py:method:: test_unreadable_compose_file_is_skipped()

      Neplatný YAML ani soubor mimo UTF-8 neshodí sběr verzí, ostatní soubory se načtou.

   .. py:method:: test_compose_file_without_services_is_skipped()

      Soubor bez mapování services se přeskočí s varováním a označí jako chyba.

   .. py:method:: test_malformed_service_definition_is_skipped()

      Služba bez mapování nebo s neplatnou hodnotou image se označí jako chyba.

   .. py:method:: test_warning_components_are_single_line()

      Znaky nového řádku v názvu služby nerozdělí varování do více řádků.

   .. py:method:: test_parse_compose_versions_marks_read_error()

      Chyba compose souboru označí běh generování závislostí jako neúspěšný.

   .. py:method:: test_compose_read_error_exits_generation()

      Nečitelný compose soubor ukončí generování závislostí nenulovým kódem.

   .. py:method:: test_compose_read_error_detected_before_missing_metadata()

      Chyba compose souboru se pozná i při chybějícím docker_images_meta.yaml.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_generate_docker_images.py
   :language: python
   :linenos:
