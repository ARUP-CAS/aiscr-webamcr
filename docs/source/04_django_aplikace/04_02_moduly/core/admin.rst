CORE admin
==========

Konfigurace Django admin.

.. py:currentmodule:: core.admin

Třídy
------

.. py:class:: OdstavkaSystemuAdmin

   Třída admin panelu pro zobrazení odstávek systému.

   Pomocí ní se zobrazuje tabulka s odstávkami, detail a jednotlivé akce.

   **Metody:**

   .. py:method:: _maintenance_conflict_response()

      Zobrazí chybu konfliktu odstávky s importem a vrátí přesměrování.

      :param request: HTTP požadavek administrace.
      :param exc: Výjimka oznamující konflikt odstávky s importem.
      :return: Přesměrování zpět na aktuální stránku administrace.

   .. py:method:: changeform_view()

      Zobrazí odmítnutí ukončení odstávky jako zprávu administrátorovi.

      :param request: HTTP požadavek administrace.
      :param object_id: Identifikátor upravované odstávky.
      :param form_url: Cílová URL formuláře.
      :param extra_context: Dodatečný kontext šablony.
      :return: Formulář nebo přesměrování se zprávou po odmítnuté změně.

   .. py:method:: delete_view()

      Zobrazí důvod odmítnutého smazání odstávky.

      :param request: HTTP požadavek administrace.
      :param object_id: Identifikátor mazané odstávky.
      :param extra_context: Dodatečný kontext šablony.
      :return: Potvrzení smazání nebo přesměrování se zprávou.

   .. py:method:: response_action()

      Zobrazí důvod odmítnutého hromadného smazání odstávek.

      :param request: HTTP požadavek administrace.
      :param queryset: Řádky vybrané pro akci.
      :return: Odpověď akce nebo přesměrování se zprávou.

   .. py:method:: delete_model()

      Smaže odstávku pouze po ověření, že nechrání běžící import.

      :param request: HTTP požadavek administrace.
      :param obj: Odstávka určená ke smazání.
      :raises MaintenanceImportConflict: Odstávka chrání import.

   .. py:method:: delete_queryset()

      Ověří všechny odstávky před hromadným smazáním.

      :param request: HTTP požadavek administrace.
      :param queryset: Odstávky vybrané ke smazání.
      :raises MaintenanceImportConflict: Některá odstávka chrání import.

   .. py:method:: save_model()

      Metoda na uložení modelu odstávky.

      Texty odstávky se uloží do modelu a texty chybových stránek se zapíší
      do příslušných šablon proxy.

      :param request: Parametr ``request`` se předává do volání ``int()``, ``utime()``, pracuje se s atributy ``environ``.
      :param obj: Parametr ``obj`` předává se do volání ``save_model()``.
      :param form: Parametr ``form`` se předává do volání ``file_handler()``, ``save_model()``, pracuje se s atributy ``cleaned_data``.
      :param change: Parametr ``change`` se předává do volání ``save_model()``.

   .. py:method:: has_module_permission()

      Metoda pro určení práv na modul odstávky.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, vstupuje do návratové hodnoty.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: has_view_permission()

      Metoda pro určení práv na videní odstávky.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, vstupuje do návratové hodnoty.
      :param obj: Volitelný objekt modelu, na který se oprávnění vztahuje (není využit).
      :param args: Další poziční argumenty (nejsou využity).

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: has_add_permission()

      Metoda pro určení práv na přidání odstávky. Není možné přidat více než jednu odstávku.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, vstupuje do návratové hodnoty.
      :param args: Další poziční argumenty (nejsou využity).

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: has_change_permission()

      Metoda pro určení práv pro úpravu odstávky.

      :param request: Parametr ``request`` pracuje se s atributy ``user``, vstupuje do návratové hodnoty.
      :param obj: Volitelný objekt modelu, na který se oprávnění vztahuje (není využit).
      :param args: Další poziční argumenty (nejsou využity).

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.

   .. py:method:: file_handler()

      Pomocní metoda pro úpravu template zobrazených během odstávky.

      :param language: Textový název, klíč nebo zpráva ``language`` používaná v rámci operace.
      :param form: Parametr ``form`` se předává do volání ``replace_with()``, pracuje se s atributy ``cleaned_data``.


.. py:class:: CustomAdminSettingsAdmin

   Admin panel pro vlastních nastavení.


.. py:class:: PermissionAdmin

   Třída admin panelu pro zobrazení a správu oprávnení.

   **Metody:**

   .. py:method:: changelist_view()

      Zobrazí přehledovou stránku oprávnění s přidaným příznakem pro zobrazení tlačítka importu.

      :param request: HTTP požadavek od klienta.
      :param extra_context: Volitelný slovník s dalším kontextem předaným do šablony.

      :return: HTTP odpověď s vyrenderovanou šablonou přehledové stránky.

   .. py:method:: get_urls()

      Metoda pri definici dodatečných url.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: _reject_invalid_policy()

      Oznámí chyby neplatné matice oprávnění a vrátí přesměrování na seznam oprávnění.

      Úplný výčet chyb se vždy zapíše přímo do textu logové zprávy, aby byl vidět i v konzolovém logu.
      Administrátorovi se každá chyba zobrazí jako samostatná zpráva (texty chyb jsou jen české),
      protože HTML sloučí zalomení řádků do jednoho nečitelného odstavce. Při větším počtu chyb se zobrazí jen
      prvních ``PERMISSIONS_ADMIN_MAX_DISPLAYED_ISSUES`` a zbytek shrne zpráva s odkazem na kontrolní příkaz.

      :param request: Požadavek, jehož zprávy se doplní o chyby matice.
      :param err: Výjimka ``PermissionPolicyError`` se seznamem všech chyb v ``err.issues``.
      :return: Přesměrování na seznam oprávnění.

   .. py:method:: import_file()

      Zobrazí formulář pro nahrání matice oprávnění a nahraný soubor CSV nebo XLSX naimportuje.

      :param request: HTTP požadavek; požadavek ``POST`` obsahuje soubor matice v poli ``file``.
      :return: Formulář, po úspěšném importu přesměrování na přehled importu a po chybě matice
          přesměrování na seznam oprávnění.
      :raises PermissionDenied: Pokud uživatel nemá oprávnění měnit záznamy oprávnění.

   .. py:method:: import_success()

      Zobrazí výsledek posledního importu matice oprávnění uložený v cache.

      :param request: HTTP požadavek od klienta.
      :return: Tabulka naimportovaných řádků, nebo přesměrování na seznam oprávnění, pokud výsledek v cache není.
      :raises PermissionDenied: Pokud uživatel nemá oprávnění měnit záznamy oprávnění.

   .. py:method:: reload_permissions()

      Naimportuje verzovanou matici ``core/resources/uzivatelska_prava.csv`` a zobrazí výsledek.

      :param request: HTTP požadavek; import proběhne jen metodou ``POST``.
      :return: Tabulka naimportovaných řádků, po chybě matice přesměrování na seznam oprávnění
          a pro jinou metodu než ``POST`` odpověď se stavem 405.
      :raises PermissionDenied: Pokud uživatel nemá oprávnění měnit záznamy oprávnění.


.. py:class:: PermissionSkipAdmin

   Třída admin panelu pro zobrazení a správu proskakovani oprávnení.

   **Metody:**

   .. py:method:: changelist_view()

      Zobrazí přehledovou stránku výjimek oprávnění s přidaným příznakem pro zobrazení tlačítka importu.

      :param request: HTTP požadavek od klienta.
      :param extra_context: Volitelný slovník s dalším kontextem předaným do šablony.

      :return: HTTP odpověď s vyrenderovanou šablonou přehledové stránky.

   .. py:method:: get_urls()

      Metoda pri definici dodatečných url.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: validate_sheet()

      Metoda pro validaci importovaného excelu a jeho úpravu.

      :param sheet: Parametr ``sheet`` pracuje se s atributy ``columns``, ovlivňuje větvení podmínek.

      :return: Vrací ``True`` nebo ``False`` podle vyhodnocení podmínek.
      :raises WrongCSVError: Vyvolá se při splnění podmínky ``not sheet.columns[0] == 'IDENT_CELY' or not sheet.columns[1] == 'IDENT_LIST'``.

   .. py:method:: import_skip_file()

      Zobrazí formulář pro nahrání výjimek oprávnění a nahraným souborem CSV nahradí celý jejich seznam.

      :param request: HTTP požadavek; požadavek ``POST`` obsahuje soubor CSV v poli ``file``.
      :return: Formulář, po nahrání přesměrování na přehled výsledků a po chybě souboru
          přesměrování na seznam výjimek.
      :raises PermissionDenied: Pokud uživatel nemá oprávnění měnit výjimky oprávnění.

   .. py:method:: check_save_row()

      Ověří save row.

      :param row: Parametr ``row`` předává se do volání ``create()``, ``get()``, pracuje se s atributy ``iloc``.

      :return: Vrací str.

   .. py:method:: import_skip_success()

      Zobrazí výsledek posledního nahrání výjimek oprávnění uložený v cache.

      :param request: HTTP požadavek od klienta.
      :return: Tabulka nahraných řádků, nebo přesměrování, pokud výsledek v cache není.
      :raises PermissionDenied: Pokud uživatel nemá oprávnění měnit výjimky oprávnění.

   .. py:method:: export_as_csv()

      Exportuje vybrané záznamy PermissionsSkip do CSV souboru ke stažení.

      :param request: HTTP požadavek od klienta.
      :param queryset: Queryset vybraných záznamů PermissionsSkip určených k exportu.

      :return: HTTP odpověď s CSV souborem ke stažení.


.. py:class:: FedoraCustomAdminSite

   Implementuje komponentu ``FedoraCustomAdminSite`` v rámci aplikace.

   **Metody:**

   .. py:method:: _read_file()

      Načte file.

      :param uploaded_file: Parametr ``uploaded_file`` se předává do volání ``read_csv()``, ``read_excel()``, pracuje se s atributy ``content_type``, ovlivňuje větvení podmínek.
      :param context: Parametr ``context`` slouží jako vstup pro logiku funkce ``_read_file``.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: update_doi()

      Aktualizuje doi. v aplikaci.

      :param request: Parametr ``request`` předává se do volání ``get_app_list()``, ``each_context()``, pracuje se s atributy ``method``, ``user``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``TemplateResponse()``.

   .. py:method:: update_metadata_file_upload()

      Aktualizuje metadata file upload.

      :param request: Parametr ``request`` předává se do volání ``get_app_list()``, ``each_context()``, pracuje se s atributy ``method``, ``user``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``TemplateResponse()``.

   .. py:method:: get_urls()

      Vrací urls. v aplikaci.

      :return: Vrací hodnotu podle větve zpracování.

