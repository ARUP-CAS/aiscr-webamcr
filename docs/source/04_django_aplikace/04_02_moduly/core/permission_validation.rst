CORE permission_validation
==========================

Modul permission_validation.

.. py:currentmodule:: core.permission_validation

Přehled modulu
--------------

Nedestruktivní kontrola zdrojové matice uživatelských oprávnění.

Třídy
------

.. py:class:: PolicyIssue

   Jedna chyba zdrojové matice nebo pokrytí routy.

   Texty chyb se záměrně nepřekládají: matici importují jen čeští správci.

   **Metody:**

   .. py:method:: __str__()

      Vrátí chybu s číslem řádku a názvem sloupce, pokud jsou známé.


.. py:class:: PermissionPolicyError

   Souhrn chyb zabraňujících importu matice oprávnění.

   **Metody:**

   .. py:method:: __init__()

      Uloží všechny chyby pro příkaz i administrační rozhraní.


.. py:class:: PermissionRecord

   Připravené oprávnění, které dosud nebylo zapsáno do databáze.


Funkce
------

.. py:function:: _text(value)

   Převede prázdnou buňku na prázdný řetězec a ostatní buňky ořízne.

.. py:function:: _check_row_count(count)

   Odmítne matici s více datovými řádky, než dovoluje ``PERMISSIONS_MAX_ROWS``.

   :param count: Počet dosud načtených datových řádků včetně prázdných.
   :raises PermissionPolicyError: Pokud počet řádků překračuje limit.

.. py:function:: load_permission_sheet(docfile)

   Načte a normalizuje hlavičky CSV nebo listu XLSX bez změny databáze.

   Soubor s příponou ``.csv`` se čte jako CSV, jiný soubor musí mít obsah XLSX. Starší formát XLS se odmítne,
   protože jeho chybové buňky nelze odhalit a načetly by se jako prázdné. XLSX, jehož obsah po rozbalení překračuje
   ``PERMISSIONS_XLSX_MAX_UNCOMPRESSED_SIZE``, se odmítne ještě před čtením listu.
   Čtení obou formátů skončí chybou, jakmile počet datových řádků včetně prázdných překročí ``PERMISSIONS_MAX_ROWS``.

   :param docfile: Otevřený soubor s atributem ``name``.
   :return: Dvojice normalizovaného DataFrame a čísla prvního datového řádku.
   :raises PermissionPolicyError: Pokud formát, soubor nebo jeho hlavička nejsou platné.

.. py:function:: _is_guarded_admin_view(view)

   Určí, zda pohled chrání hlavní admin site, nebo jde o jeho veřejné přihlášení.

   Django označuje své obálky atributem ``admin_site`` (``AdminSite.get_urls``) nebo ``model_admin``
   (``ModelAdmin.get_urls``). Pohledy obalené přes ``admin_view`` označuje ``AmcrCustomAdminSite.admin_view``.

   :param view: Pohled vzoru uvnitř administrační části URL.
   :return: ``True``, pokud pohled nevyžaduje řádek matice oprávnění.

.. py:function:: _route_details(resolver)

   Vrátí všechny vzory pod resolverem a informaci, zda vyžadují řádek matice.

   :param resolver: Kořenový resolver URL.
   :return: Dvojice ``(routa, nezávisle chráněná)``; routa má stejný tvar jako ``resolver_match.route``
       a nezávisle chráněné jsou pohledy skutečného adminu a debug toolbaru.

.. py:function:: _is_blank(row)

   Určí, zda jsou všechny buňky řádku matice prázdné.

   :param row: Řádek matice.
   :return: ``True`` pro řádek, který v souboru zůstal jen z oddělovačů.

.. py:function:: _address(row)

   Sestaví adresu stejně jako existující import, včetně kořenové cesty.

   :param row: Řádek matice obsahující sloupce aplikace a URL.
   :return: Adresa uložená v oprávnění.

.. py:function:: _parts(value)

   Rozdělí podmínku do alternativ při zachování prázdných položek.

   :param value: Hodnota buňky matice.
   :return: Seznam alternativ podmínky.

.. py:function:: _parse_role(row, row_number, role, address, action)

   Připraví všechny alternativy jedné role nebo vrátí jejich chyby.

   :param row: Řádek zdrojové matice.
   :param row_number: Číslo řádku ve zdrojovém souboru.
   :param role: Označení role B–E.
   :param address: Adresa uložená v oprávnění.
   :param action: Pojmenovaná akce nebo ``None``.
   :return: Připravené záznamy a chyby zpracování dané role.

.. py:function:: validate_permission_sheet(sheet, first_row, route_details, declared_actions)

   Zkontroluje zdrojovou matici a připraví záznamy bez zápisu do databáze.

   :param sheet: DataFrame s normalizovanými sloupci ``POLICY_COLUMNS``.
   :param first_row: Číslo prvního datového řádku ve zdrojovém souboru.
   :param route_details: Volitelné dvojice ve tvaru ``_route_details``; výchozí jsou skutečné routy.
   :param declared_actions: Volitelná množina deklarovaných akcí.
   :return: Dvojice připravených záznamů a všech nalezených chyb.

.. py:function:: validate_permission_file(docfile)

   Načte a zkontroluje soubor vůči skutečným routám a deklarovaným akcím.

   :param docfile: Otevřený CSV nebo XLSX soubor matice.
   :return: Normalizovaná tabulka bez prázdných řádků a připravené záznamy oprávnění.
   :raises PermissionPolicyError: Pokud soubor nebo jeho pravidla nejsou platné.
