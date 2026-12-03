Skript test_deploy_readiness.py
===============================

Automaticky generovaná dokumentace skriptu ``scripts/test_deploy_readiness.py``.

Přehled modulu
--------------

Izolované testy připravenosti nasazení a předání chyb.

Třídy
------

.. py:class:: DeploymentReadinessTest

   Spouští wrapper s náhradami všech vnějších operací.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný adresář nasazení a náhradní příkazy.

   .. py:method:: run_wrapper()

      Spustí wrapper s náhradami a krátkým limitem čekání.

      :param scenario: Simulovaný stav úlohy služby.
      :param failure: Případné selhání předběžného kroku.
      :return: Výsledek podprocesu s návratovým kódem a výstupem.

   .. py:method:: test_healthy_new_candidate_records_tag()

      Zdravý nový kandidát se zaznamená jako poslední úspěšná verze.

   .. py:method:: test_missing_unready_and_wrong_candidates_preserve_tag()

      Neověřený nebo nesprávný kandidát předchozí verzi nepřepíše.

   .. py:method:: test_failed_readiness_reports_task_state_and_docker_error()

      Neúspěšná kontrola vypíše stav úloh i chybu Dockeru na výstup a do logu nasazení.

   .. py:method:: test_failed_prerequisites_preserve_tag()

      Selhání předběžného kroku ponechá předchozí úspěšnou verzi.

   .. py:method:: test_checkout_cannot_replace_the_active_controller()

      Starší checkout nesmí odstranit pomocníka ani nahradit nasazovací skript.

   .. py:method:: test_release_workflow_uses_the_bundled_controller()

      Workflow zachová nový controller i při přepnutí na starší release.

   .. py:method:: test_dev_test_workflow_uses_the_bundled_controller()

      Starý controller na serveru nesmí přepsat značku úspěšného release.

   .. py:method:: test_stalled_docker_command_is_killed()

      Zaseknutý Docker nemůže zablokovat zdravotní kontrolu ani závěrečný výpis stavu.


.. py:class:: DeploymentHelperFailureTest

   Ověří předání chyb nasazovacího pomocníka bez použití Dockeru.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný adresář a náhrady příkazů.

   .. py:method:: run_helper()

      Spustí pomocný skript s nastaveným simulovaným selháním.

      :param failure: Typ chyby, kterou má náhradní Docker vrátit.
      :param arguments: Argumenty nasazovacího skriptu.
      :return: Výsledek podprocesu s návratovým kódem a výstupem.

   .. py:method:: test_remove_failure_is_nonzero()

      Chyba odstranění stacku vrátí nenulový kód.

   .. py:method:: test_stack_inspection_failure_is_nonzero()

      Chyba zjišťování stacku se nevyhodnotí jako jeho nepřítomnost.

   .. py:method:: test_network_pull_and_deploy_failures_are_nonzero()

      Chyby sítě, stažení a nasazení se předají volajícímu.

   .. py:method:: test_success_remains_zero()

      Úspěšné nasazení i aktualizace služeb zachovají nulový návratový kód.

   .. py:method:: test_update_failures_are_nonzero()

      Chyba aktualizace služby, chybějící stack i chyba jeho zjištění se předají volajícímu.

   .. py:method:: test_missing_value_and_unknown_option_are_nonzero()

      Chybějící tag nebo neznámá volba neskončí úspěchem.


.. py:class:: TestStackDeployFailureTest

   Ověří, že skript testovacího nasazení předá chybu volajícímu.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný adresář a náhrady příkazů.

   .. py:method:: run_script()

      Spustí skript testovacího nasazení s nastaveným simulovaným selháním.

      :param failure: Typ chyby, kterou má náhradní Docker vrátit.
      :param option: Přepínač nasazovacího skriptu.
      :return: Výsledek podprocesu s návratovým kódem a výstupem.

   .. py:method:: test_failed_build_does_not_deploy()

      Neúspěšné sestavení obrazu skončí chybou a stack se nenasadí.

   .. py:method:: test_deploy_and_removal_failures_are_nonzero()

      Chyba nasazení i odstranění stacku se předá volajícímu.

   .. py:method:: test_success_remains_zero()

      Úspěšné odstranění i nasazení vrátí nulový kód.


.. py:class:: SeleniumRunnerStatusTest

   Ověří, že pád spouštěče testů neskončí jako úspěšný běh.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný adresář pro výsledky a náhrady příkazů.

   .. py:method:: run_runner()

      Spustí ``webclient/run_tests.py`` s náhradou testů, které svůj výstup vypisují se zpožděním.

      :param output: Simulovaný výstup ``manage.py test``.
      :param returncode: Simulovaný návratový kód ``manage.py test``.
      :return: Dvojice návratového kódu spouštěče a obsahu souhrnu, nebo ``None``, pokud souhrn nevznikl.

   .. py:method:: test_failed_tests_are_reported_by_the_summary()

      Neúspěšné testy skončí nulovým kódem, aby workflow stáhl výsledky a vyhodnotil souhrn.

   .. py:method:: test_run_without_results_is_nonzero()

      Pád před vypsáním výsledků vrátí chybu a nevytvoří souhrn.

   .. py:method:: test_start_script_returns_the_runner_status()

      Spouštěcí skript předá návratový kód spouštěče ve všech režimech na popředí.


.. py:class:: WebImagePolicyGateTest

   Ověří umístění kontroly matice v sestavovaném runtime obrazu.

   **Metody:**

   .. py:method:: test_runtime_checks_packaged_application_before_publication()

      Runtime vrstva spouští kontrolu po kopírování aplikace a před startem.


Funkce
------

.. py:function:: executable(path, content)

   Vytvoří náhradní příkaz v izolovaném dočasném adresáři.

   :param path: Cesta k vytvořenému souboru.
   :param content: Tělo náhradního shellového příkazu.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_deploy_readiness.py
   :language: python
   :linenos:
