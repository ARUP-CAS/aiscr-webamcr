Skript test_check_container_image_reference_parity.py
=====================================================

Automaticky generovaná dokumentace skriptu ``scripts/test_check_container_image_reference_parity.py``.

.. py:currentmodule:: scripts.test_check_container_image_reference_parity

Funkce
------

.. py:function:: _compose(*services)

   Popis není k dispozici.

.. py:function:: test_cross_fix_reports_missing_prod_literal_when_not_whitelisted()

   Ověří chybu pro literální repo bez produkčního literálu i whitelistu.

.. py:function:: test_cross_fix_allows_whitelisted_dev_only_repo()

   Potvrdí, že explicitně whitelisted dev-only repo nevrací chybu.

.. py:function:: test_cross_fix_updates_mismatched_repo_present_in_prod()

   Při fix režimu přepíše pin na produkční referenci, pokud repo existuje v prod.

.. py:function:: test_cross_fix_skips_non_literal_images_without_error()

   Neliterální image musí zůstat mimo cross-file porovnání bez falešné chyby.

.. py:function:: test_cross_fix_deduplicates_missing_prod_repo_errors()

   Stejné chybějící repo v jednom consumer compose má být nahlášeno jen jednou.

.. py:function:: _write_root(root, service_yaml)

   Založí dočasný kořen repozitáře s ``fedora/Dockerfile`` a jednou službou v dev compose.

   :param root: Adresář, do kterého se soubory zapíší.
   :param service_yaml: Řádky definice služby ``fcrepo`` bez odsazení.
   :return: Cesta k vytvořenému dev compose.

.. py:function:: test_built_service_named_after_base_image_is_reported(tmp_path, tag, fix)

   Služba s ``build:`` pojmenovaná jako základní image je chyba i při shodném tagu a ``--fix`` ji nemění.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
   :param tag: Tag image ``fcrepo/fcrepo`` v dev compose.
   :param fix: Zda kontrola běží v opravném režimu.

.. py:function:: test_scan_dockerfile_matches_stage_names_case_insensitively()

   Odkaz na dřívější stage s jinou velikostí písmen není externí image.

.. py:function:: test_collision_check_covers_git_proxy_compose(tmp_path)

   Kolize jmen se hlásí i v ``git_docker-compose-proxy.yml``.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.

.. py:function:: test_built_service_without_image_passes(tmp_path)

   Služba s ``build:`` bez ``image:`` projde bez chyby.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.

.. py:function:: test_base_image_without_build_is_not_a_name_collision()

   Přímé použití základního image bez ``build:`` není kolize a srovnává se s produkcí.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_check_container_image_reference_parity.py
   :language: python
   :linenos:
