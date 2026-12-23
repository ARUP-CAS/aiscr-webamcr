Skript generate_module_docs
===========================

Dokumentace skriptu ``docs/generate_module_docs.py``.

.. py:currentmodule:: docs.generate_module_docs

Přehled modulu
--------------

Skript pro generování Sphinx dokumentace pro všechny Django moduly v webclient/
a jejich uložení do docs/source/04_django_aplikace/04_02_moduly/

Skript extrahuje docstringy z modulů a generuje podrobnou
reStructuredText dokumentaci pro každý adresář modulu.

Plný běh obnovuje i další generované stránky a bloky, mimo jiné tabulku služeb
compose souborů podle režimu nasazení v
docs/source/02_instalace_nasazeni/nasazovani.rst (popisy služeb jsou ručně
v docs/compose_services_meta.yaml; služba bez popisu nebo popis bez služby běh
ukončí kódem 1 a stránku nepřepíše). Pokud některý soubor ``docker-compose*.yml``
nelze přečíst, naparsovat nebo nemá platnou strukturu ``services`` či hodnoty
``image``, generování závislostí skončí kódem 2; problémy souborů
``git_docker-compose*.yml`` ukončí tabulku služeb kódem 1.

Použití::

    python3 generate_module_docs.py [--build] [--mode MODE] [--module MODULE]
                                    [--dependency-docs-only] [--verbose]

    Volby:
        --build         Také sestaví HTML dokumentaci (vyžaduje sphinx-build)
        --mode MODE     Režim generování: 'explicit' (výchozí) nebo 'autodoc'
                        - explicit: Zapisuje docstringy přímo do RST
                        - autodoc: Používá direktivy Sphinx autodoc
        --module MODULE Konkrétní modul ke zpracování (např. 'adb', 'core')
                        Pokud není zadáno, zpracuje všechny moduly
        --dependency-docs-only
                        Obnoví jen stránky závislostí v 12_zavislosti (Docker
                        image, JavaScript knihovny, inventář GitHub Actions)
        --verbose       Podrobnější výstup o zpracování souborů a modulů

    Příklad s virtuálním prostředím:
        source .venv/bin/activate && python3 generate_module_docs.py --build
        source .venv/bin/activate && python3 generate_module_docs.py --module core

Třídy
------

.. py:class:: DockerImageScanner

   Prohledává soubory projektu a sbírá tagy Docker image.

   Prochází všechny soubory ``docker-compose*.yml`` v kořenovém adresáři projektu
   a soubory :data:`DOCKER_IMAGE_DOCKERFILES`. Výsledkem je slovník mapující základní název image
   (bez tagu) na jeho plný tag.

   :param project_root: Kořenový adresář projektu.
   :type project_root: Path

   **Metody:**

   .. py:method:: __init__()

      Inicializuje scanner s kořenovým adresářem projektu.

      :param project_root: Kořenový adresář projektu.
      :type project_root: Path

   .. py:method:: collect_versions()

      Shromáždí verze image ze souborů docker-compose a z vybraných Dockerfile.

      Prochází nejprve compose soubory, poté :data:`DOCKER_IMAGE_DOCKERFILES`. Pro každý
      základní název image je uložen první nalezený plný tag (produkční soubory
      mají přednost díky pořadí vrácenému metodou :meth:`_ordered_compose_files`).

      :return: Slovník ``{základní název image: plný tag}``.
      :rtype: Dict[str, str]

   .. py:method:: _compose_images()

      Extrahuje plné tagy image ze souborů docker-compose.

      Soubory načítá jako YAML a čte klíč ``image`` u každé služby v ``services``,
      takže správně zpracuje i hodnoty zalomené na více řádků. Přeskočí proměnné
      (``${...}``), testovací image (``docker.io/library/test_*``) a služby bez
      image. Soubor, který nelze přečíst (včetně kódování jiného než UTF-8),
      naparsovat jako YAML nebo nemá platnou strukturu ``services`` či hodnoty
      ``image``, přeskočí s varováním na stderr.

      :return: Seznam plných tagů image (např. ``redis:8.4.0``).
      :rtype: List[str]

   .. py:method:: _dockerfile_images()

      Extrahuje image z direktiv FROM v souborech :data:`DOCKER_IMAGE_DOCKERFILES`.

      Neexistující soubory, ``scratch`` a odkazy na dřívější stage téhož souboru
      (bez ohledu na velikost písmen) přeskočí.

      :return: Seznam plných tagů image z direktiv FROM.
      :rtype: List[str]

   .. py:method:: _ordered_compose_files()

      Vrátí seznam souborů docker-compose seřazených podle priority.

      Produkční soubory (``docker-compose.yml``, ``docker-compose-proxy.yml``)
      jsou řazeny jako první, aby jejich verze image měly přednost při volání
      :meth:`collect_versions`.

      :return: Seřazený seznam cest k souborům docker-compose.
      :rtype: List[Path]

   .. py:method:: _base_image()

      Vrátí základní název image bez tagu a bez případného digestu.

      :param full_tag: Plný tag image (např. ``redis:8.4.0`` nebo ``redis:8.4.0@sha256:…``).
      :type full_tag: str
      :return: Název image bez tagu (např. ``redis``).
      :rtype: str


.. py:class:: JsLibrary

   Datová třída reprezentující jednu Node.js knihovnu.

   :param name: Název balíčku (např. ``bootstrap``).
   :type name: str
   :param version: Verze balíčku (např. ``5.3.8``).
   :type version: str
   :param license: Identifikátor licence (např. ``MIT``).
   :type license: str
   :param homepage: URL domovské stránky nebo repozitáře knihovny.
   :type homepage: str


.. py:class:: WorkflowAction

   Ověřený tvar externího odkazu a jeho umístění ve zdroji workflow.


Funkce
------

.. py:function:: vprint(*args, **kwargs)

   Vypíše zprávu pouze ve verbose režimu.

   :param args: Poziční argumenty předané do ``print()``.
   :param kwargs: Klíčové argumenty předané do ``print()``.

.. py:function:: check_content_changed(content, output_file)

   Zkontroluje, zda se obsah liší od existujícího souboru.

   :param content: Nový obsah k porovnání.
   :param output_file: Cesta k existujícímu souboru.
   :return: True, pokud se obsah změnil nebo soubor neexistuje

.. py:function:: extract_url_patterns(urls_file)

   Extrahujte vzory URL ze souboru urls.py.

   :param urls_file: Cesta k souboru urls.py.
   :return: Každý url_pattern je slovník s klíči: ``pattern``, ``view``, ```name```

.. py:function:: parse_path_call(node)

   Analyzuje volání path() nebo re_path() a extrahuje informace o vzoru URL.

   :param node: uzel AST představující volání path().
   :return: ```dict: {'pattern': str, 'view': str, 'name': str} or None```

.. py:function:: generate_url_routing_rst()

   Vygeneruje dokumentaci k směrování URL pro všechny moduly.

   Vytvoří docs/source/04_django_aplikace/04_01_core/url_routing.rst
   s tabulkami všech vzorů URL z urls.py každého modulu.

   :return: True, pokud úspěšné, jinak false

.. py:function:: extract_signals(signals_file)

   Extrahuje přijímače signálu ze souboru signals.py.

   :param signals_file: Cesta k souboru signals.py.
   :return: Seznam slovníků informací o signálech s klíči: ``function``, ``signal_type``, ``sender``, ```weak```

.. py:function:: parse_receiver_decorator(decorator, function_name)

   Analyzuje dekorátor @receiver() pro extrakci informací o signálu.

   :param decorator: AST Volací uzel představující @receiver()
   :param function_name: Název dekorované funkce
   :return: ```dict: {'function': str, 'signal_type': str, 'sender': str, 'weak': str} or None```

.. py:function:: generate_signals_rst()

   Vygeneruje dokumentaci signálů pro všechny moduly.

   Vytvoří docs/source/04_django_aplikace/04_01_core/signals.rst
   s tabulkami všech přijímačů signálů z každého modulu signals.py

   :return: True v případě úspěchu, False v opačném případě.

.. py:function:: extract_permissions(models_file)

   Extrahuje možnosti akcí z třídy Permissions v models.py.

   :param models_file: Cesta k souboru models.py.
   :return: Seznam názvů akcí (např. ``adb_smazat``, ```vb_smazat```)

.. py:function:: generate_permissions_rst()

   Vygeneruje dokumentaci oprávnění.

   Aktualizuje docs/source/04_django_aplikace/04_01_core/permissions.rst
   připojením seznamu všech definovaných akcí z Permissions.actionChoices
   za nadpis „Uživatelské akce řízené pomocí oprávnění”.

   :return: True, pokud úspěšné, jinak False.

.. py:function:: clean_comment_value(value)

   Odstraní obalové uvozovky/závorky z hodnoty komentáře.

   :param value: Parametr ``value`` pracuje se s atributy ``strip``.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: parse_comment_values(comment_text)

   Vrátí mapované hodnoty získané z inline komentáře XSD.

   :param comment_text: Číselná hodnota ``comment_text`` použitá při výpočtu nebo transformaci.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: get_following_comment(parent, element)

   Najde první uzel komentáře bezprostředně za daným elementem.

   :param parent: Parametr ``parent`` se předává do volání ``list()``.
   :param element: Parametr ``element`` ovlivňuje větvení podmínek.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: collect_choice_element_names(choice_element)

   Shromáždí názvy všech uzlů xs:element uvnitř bloku choice.

   :param choice_element: Parametr ``choice_element`` slouží jako vstup pro logiku funkce ``collect_choice_element_names``.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: format_choice_note(names)

   Naformátuje poznámku popisující možnosti uvnitř elementu choice.

   :param names: Kolekce ``names`` zpracovávaná touto funkcí.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: extract_elements_from_parent(parent, choice_context)

   Rekurzivně extrahuje definice elementů a zaznamená kontext choice, pokud existuje.

   :param parent: Parametr ``parent`` se předává do volání ``get_following_comment()``.
   :param choice_context: Kolekce ``choice_context`` zpracovávaná touto funkcí.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: extract_elements_from_complex_type(complex_type)

   Extrahuje řádky elementů z definice complexType.

   :param complex_type: Parametr ``complex_type`` slouží jako vstup pro logiku funkce ``extract_elements_from_complex_type``.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: extract_model_mappings(schema_root)

   Načte mapování z volby elementu amcr do řádků Model -> ComplexType.

   :param schema_root: Parametr ``schema_root`` pracuje se s atributy ``find``.
   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: extract_xsd_version(schema_root)

   Extrahuje atribut verze z kořenového prvku schématu XSD.

   :param schema_root: Kořenový prvek schématu XSD.
   :return: Verze (např. „2.2“) nebo „neznámá“, pokud nebyla nalezena

.. py:function:: extract_django_command_info(command_file)

   Extrahuje informace o dokumentaci ze souboru příkazů pro správu Django.

   :param command_file: Cesta k příkazovému souboru.
   :return: ```dict: {'name': str, 'help': str, 'docstring': str, 'arguments': list}```

.. py:function:: extract_command_arguments(add_arguments_node)

   Extrahuje definice argumentů z metody add_arguments.

   :param add_arguments_node: AST uzel metody add_arguments.
   :return: Seznam slovníků s informacemi o argumentech s klíči: ``name``, ``type``, ``help``, ```default```

.. py:function:: generate_management_commands_rst()

   Vygeneruje dokumentaci k příkazům pro správu.

   Vytvoří docs/source/04_django_aplikace/04_01_core/management_commands.rst
   s dokumentací ke všem příkazům pro správu Django v core/management/commands.

   :return: True, pokud úspěšné, jinak False.

.. py:function:: generate_export_structure_rst()

   Vygeneruje docs/source/05_integrace/export_structure.rst ze souboru amcr.xsd.

   :return: Hodnota vrácená funkcí podle aktuální logiky implementace.

.. py:function:: has_meaningful_code(source_file)

   Zkontroluje, zda soubor Python obsahuje smysluplný kód (nejen komentáře).

   Soubor, který nejde přečíst nebo naparsovat, se počítá jako smysluplný: generátor se pokusí
   vytvořit jeho stránku a chybu ohlásí, ale dosavadní stránku zdroje, který dál existuje, nesmaže.

   :param source_file: Cesta k souboru.
   :return: True, pokud soubor obsahuje smysluplný kód nebo ho nejde naparsovat; False, pokud
       obsahuje jen komentáře a docstringy.

.. py:function:: extract_docstrings(source_file)

   Extrahuje docstrings z modulu Python pomocí AST parsování.

   :param source_file: Cesta ke zdrojovému souboru.
   :return: tuple: (docstring modulu nebo None, třídy, funkce); třídy a funkce jsou seznamy slovníků.

.. py:function:: _is_property_accessor(function)

   Rozpozná setter nebo deleter vlastnosti, jejíž popis nese už getter.

   Setter a deleter mají stejný název jako getter; kdyby se vypsaly jako další metody,
   Sphinx by stejný objekt popsal dvakrát a ohlásil duplicitní popis. Rozpozná i setter
   vlastnosti zděděné od předka (``@Predek.<název>.setter``), jejíž getter popisuje předek.

   :param function: Uzel definice metody třídy.
   :return: True, pokud je metoda dekorovaná ``@<název>.setter`` nebo ``@<název>.deleter``,
       případně ``@<předek>.<název>.setter`` nebo ``@<předek>.<název>.deleter``.

.. py:function:: _signature_parameters(arguments)

   Vrátí parametry funkce v pořadí signatury bez výchozích hodnot.

   Zachová pouze poziční parametry s oddělovačem ``/``, ``*args``, holou
   ``*`` před pouze pojmenovanými parametry bez ``*args`` a ``**kwargs``,
   aby direktiva ``py:function`` odpovídala skutečné signatuře.

   :param arguments: Uzel ``ast.arguments`` dokumentované funkce.
   :return: Položky signatury v pořadí zdrojového kódu.

.. py:function:: _looks_like_sphinx_fieldlist(docstring)

   Vrátí True, pokud text vypadá jako Sphinx info pole (:param:, :return: atd.).

.. py:function:: _indent_docstring_lines(docstring, indent)

   Přidá ``indent`` k neprázdným řádkům; prázdné řádky ponechá prázdné.

.. py:function:: format_docstring_for_rst(docstring, indent)

   Formátuje docstring pro výstup RST v režimu explicit.

   Docstringy se Sphinx poli (:param:, :return:, …) se předají beze změny obsahu (jen odsazení).
   Google sekce (Args:, Returns:, …) se převedou na stejná Sphinx info pole.

   :param docstring: Docstring, který se má formátovat
   :param indent: Prefix odsazení pro každý řádek.
   :return: Seznam formátovaných řádků RST.

.. py:function:: generate_rst_explicit(source_file, module_name, module_title, module_description)

   Vygeneruje soubor RST s explicitním obsahem docstringu.

   :param source_file: Cesta k zdrojovému souboru.
   :param module_name: Plně kvalifikovaný název modulu; třídy a funkce stránky se v Sphinxu zařadí do něj,
       takže se stejnojmenné objekty z různých modulů nepřekrývají.
   :param module_title: Název souboru RST.
   :param module_description: Popis modulu.
   :return: Vygenerovaný obsah RST.

.. py:function:: generate_rst_autodoc(module_name, module_title, module_description)

   Vygeneruje soubor RST pomocí direktiv Sphinx autodoc.

   :param module_name: Plně kvalifikovaný název modulu.
   :param module_title: Název souboru RST`.
   :param module_description: HPopis modulu.
   :return: Vygenerovaný obsah RST.

.. py:function:: get_module_title_and_description(module_dir_name, filename)

   Předá příslušný název a popis souboru modulu.

   :param module_dir_name: Název adresáře modulu (např. ``adb``, ``core``).
   :param filename: Název souboru Python (např. ``models.py``).
   :return: tuple: (title, description)

.. py:function:: generate_rst_for_file(source_file, module_dir_name, output_dir, mode, package)

   Vygeneruje dokumentaci RST pro jeden soubor Python.

   :param source_file: Cesta ke zdrojovému souboru Python.
   :param module_dir_name: Název adresáře modulu.
   :param output_dir: Výstupní adresář pro soubory RST.
   :param mode: Režim generování (``autodoc`` nebo ``explicit``).
   :param package: Podbalíček aplikace se souborem (např. ``db_copy``); prázdný u modulů aplikace.
       Stránka modulu podbalíčku se jmenuje ``<podbalíček>.<modul>.rst``.
   :return: True v případě úspěchu, False v opačném případě.

.. py:function:: generate_index_rst(module_dir_name, pages, output_dir)

   Vygeneruje soubor index.rst s toctree všech stránek modulu.

   :param module_dir_name: Název adresáře modulu.
   :param pages: Názvy stránek modulu bez přípony, které v adresáři zůstaly.
   :param output_dir: Výstupní adresář.
   :return: True v případě úspěchu, False v opačném případě

.. py:function:: _remove_page(page)

   Smaže stránku RST, vypíše to a nastaví ``changes_detected``, takže hook ohlásí změnu jako u nové stránky.

   :param page: Cesta ke stránce, která se smaže.

.. py:function:: remove_stale_pages(output_dir, page_stems)

   Smaže stránky RST, ke kterým už ve zdrojích není soubor, a vrátí stránky, které zůstaly.

   Zachová ``index.rst`` a stránky všech zdrojů, které generátor zpracovává, i když se jejich
   stránku tentokrát nepodařilo vygenerovat. Ostatní soubory ``*.rst`` zbyly po smazaném nebo
   přeskočeném zdroji: nevede na ně žádný toctree a Sphinx by je hlásil jako osiřelé.

   Index se pak sestaví z vrácených stránek, ne ze zdrojů, jejichž stránka vznikla v tomto běhu:
   ponechaná stránka zdroje, jehož generování selhalo, tak v indexu zůstane, a stránka, která
   nevznikla vůbec, se do indexu nedostane.

   :param output_dir: Výstupní adresář jedné skupiny stránek (modul, skripty v ``docs/`` nebo ``scripts/``).
   :param page_stems: Názvy stránek bez přípony, které patří zpracovaným zdrojům.
   :return: Seřazené názvy stránek bez přípony, které v adresáři zůstaly, kromě ``index``.

.. py:function:: process_module(module_dir_name, mode)

   Zpracuje jeden adresář modulu.

   Index modulu vypíše stránky, které po smazání stránek bez zdroje zůstaly. Nezůstane-li žádná,
   smaže se i ``index.rst``, takže modul vypadne i z nadřazeného indexu, který uvádí adresáře
   modulů s ``index.rst``.

   :param module_dir_name: Název adresáře modulu.
   :param mode: Režim generování (``autodoc`` nebo ``explicit``).
   :return: True, pokud modulu zůstala aspoň jedna stránka.

.. py:function:: get_all_modules()

   Získá všechny adresáře modulů Django z webového klienta.

   :return: Seznam názvů adresářů modulů.

.. py:function:: remove_stale_module_dirs(modules)

   Smaže stránky RST v adresářích, ke kterým ve webovém klientu není zpracovávaný modul.

   Takový adresář zbyl po smazané nebo přeskočené aplikaci. Nadřazený index se sestavuje z adresářů
   s ``index.rst``, takže by jeho zastaralé stránky uvedl. Adresář se smaže, pokud v něm po
   stránkách nic dalšího nezůstalo.

   :param modules: Názvy modulů, jejichž adresáře stránek zůstanou.

.. py:function:: generate_all_modules(mode, specific_module)

   Vygeneruje soubory RST pro všechny moduly nebo konkrétní modul.

   V každém běhu pak smaže stránky aplikací, které ze zdrojů zmizely, a přepíše nadřazený index
   podle adresářů modulů, které mají ``index.rst``. Běh jen pro jeden modul tak nadřazený index
   nerozbije ani nezúží.

   :param mode: Režim generování (``autodoc`` nebo ``explicit``).
   :param specific_module: Konkrétní modul, který se má zpracovat, nebo None pro všechny.
   :return: True, pokud má stránky aspoň jeden zpracovaný modul.

.. py:function:: _update_modules_index_rst()

   Přepíše docs/source/04_django_aplikace/04_02_moduly/index.rst.

   Uvede každý adresář modulu, ve kterém je ``index.rst``, a rozdělí moduly na doménové
   a systémové/integrační. Index tak odpovídá stránkám, které existují, ať běh zpracoval všechny
   moduly, nebo jen jeden. Změnu obsahu ohlásí nastavením ``changes_detected``.

.. py:function:: generate_rst_for_docs_script(source_file, output_dir, mode)

   Vygeneruje dokumentaci RST pro jeden Python skript v adresáři docs/.

   :param source_file: Cesta ke zdrojovému souboru Python v docs/.
   :param output_dir: Výstupní adresář pro soubory RST.
   :param mode: Režim generování (``autodoc`` nebo ``explicit``).
   :return: True v případě úspěchu, False v opačném případě.

.. py:function:: generate_docs_scripts_index_rst(pages, output_dir)

   Vygeneruje index.rst pro dokumentační skripty v docs/.

   :param pages: Názvy stránek skriptů bez přípony, které v adresáři zůstaly.
   :param output_dir: Výstupní adresář.
   :return: True v případě úspěchu, False v opačném případě.

.. py:function:: generate_docs_scripts_docs(mode)

   Vygeneruje RST dokumentaci pro všechny ``*.py`` skripty v ``docs/``.

   :param mode: Režim generování (``autodoc`` nebo ``explicit``).
   :return: True, pokud byl vygenerován alespoň jeden soubor.

.. py:function:: get_script_language(script_name)

   Vrátí jazyk pro zvýraznění syntaxe podle přípony souboru.

   :param script_name: Parametr ``script_name`` předává se do volání ``Path()``.
   :return: Vrací hodnotu typu ``str`` (str).

.. py:function:: get_script_doc_name(script_name)

   Vrátí bezpečný název RST souboru pro skript.

   :param script_name: Parametr ``script_name`` předává se do volání ``sub()``, vstupuje do návratové hodnoty.
   :return: Vrací hodnotu typu ``str`` (výsledek volání ``lower()``).

.. py:function:: generate_rst_for_project_script(source_file, output_dir)

   Vygeneruje RST dokumentaci pro jeden soubor v adresáři scripts/.

   :param source_file: Parametr ``source_file`` předává se do volání ``get_script_doc_name()``, ``get_script_language()``, pracuje se s atributy ``name``.
   :param output_dir: Parametr ``output_dir`` slouží jako vstup pro logiku funkce ``generate_rst_for_project_script``.
   :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.

.. py:function:: generate_project_scripts_index_rst(toctree_entries, output_dir)

   Vygeneruje index.rst pro skripty v adresáři scripts/.

   :param toctree_entries: Názvy stránek souborů bez přípony, které v adresáři zůstaly.
   :param output_dir: Parametr ``output_dir`` slouží jako vstup pro logiku funkce ``generate_project_scripts_index_rst``.
   :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.

.. py:function:: generate_project_scripts_docs()

   Vygeneruje RST dokumentaci pro soubory v ``scripts/``.

   :return: Vrací hodnotu typu ``bool`` podle vyhodnocení podmínek.

.. py:function:: build_docs()

   Vytvoří HTML dokumentaci pomocí Sphinx.

   :return: True, pokud se sestavení podařilo, False v opačném případě.

.. py:function:: _fetch_dockerhub_odkaz(image)

   Načte zdrojovou URL pro Docker Hub image (best-effort, bez autentizace).

   :param image: Základní název image, např. ``grafana/grafana-enterprise``.
   :type image: str
   :return: Řetězec zdrojové URL, nebo prázdný řetězec při chybě nebo nepodporovaném registru.
   :rtype: str

.. py:function:: _is_git_ignored(path)

   Zjistí, zda je soubor ignorovaný gitem (``.gitignore`` apod.).

   Využívá ``git check-ignore``. Pokud git není dostupný nebo příkaz selže,
   soubor se považuje za sledovaný (vrací ``False``), aby kontrola zůstala
   konzervativní mimo git repozitář.

   :param path: Cesta k souboru ke kontrole.
   :type path: Path
   :return: True, pokud je soubor ignorovaný gitem, jinak False.
   :rtype: bool

.. py:function:: _parse_compose_versions(project_root)

   Parsuje všechny soubory docker-compose*.yml a DOCKER_IMAGE_DOCKERFILES v project_root
   a hledá direktivy image: a FROM. Vrátí slovník mapující základní název image na plný tag.

   Priorita: docker-compose.yml / docker-compose-proxy.yml (produkce) jako první,
   poté ostatní soubory.

   :param project_root: Kořenový adresář projektu.
   :type project_root: Path
   :return: Slovník ``{základní název image: plný tag}``.
   :rtype: Dict[str, str]

.. py:function:: _check_missing_meta_images(versions, images_meta)

   Vrátí seznam základních názvů image nalezených v docker-compose a DOCKER_IMAGE_DOCKERFILES,
   které nejsou pokryty žádným záznamem v docker_images_meta.yaml.

   Proměnné reference na image (``${...}``) v compose souborech jsou již filtrovány
   třídou DockerImageScanner, takže jsou kontrolovány pouze konkrétní názvy image.

   :param versions: Slovník ``{základní název image: plný tag}`` z docker-compose souborů.
   :type versions: Dict[str, str]
   :param images_meta: Seznam metadatových záznamů z docker_images_meta.yaml.
   :type images_meta: List[Dict[str, str]]
   :return: Seřazený seznam základních názvů image chybějících v metadatech.
   :rtype: List[str]

.. py:function:: _load_odkaz_cache()

   Načte mezipaměť odkazů DockerHub ze souboru ``docker_images_odkaz_cache.yaml``.

   Pokud soubor neexistuje, vrátí prázdný slovník.

   :return: Slovník ``{název image: URL}`` s dříve uloženými odkazy.
   :rtype: Dict[str, str]

.. py:function:: _save_odkaz_cache(cache)

   Uloží mezipaměť odkazů DockerHub do souboru ``docker_images_odkaz_cache.yaml``.

   :param cache: Slovník ``{název image: URL}`` k uložení.
   :type cache: Dict[str, str]

.. py:function:: _fetch_missing_links(image_keys, cache)

   Načte DockerHub odkazy pouze pro image, které ještě nejsou v mezipaměti, paralelně.

   :param image_keys: Seznam základních názvů image, pro které se mají načíst odkazy.
   :type image_keys: List[str]
   :param cache: Existující mezipaměť odkazů ``{název image: URL}``.
   :type cache: Dict[str, str]
   :return: Aktualizovaná mezipaměť včetně nově načtených odkazů.
   :rtype: Dict[str, str]

.. py:function:: generate_docker_images_rst()

   Vygeneruje dokumentaci Docker image.

   :return: True v případě úspěchu, False v opačném případě.
   :rtype: bool

.. py:function:: _build_section_header(title, description)

   Vytvoří záhlaví sekce RST.

   :param title: Název sekce.
   :type title: str
   :param description: Popis sekce.
   :type description: str
   :return: Seznam řádků RST záhlaví sekce.
   :rtype: List[str]

.. py:function:: _build_image_block(entry, versions, hub_cache)

   Sestaví RST blok pro jeden Docker image.

   :param entry: Metadatový záznam image z docker_images_meta.yaml.
   :type entry: Dict[str, str]
   :param versions: Slovník ``{základní název image: plný tag}`` z docker-compose souborů.
   :type versions: Dict[str, str]
   :param hub_cache: Mezipaměť odkazů DockerHub ``{název image: URL}``.
   :type hub_cache: Dict[str, str]
   :return: Seznam řádků RST bloku pro daný image.
   :rtype: List[str]

.. py:function:: _strip_digest(full_tag)

   Odstraní z odkazu na image připnutý digest, aby tag zůstal čitelný.

   :param full_tag: Odkaz na image, případně ve tvaru ``název:tag@sha256:…``.
   :type full_tag: str
   :return: Odkaz bez části za ``@``.
   :rtype: str

.. py:function:: _extract_version(full_tag)

   Extrahuje verzi tagu z plného tagu Docker image; připnutý digest ignoruje.

   :param full_tag: Plný tag image (např. ``redis:8.4.0`` nebo ``redis:8.4.0@sha256:…``).
   :type full_tag: str
   :return: Verze tagu (např. ``8.4.0``), nebo ``latest`` pokud tag není přítomen.
   :rtype: str

.. py:function:: load_json(path)

   Načte a vrátí obsah JSON souboru.

   :param path: Cesta k JSON souboru.
   :type path: Path
   :return: Deserializovaný obsah JSON souboru.
   :rtype: dict

.. py:function:: normalize_repo_url(url)

   Normalizuje URL repozitáře pro zobrazení v dokumentaci.

   Odstraní prefix ``git+``, převede ``git://host/…`` na ``https://host/…``
   (prohlížeče ``git://`` nepodporují spolehlivě) a ořízne příponu ``.git``.

   :param url: Surová URL repozitáře (např. ``git+https://github.com/foo/bar.git``).
   :type url: str
   :return: Normalizovaná URL (např. ``https://github.com/foo/bar``).
   :rtype: str

.. py:function:: npm_package_page_url(package_name)

   Vrátí kanonickou URL stránky balíčku na https://www.npmjs.com/.

   Používá se jako záložní odkaz, když v ``node_modules`` není k dispozici
   ``homepage`` ani ``repository`` (např. při běhu generátoru bez ``npm install``).
   Scoped balíčky (``@scope/name``) se kódují s ``%2F`` místo lomítka v cestě.

   :param package_name: Název balíčku z ``package.json`` (např. ``leaflet`` nebo ``@types/node``).
   :type package_name: str
   :return: URL ve tvaru ``https://www.npmjs.com/package/...``.
   :rtype: str

.. py:function:: _parse_generated_js_library_column(rst_content, column)

   Z existujícího RST vytáhne mapu ``název balíčku → hodnota sloupce`` z generovaného bloku.

   Parsuje řádky ``list-table`` mezi značkami ``.. BEGIN GENERATED NODEJS LIBRARIES``
   a ``.. END GENERATED NODEJS LIBRARIES``. Řádek záhlaví tabulky
   (``Název knihovny``) se přeskočí, stejně jako řádky s prázdnou hodnotou
   ve zvoleném sloupci.

   Očekává stejný čtyřřádkový tvar řádků tabulky jako :func:`build_rst_table`;
   ruční zalamování buněk může parsování rozhodit.

   :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
   :type rst_content: str
   :param column: Index sloupce za názvem knihovny (``1`` verze, ``2`` licence, ``3`` odkaz).
   :type column: int
   :return: Slovník ``{název balíčku: hodnota}`` pro neprázdné hodnoty.
   :rtype: Dict[str, str]

.. py:function:: parse_preserved_js_library_links(rst_content)

   Z existujícího RST vytáhne mapu ``název balíčku → odkaz`` z generovaného bloku.

   Slouží k zachování odkazů při běhu bez ``node_modules`` (např. CI), aby se
   nepřepisovaly platné URL hodnotami z :func:`npm_package_page_url`.

   :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
   :type rst_content: str
   :return: Slovník ``{název balíčku: URL}`` pro neprázdné odkazy.
   :rtype: Dict[str, str]

.. py:function:: parse_preserved_js_library_licenses(rst_content)

   Z existujícího RST vytáhne mapu ``název balíčku → licence`` z generovaného bloku.

   Slouží k zachování licencí při běhu bez ``node_modules`` (např. CI) u balíčků,
   jejichž záznam v ``package-lock.json`` neobsahuje pole ``license``
   (např. ``jquery``) — bez zálohy by se sloupec Licence vyprázdnil.

   :param rst_content: Obsah souboru ``javascript_knihovny.rst`` (nebo ekvivalent).
   :type rst_content: str
   :return: Slovník ``{název balíčku: licence}`` pro neprázdné licence.
   :rtype: Dict[str, str]

.. py:function:: load_dependencies(package_json)

   Načte produkční závislosti ze slovníku ``package.json``.

   :param package_json: Deserializovaný obsah souboru ``package.json``.
   :type package_json: dict
   :return: Slovník ``{název balíčku: verze}`` z pole ``dependencies``.
   :rtype: Dict[str, str]

.. py:function:: load_lock_licenses(lock_file)

   Načte licence balíčků ze souboru ``package-lock.json``.

   Prochází sekci ``packages`` lock souboru a extrahuje pole ``license``
   pro každý záznam pod klíčem ``node_modules/<název>``.

   :param lock_file: Cesta k souboru ``package-lock.json``.
   :type lock_file: Path
   :return: Slovník ``{název balíčku: licence}``.
   :rtype: Dict[str, str]

.. py:function:: read_node_module_metadata(project_root, name, expected_version)

   Načte licenci a URL domovské stránky balíčku z adresáře ``node_modules``.

   Pokud soubor ``package.json`` daného balíčku neexistuje, vrátí dvojici
   prázdných řetězců. Pole ``license`` může být řetězec nebo objekt s klíčem
   ``type`` (starší formát npm). URL repozitáře je normalizována pomocí
   :func:`normalize_repo_url`.

   Je-li zadána očekávaná verze, metadata jiné či neznámé instalované verze
   se nepoužijí. Generátor tak nespojí verzi z manifestu s URL či licencí
   zastaralého lokálního balíčku; vypíše upozornění s doporučením ``npm ci``.

   :param project_root: Kořenový adresář projektu obsahující ``node_modules``.
   :type project_root: Path
   :param name: Název balíčku (např. ``bootstrap``).
   :type name: str
   :param expected_version: Přesný pin z manifestu; ``None`` vypne kontrolu instalované verze.
   :type expected_version: Optional[str]
   :return: Dvojice ``(licence, homepage_url)``.
   :rtype: tuple[str, str]

.. py:function:: collect_libraries(project_root, dependencies, lock_licenses, preserved_links, preserved_licenses)

   Sestaví seznam Node.js knihoven obohacený o licence a URL.

   Pro každou závislost z ``dependencies`` nejprve hledá licenci v ``lock_licenses``
   (ze souboru ``package-lock.json``), a pokud ji nenajde, čte ji přímo
   ze souboru ``package.json`` v ``node_modules``; chybí-li i tam, použije se
   licence z ``preserved_licenses`` (poslední generovaný blok v RST). Homepage se čte z
   ``node_modules`` pouze při shodě instalované verze s přesným pinem z manifestu.
   Nesouhlasící metadata se nepoužijí ani pro licenci. Chybí-li platná homepage,
   použije se dříve uložený odkaz z ``preserved_links``
   (poslední generovaný blok v RST — stabilizuje CI bez ``npm ci``), jinak URL
   stránky balíčku na npm (:func:`npm_package_page_url`). Nový balíček bez
   uloženého odkazu tedy dostane vždy npm URL. Záznamy jsou seřazeny abecedně
   podle názvu balíčku.

   :param project_root: Kořenový adresář projektu obsahující ``node_modules``.
   :type project_root: Path
   :param dependencies: Slovník ``{název balíčku: verze}`` z ``package.json``.
   :type dependencies: Dict[str, str]
   :param lock_licenses: Slovník ``{název balíčku: licence}`` z ``package-lock.json``.
   :type lock_licenses: Dict[str, str]
   :param preserved_links: Volitelně odkazy z existujícího generovaného bloku RST.
   :type preserved_links: Optional[Dict[str, str]]
   :param preserved_licenses: Volitelně licence z existujícího generovaného bloku RST.
   :type preserved_licenses: Optional[Dict[str, str]]
   :return: Seřazený seznam objektů :class:`JsLibrary`.
   :rtype: List[JsLibrary]

.. py:function:: build_rst_table(rows)

   Sestaví RST blok s tabulkou Node.js knihoven.

   Vygeneruje sekci dokumentace ve formátu ``list-table`` ohraničenou
   značkami ``BEGIN_MARKER`` a ``END_MARKER``, která obsahuje sloupce
   Název knihovny, Verze, Licence a Odkaz.

   :param rows: Seznam záznamů Node.js knihoven k zobrazení v tabulce.
   :type rows: List[JsLibrary]
   :return: Řetězec s RST obsahem tabulky včetně ohraničujících značek.
   :rtype: str

.. py:function:: load_static_vendor_libraries(manifest_file)

   Načte knihovny vložené jako statické soubory z manifestu ``webclient/static_vendor.json``.

   :param manifest_file: Cesta k manifestu.
   :type manifest_file: Path
   :return: Položky pole ``libraries`` seřazené podle názvu; prázdný seznam, pokud manifest chybí.
   :rtype: List[dict]

.. py:function:: build_static_rst_table(libraries)

   Sestaví RST blok s tabulkou knihoven vložených jako statické soubory.

   Tabulka je ohraničena značkami ``STATIC_BEGIN_MARKER`` a ``STATIC_END_MARKER``
   a obsahuje sloupce Název knihovny, Verze, Licence, Úpravy a Odkaz. Sloupec
   Úpravy obsahuje poznámku z manifestu, u upravených knihoven s prefixem ``Upraveno.``

   :param libraries: Položky manifestu z :func:`load_static_vendor_libraries`.
   :type libraries: List[dict]
   :return: Řetězec s RST obsahem tabulky včetně ohraničujících značek.
   :rtype: str

.. py:function:: insert_generated_block(content, block, begin_marker, end_marker)

   Vloží nebo nahradí generovaný blok mezi značkami v RST obsahu.

   :param content: Původní text souboru (např. ``.rst``).
   :param block: Nový generovaný úsek včetně značek začátku a konce.
   :param begin_marker: Značka začátku bloku (výchozí blok Node.js knihoven).
   :param end_marker: Značka konce bloku.
   :return: Obsah po vložení bloku, jinak ``block`` předřazený před ``content``.

.. py:function:: mapping_value(node, key)

   Vrátí položku YAML mapy bez převodu klíče ``on`` na boolean.

   :param node: Uzel mapy nebo jiný YAML uzel.
   :param key: Hledaný název položky.
   :return: Uzel hodnoty, nebo ``None`` při chybějící položce.

.. py:function:: action_nodes(document)

   Vybere volání akcí a reusable workflows, nikoli text shellu.

   :param document: Kořen parsovaného workflow.
   :return: Iterátor uzlů ``uses`` na úrovni jobů a jejich kroků.

.. py:function:: parse_workflow_actions(text, filename)

   Načte externí akce s úplným SHA a skutečným komentářem vydání.

   :param text: Úplný zdroj workflow v YAML.
   :param filename: Název zdroje uváděný v záznamech a diagnostice.
   :return: Odkazy v pořadí zdroje; lokální volání jsou vynechána.
   :raises ValueError: Při neplatném YAML, mutabilním odkazu či chybějící verzi.

.. py:function:: action_reference_errors(text, filename)

   Vrátí diagnostiku stejného parseru, který používá inventář.

   :param text: Úplný zdroj workflow v YAML.
   :param filename: Název uváděný v diagnostice spolu s číslem řádku.
   :return: Seznam chyb; existenci SHA v upstream repozitáři neověřuje.

.. py:function:: generate_github_actions_rst()

   Obnoví inventář GitHub Actions ze skutečných YAML odkazů bez síťových volání.

   :return: True po úspěšném zpracování včetně prázdného inventáře.
   :raises ValueError: Při neplatném workflow nebo odkazu; dokumentaci nepřepíše.

.. py:function:: generate_js_libraries_rst()

   Vygeneruje tabulku Node.js JavaScript knihoven pro javascript_knihovny.rst.

   Licence se berou z ``package-lock.json``, pak z ``node_modules``, nakonec
   z existujícího generovaného bloku v souboru; odkazy nejprve z ``node_modules``,
   při jejich absenci z existujícího generovaného bloku v souboru, jinak z
   :func:`npm_package_page_url`. Pro aktualizaci odkazů z metadat balíčků
   (homepage, repository) je potřeba mít nainstalované závislosti (``npm ci``).
   Metadata z ``node_modules`` se použijí pouze při shodě instalované verze
   s přesným pinem v ``package.json``; zastaralá instalace vypíše upozornění
   a použijí se stejné záložní zdroje jako při chybějící instalaci.

   :return: True v případě úspěchu, False v opačném případě.
   :rtype: bool

.. py:function:: compose_service_source(definition)

   Popíše, odkud režim nasazení bere obraz služby.

   Klíč ``build`` má přednost před ``image``, protože Compose obraz v takovém případě
   sestaví a ``image`` použije jen jako jeho název. U sestavení vrátí cestu k Dockerfile
   relativně ke kořeni repozitáře (výchozí název ``Dockerfile``, kontext ``.`` se
   vynechá). U staženého obrazu vrátí jeho název bez tagu a digestu, aby aktualizace
   verzí obrazů tabulku nepřepisovaly.

   :param definition: Definice jedné služby ze sekce ``services`` compose souboru.
   :type definition: Dict[str, Any]
   :return: Text buňky tabulky ve tvaru „build <Dockerfile>“ nebo „obraz <název>“
       (cesta i název jako inline literál), případně None, pokud služba nemá
       ``build`` ani neprázdnou řetězcovou hodnotu ``image``. Platnost hodnoty
       ``image`` před voláním ověřuje :func:`collect_compose_services`.
   :rtype: Optional[str]

.. py:function:: collect_compose_services(root)

   Sestaví řádky tabulky služeb ze souborů všech režimů nasazení.

   Řádky jsou v pořadí prvního výskytu: režimy zleva doprava, soubory v pořadí
   režimu a služby v pořadí souboru. Každý řádek má jednu buňku za režim; None
   znamená, že režim službu nespouští. Chybějící nebo nečitelný soubor, službu
   definovanou v jednom režimu dvakrát a službu bez ``build`` i ``image`` nebo s neplatnou
   hodnotou ``image`` vrátí jako problém.

   :param root: Kořenový adresář projektu s compose soubory.
   :type root: Path
   :return: Dvojice (řádky ``{služba: buňky}``, seznam problémů); při neprázdném
       seznamu problémů nejsou řádky úplné.
   :rtype: Tuple[Dict[str, List[Optional[str]]], List[str]]

.. py:function:: load_compose_service_descriptions(meta_file)

   Načte ručně psané popisy služeb ze sekce ``services`` metadatového souboru.

   Bílé znaky v popisu sloučí do mezer, aby se popis vešel do jedné buňky tabulky.
   Prázdný popis vynechá, takže se služba dále hlásí jako služba bez popisu.

   :param meta_file: Cesta k souboru ``docs/compose_services_meta.yaml``.
   :type meta_file: Path
   :return: Dvojice (popisy ``{služba: popis}``, seznam problémů se souborem samotným).
   :rtype: Tuple[Dict[str, str], List[str]]

.. py:function:: build_compose_services_block(rows, descriptions)

   Vytvoří generovaný RST blok s tabulkou služeb včetně značek začátku a konce.

   :param rows: Řádky z :func:`collect_compose_services`.
   :type rows: Dict[str, List[Optional[str]]]
   :param descriptions: Popisy z :func:`load_compose_service_descriptions`; musí
       obsahovat každou službu z ``rows``.
   :type descriptions: Dict[str, str]
   :return: Blok ``list-table`` s jedním sloupcem za režim nasazení.
   :rtype: str

.. py:function:: generate_compose_services_rst()

   Obnoví tabulku služeb compose souborů na stránce ``nasazovani.rst``.

   Služby čte ze souborů režimů :data:`COMPOSE_DEPLOYMENT_MODES`, popisy
   z ``docs/compose_services_meta.yaml``. Před zápisem ověří, že každá služba má
   popis, každý popis patří definované službě a stránka obsahuje obě značky bloku.
   Při jakémkoli problému vypíše dotčené názvy, nastaví ``changes_detected`` a stránku
   nepřepíše; běh skončí kódem 1, případně kódem 2 při neplatném souboru
   ``docker-compose*.yml``, který ukončí i generování závislostí. Problémy souborů
   ``git_docker-compose*.yml`` končí kódem 1.

   :return: True, pokud je tabulka aktuální nebo byla přepsána; False při problému.
   :rtype: bool

.. py:function:: generate_dependency_docs()

   Obnoví generované stránky závislostí v ``docs/source/12_zavislosti/``.

   Postupně obnoví stránku Docker image, stránku JavaScript knihoven a inventář
   GitHub Actions. Volá ji plný běh generátoru i volba ``--dependency-docs-only``,
   kterou pre-commit CI spouští před hooky; změněný soubor nastaví
   ``changes_detected``. Pokud některý ``docker-compose*.yml`` soubor nelze načíst
   nebo nemá platnou strukturu ``services`` či hodnoty ``image``, generování
   skončí výjimkou ``SystemExit`` s kódem 2.

   :raises ValueError: Při neplatném odkazu na externí akci ve workflow; inventář se nepřepíše.
   :raises SystemExit: Když některý ``docker-compose*.yml`` soubor nelze načíst nebo nemá platnou strukturu ``services`` či hodnoty ``image``; generování skončí kódem 2.

.. py:function:: main()

   Hlavní funkce pro spuštění generátoru dokumentace.
