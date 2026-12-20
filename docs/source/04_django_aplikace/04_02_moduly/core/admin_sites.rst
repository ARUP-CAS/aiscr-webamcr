CORE admin_sites
================

Modul admin_sites.

.. py:currentmodule:: core.admin_sites

Třídy
------

.. py:class:: AmcrCustomAdminSite

   Vlastní admin site AMČR s reorganizovanou strukturou menu a správou dat.

   **Metody:**

   .. py:method:: get_app_list()

      Reorganizuje seznam aplikací v admin rozhraní do požadované struktury menu.

      :param request: HTTP požadavek.
      :param app_label: Volitelný label aplikace pro filtrování.
      :return: Vrací reorganizovaný seznam aplikací.

   .. py:method:: _read_file()

      Načte CSV/XLSX soubor se seznamem identifikátorů a převede jej na DataFrame.

      :param uploaded_file: Nahraný soubor z formuláře; podle ``content_type`` se načte jako CSV nebo Excel.
      :param context: Slovník kontextu pro šablonu; při chybě čtení nebo neplatném formátu se do něj uloží klíč ``error``.
      :return: DataFrame s jedním sloupcem ``ident_cely`` indexovaným touto hodnotou, nebo ``None`` při chybě.

   .. py:method:: update_doi()

      Zpracuje hromadnou aktualizaci DOI/IGSN podle nahraného seznamu identifikátorů.

      :param request: HTTP požadavek; u ``POST`` od superuživatele validuje formulář, připraví job v Redis a vrátí stránku průběhu.
      :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou spuštěného jobu.

   .. py:method:: update_metadata_file_upload()

      Zpracuje hromadnou aktualizaci metadat ve Fedora repozitáři.

      :param request: HTTP požadavek; u ``POST`` od superuživatele validuje formulář, připraví job v Redis a vrátí stránku průběhu.
      :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou spuštěného jobu.

   .. py:method:: update_katastry_file_upload()

      Zpracuje hromadný přepočet katastrů u záznamů Projekt/AZ/SN.

      Přijímá CSV/XLSX se sloupcem ``ident_cely`` (jeden záznam na řádek),
      založí job v Redis pod prefixem ``update_katastry_`` a deleguje vlastní
      zpracování na :class:`heslar.views.ContinueKatastrProcessing` (polovaný
      z JS na stránce průběhu).

      :param request: HTTP požadavek; ``POST`` od superuživatele validuje formulář a připraví job.
      :return: Odpověď ``TemplateResponse`` s formulářem nebo stránkou průběhu.

   .. py:method:: _import_performed_action_labels()

      Vrátí mapu kódů akcí importu na jejich lidsky čitelné popisky.

      :return: Slovník ``{kód akce: přeložený popisek}`` pro zobrazení ve stavu importu.

   .. py:method:: _import_directory_settings()

      Načte nastavení importu z ``CustomAdminSettings`` (``import_directory_settings``).

      :return: Slovník nastavení; prázdný, pokud nastavení chybí nebo není platný JSON.

   .. py:method:: _import_directory_configured()

      Zjistí, zda je nakonfigurovaný a dostupný adresář pro import binárních souborů.

      :return: ``True``, pokud je ``DIRECTORY_PATH`` nastavený a ukazuje na existující adresář.

   .. py:method:: _import_data_form()

      Vytvoří prázdný formulář importu s výchozími hodnotami pro prázdné buňky z nastavení importu.

      Výchozí hodnoty jsou v klíči ``NULL_VALUES`` v ``import_directory_settings`` jako text oddělený
      čárkou (např. ``"NA, null"``); prázdný text znamená, že prázdná je jen buňka bez textu. Bez klíče
      pole předvyplní výchozí hodnoty samotného pole formuláře (``ImportDataAdminForm.null_values``).

      :return: Instance ``ImportDataAdminForm``.

   .. py:method:: _render_lock_busy()

      Vykreslí stránku s hláškou ``import_is_running`` — globální lock drží jiný admin.

      Symetrický protějšek k ``_render_import_polling_ui`` pro větev „jiný admin má lock“.
      Kontext se nedotýká dat importu ani validace.

      :param request: HTTP požadavek.
      :param context: Základní kontext šablony (``app_list``, ``maintenance`` …).
      :return: ``TemplateResponse`` s hláškou o běžícím importu jiného admina.

   .. py:method:: _render_import_polling_ui()

      Vykreslí polling UI navázané na běžící nebo terminální importní úlohu ``job_id``.

      Do kontextu vkládá pouze ne-datové položky (URL, popisek akce, volbu pokračování po chybě,
      hodnotu pro prázdné buňky, konfigurace adresáře);
      veškerá importní a validační data si stránka tahá z progress endpointu.

      :param request: HTTP požadavek.
      :param context: Základní kontext šablony (``app_list``, ``maintenance`` …).
      :param job_id: Identifikátor importní úlohy, na kterou se stránka naváže.
      :return: ``TemplateResponse`` s polling UI bez validačních dat v kontextu.

   .. py:method:: import_data()

      Přijme nahraný ZIP hromadného importu a zařadí jeho validaci do fronty (accept-and-enqueue).

      Validace ani import už neběží v HTTP požadavku: POST komprimovaný ZIP nastageuje
      do Redis po chuncích, získá globální importní lock, nastaví fázi ``validating`` a dispatchne
      ``cron.tasks.run_data_import_validation``. Stránka pak jen polluje progress endpoint —
      žádná importní ani validační data se nevykreslují z kontextu POSTu.

      Znovuotevření stránky (GET) se naváže na běžící úlohu daného uživatele přes
      ``import_data_current_job_{user_id}``.

      Paměťová charakteristika: ``data_file.read()`` načte celý komprimovaný upload
      (~200-330 MB pro max. úlohu) najednou do RAM web workeru a slicing chunků drží druhou
      referenci — přechodný špičkový nárůst ~250-500 MB na jeden upload. Globální lock serializuje
      uploady, takže špičkuje jen jeden uWSGI worker; buffery se uvolní návratem požadavku.

      :param request: HTTP požadavek; při ``POST`` od superuživatele zvaliduje formulář a zařadí
          validaci do fronty.
      :return: ``TemplateResponse`` s polling UI, upload formulářem nebo chybovou hláškou.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.

   .. py:method:: import_reports()

      Zobrazí index uložených XLSX reportů hromadného importu (zákaznický požadavek).

      Report je jediný trvalý záznam importu (bez nového DB modelu — zákaznické rozhodnutí),
      takže tato stránka dělá historii reportů dohledatelnou i po expiraci Redis klíčů a po
      uzavření polling UI dané úlohy.

      :param request: HTTP požadavek; přístup mají pouze superuživatelé.
      :return: ``TemplateResponse`` se seznamem reportů a odkazy ke stažení.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.

   .. py:method:: db_copy()

      Stránka kopie DB: stav průběžné kopie, poslední selhání, snapshoty, schémata čekající na smazání a akce.

      Schémata čekající na smazání (pracovní a vyřazená) mají velikost a stav: pracovní schéma běžící
      úlohy, schéma držené jiným spojením, nebo schéma, které smaže příští úloha; smazat je ze stránky
      nelze. Akce ``refresh`` a ``snapshot`` zařadí Celery úlohu, ``delete`` smaže snapshot hned. Žádná akce
      nezačne, když zámek importu drží hromadný import nebo jiná úloha kopie; heslo zapisujícího účtu
      se nikde nezobrazuje.

      :param request: HTTP požadavek; ``POST`` s polem ``action`` provede akci.
      :return: ``TemplateResponse`` stránky kopie DB.
      :raises PermissionDenied: Pokud přihlášený uživatel není superuživatel.

   .. py:method:: _db_copy_action()

      Provede akci stránky kopie DB.

      :param request: ``POST`` požadavek s polem ``action`` (``refresh``, ``snapshot``, ``delete``)
          a u snapshotu polem ``name``.
      :param db_copy_jobs: Modul ``core.db_copy.jobs``.
      :return: Dvojice ``(důvod {"id", "params"}, je_chyba)`` pro zprávu na stránce.

   .. py:method:: get_urls()

      Vrátí vlastní URL cesty admin site pro hromadné operace.

      :return: Seznam URL vzorů rozšířený o cesty pro aktualizaci metadat,
          aktualizaci DOI/IGSN, hromadný import dat a index jeho uložených reportů.

