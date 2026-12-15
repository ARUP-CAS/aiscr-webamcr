Skript test_pre_commit_actions_trust.py
=======================================

Automaticky generovaná dokumentace skriptu ``scripts/test_pre_commit_actions_trust.py``.

.. py:currentmodule:: scripts.test_pre_commit_actions_trust

Přehled modulu
--------------

Ověří neměnné odkazy na GitHub Actions a zachování jejich aktualizací.

Třídy
------

.. py:class:: ActionReferenceTests

   Záměrně poškodí odkazy a ověří odmítnutí i přesnou diagnostiku.

   **Metody:**

   .. py:method:: workflow()

      Sestaví malý workflow s jedním krokem.

      :param reference: Testovaný obsah položky ``uses``.
      :param comment: Text za odkazem na stejném řádku.
      :return: Zdroj YAML se známým číslem řádku volání.

   .. py:method:: test_rejects_mutable_or_malformed_references()

      Tagy, větve, zkrácené či nehexadecimální SHA musí selhat.

   .. py:method:: test_requires_full_release_comment()

      Samotné SHA a komentáře bez úplné verze nejsou přijaty.

   .. py:method:: test_accepts_pins_subpaths_quoted_values_and_local_calls()

      Podporuje subpath akcí, uvozovky i lokální reusable workflow.

   .. py:method:: test_ignores_comments_and_shell_uses_text()

      Zakomentované kroky a podobný text v shellu nejsou závislosti.

   .. py:method:: test_reusable_workflow_jobs_are_checked()

      Externí reusable volání nezmizí při kontrole pouze kroků.

   .. py:method:: test_flow_mapping_comment_is_not_a_quoted_string()

      Verze v jiném řetězci nenahradí skutečný komentář vydání.

   .. py:method:: test_repository_action_references()

      Zkontroluje aktivní volání ve všech YAML workflow repozitáře.

   .. py:method:: test_shared_flow_comment_is_rejected_for_steps_and_reusable_jobs()

      Jeden komentář nesmí označit verzi dvou odlišných volání na řádku.

   .. py:method:: test_duplicate_mapping_keys_fail_before_reference_traversal()

      Duplicitní uses, jobs ani steps nesmí skrýt druhou závislost.

   .. py:method:: test_dependabot_update_contract()

      Zachová týdenní aktualizace do test a obě existující skupiny.

   .. py:method:: test_registry_covers_retained_third_party_actions()

      Nová third-party závislost bez záznamu registru neprojde kontrolou.

   .. py:method:: test_retained_scanning_and_signing_calls()

      Převod pinů zachová dvě Trivy volání a instalátor Cosign.

   .. py:method:: test_shared_ssh_helper_and_dev_serialization()

      Oba SSH kroky používají společné uvozování a DEV operace sdílejí zámek.


.. py:class:: CredentialScopeTests

   Ověří, že přihlašovací údaje vydání a aplikace pre-commit čtou jen jejich joby.

   **Metody:**

   .. py:method:: jobs()

      Načte všechny joby všech workflow.

      :return: Trojice názvu souboru, identifikátoru jobu a jeho definice.

   .. py:method:: test_release_credentials_stay_in_release_jobs()

      Jen joby vydání deklarují release a jen ony čtou klíč vydání nebo zapisovací token Docker Hub.

   .. py:method:: test_deployment_jobs_read_uniform_secrets_from_their_environment()

      Nasazení volí prostředí podle vstupu, testy DEV čtou DEV a žádný job nečte secret s příponou prostředí.

   .. py:method:: test_pre_commit_fixes_and_scout_use_their_own_credentials()

      Opravné PR mintuje aplikace pre-commit a Docker Scout čte samostatný token mimo prostředí.

   .. py:method:: test_publishing_job_may_create_attestation_storage_records()

      Publikační job deklaruje artifact-metadata: write a volající job vydání mu ho předává.


.. py:class:: SSHTestCase

   Připraví izolované prostředí pro skutečný agent a náhrady síťových operací.

   **Metody:**

   .. py:method:: setUp()

      Připraví dočasný klíč a náhrady pouze vzdálených operací.

   .. py:method:: result_fixture()

      Připraví nezávisle sestavený vzdálený balík s kontrolními otisky.

      :param content: Bajty číselného souhrnu.
      :param identity: Identita pokusu.
      :param state: Stav výsledku.
      :param code: Návratový kód testů.
      :param mode: Režim výběru.
      :param number: Číslo testu.

   .. py:method:: write_tool()

      Vytvoří klienta, který místo síťového připojení ověří identitu agenta.

      :param name: Název příkazu v izolovaném PATH.
      :param body: Shellové tělo testovací náhrady.

   .. py:method:: run_shell()

      Spustí shell bez zděděného uživatelského agenta a vzdálené sítě.

      :param script: Skutečný blok workflow nebo kontrolní shellový příkaz.
      :param values: Proměnné předané pouze tomuto testovacímu kroku.
      :return: Výsledek procesu s odděleným stdout a stderr.

   .. py:method:: release_agent()

      Ukončí pouze testem vytvořený agent i při selhání assertion.

   .. py:method:: workflow_source()

      Ověří checkout revize workflow a vrátí soubory, které z ní deployment čte.

      :param steps: Kroky deployment workflow.
      :return: Cílová složka checkoutu a relativní cesty jeho sparse checkoutu.

   .. py:method:: deployment_workspace()

      Připraví dvě oddělené složky podle deklarace checkoutu v deployment workflow.

      :param steps: Kroky deployment workflow.
      :param tag: Název testovaného tagu.
      :param helper: Zda jsou dostupné soubory z revize workflow.
      :param tag_has_helper: Zda stejné soubory obsahuje také tag.
      :return: Kořen lokálního checkoutu tagu.

   .. py:method:: agent_environment()

      Načte proměnné, které by GitHub přenesl do samostatného kroku.

      :return: Socket a PID načtené ze skutečného souboru GITHUB_ENV.

   .. py:method:: workflow_script()

      Nahradí vstupy GitHub Actions bez změny řízení SSH kroku.

      Domovská složka je pro každý test dočasná, takže ``known_hosts`` zapisuje sdílený pomocník mimo uživatelský profil.

      :param script: Zdroj shellového kroku se vstupy GitHub Actions.
      :return: Blok workflow se syntetickým hostem.

   .. py:method:: assert_trusted_host()

      Ověří záznamy hostitele a na POSIX i oprávnění 700 a 644.

      :param lines: Očekávané řádky souboru ``known_hosts``.

   .. py:method:: assert_agent_stopped()

      Ověří nedostupnost zaznamenaného socketu po skutečném úklidu.


.. py:class:: SSHAgentTests

   Spustí skutečný agent a shell workflow s izolovanými SSH/SCP klienty.

   **Metody:**

   .. py:method:: test_identity_survives_ssh_and_scp_steps_then_cleanup()

      Klíč s CRLF funguje pro SSH a výsledková SCP bez opětovného načtení.

   .. py:method:: test_invalid_key_fails_without_persisting_or_logging_it()

      Neplatný klíč zastaví inicializaci a trap odstraní vytvořený agent.

   .. py:method:: test_cleanup_after_remote_or_result_failure()

      Stejný always cleanup ukončí agent po chybě SSH i SCP.

   .. py:method:: test_cleanup_is_safe_when_setup_did_not_run()

      Chyba VPN před inicializací nesmí poškodit cizí agent.


.. py:class:: SSHHelperTests

   Spustí sdílený pomocník SSH samostatně, se skutečným agentem a dočasným domovem.

   **Metody:**

   .. py:method:: test_load_key_strips_carriage_returns()

      Klíč s CRLF se načte do agenta, který volající uklidí svým trapem.

   .. py:method:: test_invalid_key_reports_annotation_and_caller_trap_stops_agent()

      Neplatný klíč vrátí chybu s anotací, bez obsahu klíče, a trap volajícího agent ukončí.

   .. py:method:: test_trust_host_appends_with_restricted_modes()

      Záznam hostitele se připojí a nastaví 700 pro složku i 644 pro soubor, i když složka existovala volněji.

   .. py:method:: test_workflows_load_keys_and_hosts_only_through_the_helper()

      Žádný krok obou workflow nenačítá klíč ani nezapisuje host mimo sdílený pomocník.


.. py:class:: SummaryResultTests

   Ověří skutečný výsledkový krok, aktuální identitu a publikaci až po ověření.

   **Metody:**

   .. py:method:: setUp()

      Připraví skutečný jednorázový agent a izolované klienty.

   .. py:method:: execute_result()

      Spustí nezměněný krok s jedním samostatným výsledkem.

      :param content: Souhrn simulovaného vzdáleného pokusu.
      :param state: Stav pokusu.
      :param code: Návratový kód testů.
      :param edit: Volitelná mutace vzdáleného balíku.
      :return: Výsledek skutečného shellového kroku.

   .. py:method:: assert_rejected()

      Ověří neúspěch bez publikovaných částečných výstupů.

      :param content: Neplatný souhrn.
      :param edit: Mutace balíku.
      :return: Neúspěšný výsledek kroku.

   .. py:method:: test_valid_counts_preserve_reporting_and_failure_status()

      Pořadí, CRLF, poslední řádek a úvodní nuly zachovají výsledek.

   .. py:method:: test_noop_and_error_are_explicit_and_cannot_reuse_spreadsheet()

      No-op nemá starý artefakt; chyba nikdy nemá úspěšné nulové počty.

   .. py:method:: test_error_cause_is_reported_once_as_escaped_data()

      Příčina chyby je v souhrnu i v jediné anotaci a nespustí další příkaz workflow.

   .. py:method:: test_malformed_binary_and_command_summaries_publish_nothing()

      Celé neplatné souhrny i příkazové canary jsou data a nezveřejní nic.

   .. py:method:: test_old_only_missing_mixed_and_malicious_outcomes_are_rejected()

      Identita, chybějící soubory a nebezpečné cesty selžou před publikací.

   .. py:method:: test_summary_rejection_still_allows_unconditional_agent_cleanup()

      Chyba validace ponechá always úklidu možnost ukončit agent.

   .. py:method:: test_expected_failure_only_counts_and_counter_corruption()

      Skutečný workflow přijme očekávané selhání, ale odmítne rozporná metadata.


.. py:class:: DeploymentAgentTests

   Ověří omezení klíče a celý životní cyklus agenta v jediném deployment kroku.

   **Metody:**

   .. py:method:: test_deployment_key_is_step_scoped_and_agent_stops_on_every_exit()

      Úspěch, chyba SSH i neplatný klíč zachovají výsledek a uvolní agent.


.. py:class:: VPNTests

   Spustí skutečné kroky VPN s náhradou OpenVPN, která řeší cesty jako skutečný klient.

   **Metody:**

   .. py:method:: setUp()

      Načte kroky obou workflow a nahradí sudo, OpenVPN a ping záznamem volání.

   .. py:method:: step()

      Vrátí krok workflow podle názvu.

      :param workflow: Název workflow bez přípony.
      :param name: Název kroku.
      :return: Definice kroku.

   .. py:method:: checkout()

      Připraví checkout, ze kterého daný workflow spouští VPN.

      Deployment dostane checkout tagu s cizí konfigurací a symbolickým odkazem na místě klíče
      a oddělenou revizi workflow podle sparse checkoutu. Workflow testů čte vlastní revizi.

      :param workflow: Název workflow bez přípony.
      :return: Kořen checkoutu a cesta konfigurace, kterou má OpenVPN použít.

   .. py:method:: run_vpn()

      Spustí nastavení a připojení VPN s hodnotami secrets pouze v prostředí kroku.

      :param workflow: Název workflow bez přípony.
      :param workspace: Kořen checkoutu jako GITHUB_WORKSPACE.
      :return: Výsledky kroků nastavení a připojení.

   .. py:method:: test_vpn_steps_take_values_only_from_their_environment()

      Kroky VPN nemají výraz ve zdroji shellu a kontrola vložený výraz odhalí.

   .. py:method:: test_openvpn_uses_workflow_revision_config_and_private_key_material()

      OpenVPN čte konfiguraci revize workflow a soubory VPN jen z vlastní složky běhu.

   .. py:method:: test_wait_step_passes_the_server_address_as_data()

      Adresa serveru z prostředí dojde do ping beze změny a nic z ní se nevykoná.


.. py:class:: ProvenanceTests

   Spustí kontrolu původu nad skutečným repozitářem Git a náhradou ``gh``, která zaznamená volání.

   **Metody:**

   .. py:method:: setUp()

      Připraví repozitář s tagem v historii main i mimo ni a načte kroky nasazení.

   .. py:method:: verify()

      Spustí skutečný krok kontroly původu v checkoutu tagu.

      :param tag: Tag vydání s předponou ``v``.
      :param source: Zdroj image ze vstupu workflow.
      :param values: Další proměnné náhrady ``gh``.
      :return: Výsledek kroku.

   .. py:method:: calls()

      Načte argumenty volání ``gh`` oddělené znakem NUL.

      :return: Seznam argumentů každého volání.

   .. py:method:: test_provenance_runs_before_any_credential_and_feeds_the_ssh_step()

      Kontrola předchází VPN i SSH a krok SSH bere digesty jen z jejích výstupů.

   .. py:method:: test_tag_from_main_with_attested_images_yields_three_digests()

      Tag v historii main a ověřené image dají tři digesty pro oba registry.

   .. py:method:: test_tag_outside_main_is_refused_before_any_image_check()

      Tag mimo historii main skončí chybou dřív, než se ověří jakýkoli image.

   .. py:method:: test_image_without_provenance_or_with_ambiguous_digest_is_refused()

      Chybějící atestace i nejednoznačný digest zastaví nasazení s názvem image.


.. py:class:: WorkflowInputTests

   Spustí validaci a dvě shellové interpretace transportu bez připojení k serveru.

   **Metody:**

   .. py:method:: setUp()

      Nahradí vzdálený host lokálním POSIX shellem a zaznamená argumenty příkazů.

   .. py:method:: operations()

      Načte záznamy s NUL oddělovači, které zachovávají i uvozovky a nové řádky.

      :return: Dvojice názvu operace a původních argumentů v pořadí volání.

   .. py:method:: test_validation_precedes_connection_and_uses_the_same_input_environment()

      Konfigurace nepředá neveřejné vstupy do zdroje shellu a validuje před VPN.

   .. py:method:: test_tag_normalization_preserves_valid_releases_and_rejects_shell_syntax()

      Tagy se normalizují jako data a škodlivý obsah se nevykoná před kontrolou.

   .. py:method:: test_invalid_test_inputs_stop_before_remote_execution()

      Neplatné režimy, boolean a čísla ukončí workflow před spuštěním SSH.

   .. py:method:: test_all_modes_and_optional_deployment_keep_their_remote_arguments()

      Skutečný vzdálený skript obdrží všechny argumenty a zachová tři režimy testů.

   .. py:method:: test_reference_names_are_literal_through_both_shells()

      Uvozovky a substituce ve validním názvu reference zůstanou jediným argumentem.

   .. py:method:: test_consuming_deployment_reproduces_old_transport_and_stops_on_failure()

      Čtení stdin reprodukuje původní přeskočení testů; chyba nasazení testy zastaví.

   .. py:method:: digest_values()

      Sestaví proměnné kroku SSH s ověřenými digesty.

      :param overrides: Náhrady jednotlivých digestů.
      :return: Proměnné ``WEB_DIGEST``, ``PROXY_DIGEST`` a ``REDIS_DIGEST`` a cesta záznamu.

   .. py:method:: test_deployment_transport_preserves_source_and_tag_arguments()

      Deployment předá normalizovaný tag, oba zdroje a ověřené digesty beze změny přes vzdálený shell.

   .. py:method:: test_malformed_digest_stops_the_remote_body_before_deployment()

      Digest mimo tvar sha256 se odmítne na serveru dřív, než se změní pracovní kopie či stack.

   .. py:method:: test_missing_workflow_helper_stops_before_ssh()

      Chybějící pomocníci workflow zastaví krok před agentem i při dostupné kopii v tagu.


Funkce
------

.. py:function:: vpn_expression_steps(steps)

   Vrátí kroky VPN, jejichž shellový zdroj obsahuje výraz GitHub Actions.

   :param steps: Kroky jobu workflow.
   :return: Názvy kroků VPN s ``${{`` ve zdroji shellu.

.. py:function:: tree_snapshot(path)

   Zachytí obsah složky včetně cílů symbolických odkazů.

   :param path: Kořen sledované složky.
   :return: Slovník relativních cest na obsah souboru nebo cíl odkazu.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_pre_commit_actions_trust.py
   :language: python
   :linenos:
