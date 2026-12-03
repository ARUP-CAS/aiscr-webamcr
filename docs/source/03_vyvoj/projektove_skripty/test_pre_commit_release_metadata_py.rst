Skript test_pre_commit_release_metadata.py
==========================================

Automaticky generovaná dokumentace skriptu ``scripts/test_pre_commit_release_metadata.py``.

.. py:currentmodule:: scripts.test_pre_commit_release_metadata

Přehled modulu
--------------

Ověří, že vydání zapisuje verzi do ``CITATION.cff`` a npm manifestů a pushne je jediným commitem.

Třídy
------

.. py:class:: ReleaseWorkflowTests

   Statické kontroly formuláře vydání a pořadí kroků jobu ``update_files``.

   **Metody:**

   .. py:method:: test_release_form_has_no_citation_switch()

      Formulář vydání nenabízí vypnutí ``CITATION.cff`` a krok citace běží vždy.

   .. py:method:: test_release_files_are_written_before_the_only_push()

      Job zapíše oba druhy souborů vydání před jediným krokem, který pushuje.

   .. py:method:: test_order_check_rejects_push_before_version()

      Kontrola odmítne commit před zápisem verze i push z kroku citace.

   .. py:method:: test_release_steps_take_the_tag_from_their_environment()

      Nové kroky čtou tag z ``env`` kroku a jejich shellový zdroj neobsahuje výraz GitHub Actions.


.. py:class:: ReleaseStepExecutionTests

   Spustí skutečné kroky jobu ``update_files`` nad kopiemi souborů vydání a lokálním repozitářem.

   **Metody:**

   .. py:method:: setUp()

      Připraví izolovaný Git, npm a ``python3`` bez zásahu do uživatelské konfigurace.

   .. py:method:: run_step()

      Spustí skutečný blok workflow v Bashi s testovacím ``python3`` na začátku ``PATH``.

      :param script: Shellový zdroj kroku nebo kontrolní příkaz.
      :param cwd: Pracovní složka, v níž krok běží.
      :param values: Proměnné prostředí kroku, například ``NEW_TAG``.
      :return: Výsledek procesu s odděleným stdout a stderr.

   .. py:method:: git()

      Spustí Git s izolovanou konfigurací testu.

      :param cwd: Repozitář, v němž příkaz běží.
      :param arguments: Argumenty příkazu ``git``.
      :return: Standardní výstup příkazu bez okrajových bílých znaků.

   .. py:method:: seed()

      Vytvoří repozitář s kopiemi souborů vydání z této revize, s konci řádků LF.

      :param path: Složka nového repozitáře.
      :return: Cesta k repozitáři s jedním commitem na větvi ``main``.

   .. py:method:: manifest_versions()

      Přečte všechna pole kořenové verze z npm manifestů.

      :param path: Repozitář s ``package.json`` a ``package-lock.json``.
      :return: Trojice verzí z ``package.json``, kořene a ``packages[""]`` zámku.

   .. py:method:: write_root_versions()

      Přepíše kořenová pole verze npm manifestů bez npm, aby test určil, co kontrola kroku uvidí.

      Mění jen řádky kořenové verze a zachovává konce řádků LF, jak je zapisuje ``seed``.

      :param path: Repozitář s ``package.json`` a ``package-lock.json``.
      :param versions: Verze pro ``package.json``, kořen zámku a ``packages[""]`` zámku v tomto pořadí.

   .. py:method:: numstat()

      Vrátí počty změněných řádků npm manifestů.

      :param path: Repozitář, jehož změny se počítají.
      :param revision: Rozsah revizí; bez něj pracovní strom proti ``HEAD``.
      :return: Slovník ``soubor -> (přidané, odebrané)``.

   .. py:method:: test_version_step_writes_only_the_root_version_lines()

      Tag ``v2.0.0-alpha.3`` změní přesně tři řádky a opakovaný běh nad commitem už nic nemění.

   .. py:method:: test_version_step_refuses_a_tag_npm_does_not_write_as_given()

      Tag, který npm přepíše nebo odmítne, krok ukončí chybou se jménem tagu.

      Test nepředpokládá, jak npm runneru tag zpracuje: ať ho normalizuje, nebo odmítne, krok skončí nenulovým kódem
      a výstup uvede tag. Zprávu kontroly hodnot nezávisle na npm ověřuje
      ``test_value_check_names_each_root_version_field_left_behind``.

   .. py:method:: test_value_check_names_each_root_version_field_left_behind()

      Kontrola hodnot odmítne manifest s jedním nezapsaným kořenovým polem verze a pole i tag pojmenuje.

      Místo npm runneru běží prázdný ``npm`` z testovacího ``PATH``, takže výsledek nezávisí na verzi npm. Všechna
      tři pole mají verzi tagu kromě jednoho, které zůstane na ``1.0.0``; vypuštění kteréhokoli pole z kontroly hodnot
      tak některý běh tohoto testu odhalí.

   .. py:method:: test_version_step_refuses_changes_beyond_the_version_lines()

      Kontrola rozdílu odmítne manifest, ve kterém se kromě kořenové verze změnil i jiný řádek.

   .. py:method:: test_release_commit_carries_every_release_file_once()

      Kroky jobu pushnou jeden commit se třemi soubory vydání a opakovaný běh téhož dne nic nepushne.


Funkce
------

.. py:function:: load_workflow()

   Načte release workflow bez převodu hodnot, stejně jako ostatní regresní testy workflow.

   :return: Slovník workflow ``new-version.yml``.

.. py:function:: release_steps()

   Vrátí kroky jobu ``update_files``, který připravuje soubory vydání.

   :return: Seznam kroků jobu v pořadí workflow.

.. py:function:: release_step_errors(steps)

   Najde porušení pořadí, podmínek a pushů v krocích jobu ``update_files``.

   Zápis ``CITATION.cff`` i verze npm manifestů musí skončit dřív, než jediný krok commitne a pushne. Odmítnutý tag
   tak nezmění ``main`` a tag ukáže na commit se všemi soubory vydání.

   :param steps: Kroky jobu ``update_files``.
   :return: Popisy porušení; prázdný seznam znamená vyhovující job.

.. py:function:: step_run(name)

   Vrátí shellový zdroj kroku jobu ``update_files``.

   :param name: Název kroku ve workflow.
   :return: Text klíče ``run`` daného kroku.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/test_pre_commit_release_metadata.py
   :language: python
   :linenos:
