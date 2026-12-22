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

.. py:function:: test_cross_fix_uses_dockerfile_source_for_repo_alignment()

   Repo může být srovnáno podle lokálního Dockerfile zdroje pravdy.

.. py:function:: test_cross_fix_reports_dockerfile_source_drift()

   Drift vůči Dockerfile source of truth musí vrátit chybu.

.. py:function:: _write_fcrepo_root(root, compose_tag, dockerfile_tag)

   Založí dočasný kořen repozitáře s dev compose a ``fedora/Dockerfile``.

   :param root: Adresář, do kterého se soubory zapíší.
   :param compose_tag: Tag image ``fcrepo/fcrepo`` v dev compose.
   :param dockerfile_tag: Tag image ``fcrepo/fcrepo`` ve ``FROM`` souboru ``fedora/Dockerfile``.
   :return: Cesta k vytvořenému dev compose.

.. py:function:: test_fcrepo_drift_against_fedora_dockerfile_is_reported(tmp_path)

   Rozdílný tag fcrepo v dev compose a ``fedora/Dockerfile`` je chyba a soubor se nemění.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.

.. py:function:: test_fcrepo_matching_fedora_dockerfile_passes(tmp_path, fix)

   Shodný tag fcrepo projde bez chyby a bez zápisu i v režimu ``--fix``.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
   :param fix: Zda kontrola běží v opravném režimu.

.. py:function:: test_fcrepo_fix_aligns_compose_to_fedora_dockerfile(tmp_path, compose_tag)

   Režim ``--fix`` srovná compose na pin z Dockerfile, i když je tag v compose novější.

   :param tmp_path: Dočasný adresář pytestu použitý jako kořen repozitáře.
   :param compose_tag: Výchozí tag image ``fcrepo/fcrepo`` v dev compose.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_check_container_image_reference_parity.py
   :language: python
   :linenos:
