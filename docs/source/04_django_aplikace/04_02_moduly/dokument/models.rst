DOKUMENT modely
===============

Definice modelů.

.. py:currentmodule:: dokument.models

Třídy
------

.. py:class:: Dokument

   Databázový model dokumentu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.

   .. py:method:: initial_let()

      Vrátí let navázaný na dokument v okamžiku vytvoření instance (používá signál ukládající metadata letu).

      :return: Instance ``Let``, nebo ``None``, pokud dokument let neměl (nebo už neexistuje).

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací atribut objektu.

   .. py:method:: get_absolute_url()

      Metoda pro získaní absolut url záznamu podle typu dokumentu.

      :return: Vrací výsledek volání ``reverse()``.

   .. py:method:: set_doi()

      Nastaví doi. v aplikaci.

   .. py:method:: set_zapsany()

      Metoda pro nastavení stavu zapsaný a uložení změny do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.

   .. py:method:: set_permanent_identificator()

      Nahradí dočasný identifikátor dokumentu trvalým podle jeho řady.

      Dokumenty, které už trvalý identifikátor mají (zapsané pod konkrétním ID), zůstávají beze změny.
      Při vyčerpání pořadových čísel řady se transakci nastaví chybová hláška ``MAXIMUM_IDENT_DOSAZEN``,
      transakce se zruší (hlášku pak uživateli zobrazí middleware) a uživatel je přesměrován zpět na detail.

      :param dokument: Dokument, jehož identifikátor se má ztrvalit; řada se bere z ``dokument.rada``.
      :param request: Požadavek volajícího pohledu; metoda jej nevyužívá, zůstává kvůli stávajícím voláním.
      :param messages: Modul hlášení Djanga; metoda jej nevyužívá, zůstává kvůli stávajícím voláním.
      :param fedora_transaction: Aktivní Fedora transakce, která se při chybě zruší.

      :return: ``None`` při úspěchu, jinak ``JsonResponse`` s přesměrováním a stavem 403.

   .. py:method:: set_odeslany()

      Metoda pro nastavení stavu odeslaný a uložení změny do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param old_ident: Identifikátor ``old_ident`` používaný pro dohledání cílového záznamu.

   .. py:method:: set_archivovany()

      Metoda pro nastavení stavu archivovaný a uložení změny do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param old_ident: Identifikátor ``old_ident`` používaný pro dohledání cílového záznamu.

   .. py:method:: set_vraceny()

      Metoda pro vrácení o jeden stav méně a uložení změny do historie.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param new_state: Stavová nebo časová hodnota `new_state` používaná při rozhodování logiky.
      :param poznamka: Parametr ``poznamka`` se předává do volání ``Historie()``.

   .. py:method:: check_pred_odeslanim()

      Metoda na kontrolu prerekvizit pred posunem do stavu odeslaný:

      polia: format, popis, duveryhodnost, obdobi, areal jsou vyplněna pro model 3D.

      polia: pristupnost, popis, ulozeni_originalu jsou vyplněna pro model 3D.

      Dokument má aspoň jeden dokument.

      :return: Vrací proměnná ``result``.

   .. py:method:: check_pred_archivaci()

      Metoda na kontrolu prerekvizit pred archivací:

      kontrola jako před odesláním

      :return: Vrací proměnná ``result``.

   .. py:method:: has_extra_data()

      Metoda na zjištení že dokument má extra data.

      :return: Vrací proměnná ``has_extra_data``.

   .. py:method:: get_komponenta()

      Metoda na získaní všech komponent dokumentu.

      :return: Vrací hodnotu podle větve zpracování, typicky: vybranou hodnotu z kolekce, None.
      :raises UnexpectedDataRelations: Vyvolá se s textem "Neleze ziskat komponentu modelu 3D.".

   .. py:method:: set_permanent_ident_cely()

      Metoda pro nastavení permanentního ident celý pro dokument.

      Metoda bere pořadoví číslo z db dokument sekvence.
      Metoda zmení i ident připojených souborů.

      :param region: Parametr ``region`` se předává do volání ``get()``, ``create()``.
      :param rada: Parametr ``rada`` se předává do volání ``get()``, ``create()``, pracuje se s atributy ``zkratka``.

      :raises MaximalIdentNumberError: Vyvolá se při splnění podmínky ``sequence.sekvence >= MAXIMUM``; nebo při splnění podmínky ``missing[0] >= MAXIMUM``.

   .. py:method:: set_datum_zverejneni()

      metoda pro nastavení datumu zvěřejnení.

   .. py:method:: get_permission_object()

      Vrací permission object.

      :return: Vrací proměnná ``self``.

   .. py:method:: get_create_user()

      Vrací create user.

      :return: Vrací n-tici.

   .. py:method:: get_create_org()

      Vrací create org.

      :return: Vrací n-tici.

   .. py:method:: thumbnail_image()

      Vrací ID prvního souboru jako náhled.

      :return: ID prvního souboru nebo None.

   .. py:method:: thumbnail_image_file()

      Vrací první soubor jako náhled (seřazeno podle názvu shodně s výpisem souborů).

      :return: První seřazený soubor nebo None.

   .. py:method:: large_thumbnail()

      Vrací velký náhled prvního souboru.

      :return: URL velkého náhledu nebo None.

   .. py:method:: small_thumbnail()

      Vrací malý náhled prvního souboru.

      :return: URL malého náhledu nebo None.

   .. py:method:: set_snapshots()

      Nastaví snapshots. v aplikaci.

   .. py:method:: je_model_3d()

      Určí, zda je dokument 3D model; podle toho se volí prefix klíče i tabulka Redis snapshotu.

      Rozhoduje typ dokumentu stejně jako u seznamů ``Model3DListView`` a ``DokumentListView``
      (identifikátor 3D modelu má tvar ``C-3D-…`` nebo ``X-C-3D-…``).

      :return: ``True``, pokud typ dokumentu patří do ``MODEL_3D_DOKUMENT_TYPES``.

   .. py:method:: redis_snapshot_id()

      Generuje klíč pro uložení snapshotu seznamu dokumentů v Redisu.

      :return: Klíč Redis snapshot (3D nebo běžný dokument podle :attr:`je_model_3d`).

   .. py:method:: generate_redis_snapshot()

      Vygeneruje Redis snapshot tohoto záznamu (deleguje na :meth:`generate_redis_snapshots`).

      :return: N-tice (klíč, data); data jsou ``None``, pokud záznam v databázi neexistuje.

   .. py:method:: generate_redis_snapshots()

      Vygeneruje Redis snapshoty více záznamů; tabulku volí podle :attr:`je_model_3d`
      (``Model3DTable`` pro 3D modely, jinak ``DokumentTable``).

      Související záznamy zobrazované v tabulce se načítají hromadně (``select_related`` /
      ``prefetch_related``), takže počet dotazů nezávisí na počtu záznamů.

      :param records: Instance modelu, pro které se snapshoty generují.
      :return: Slovník ``{redis_snapshot_id: data}`` pro záznamy nalezené v databázi.

   .. py:method:: _get_doi_client()

      Vrací doi client.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: doi_exists()

      Zjistí, zda existuje DOI záznam.

      :return: Vrací výsledek volání ``check_record_exists()``.

   .. py:method:: doi_delete()

      Odstraní DOI záznam z registru.

      :param check_status: Zda ověřit status odpovědi serveru.
      :return: Vrací výsledek volání ``delete_record()``.

   .. py:method:: doi_hide()

      Skryje DOI záznam v registru bez odstranění.

      :param check_status: Zda ověřit status odpovědi serveru.
      :return: Vrací výsledek volání ``hide_record()``.

   .. py:method:: doi_publish()

      Publikuje DOI záznam v registru.

      :param check_status: Zda ověřit status odpovědi serveru.
      :return: Vrací výsledek volání ``publish_record()``.

   .. py:method:: doi_update()

      Aktualizuje DOI metadata v registru.

      :param check_status: Zda ověřit status odpovědi serveru.
      :param reload_record: Zda znovu načíst data záznamu po aktualizaci.

      :return: Vrací výsledek volání ``update_record()``.

   .. py:method:: doi_url()

      Vrací URL adresu DOI záznamu.

      :return: Vrací výsledek volání ``get_record_url()``.


.. py:class:: DokumentCast

   Databázový model části dokumentu.

   **Metody:**

   .. py:method:: get_absolute_url()

      Metoda pro získaní absolut url.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``get_absolute_url()``, výsledek volání ``reverse()``.

   .. py:method:: get_permission_object()

      Vrací permission object.

      :return: Vrací výsledek volání ``get_permission_object()``.

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.

   .. py:method:: initial_archeologicky_zaznam()

      Vrátí objekt dokument na základě initial_archeologicky_zaznam_id (líné načtení).

      :return: Vrací výsledek operace.

   .. py:method:: initial_projekt()

      Vrací projekt předaný při vytvoření součásti, pokud je dostupný.

      :return: Projekt instance nebo None.

   .. py:method:: create_transaction()

      Vytvoří transaction. v aplikaci.

      :param transaction_user: Uživatel nebo osoba ``transaction_user``, v jejímž kontextu se operace provádí.
      :param success_message: Parametr ``success_message`` předává se do volání ``FedoraTransaction()``.
      :param error_message: Parametr ``error_message`` předává se do volání ``FedoraTransaction()``.

      :return: Vrací atribut objektu.

   .. py:method:: dokument_doi()

      Vrací DOI identifikátor nadřazeného dokumentu.

      :return: DOI řetězec nebo None.


.. py:class:: DokumentExtraData

   Databázový model doplňkových dat dokumentu.


.. py:class:: DokumentAutor

   Databázový model autorů dokumentu (včetně pořadí).


.. py:class:: DokumentJazyk

   Databázový model jazyků dokumentu.

   **Metody:**

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací hodnotu podle větve zpracování.


.. py:class:: DokumentOsoba

   Databázový model osob dokumentu.


.. py:class:: DokumentPosudek

   Databázový model posudků dokumentu.

   **Metody:**

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací hodnotu podle větve zpracování.


.. py:class:: Tvar

   Databázový model tvarů.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.

   .. py:method:: create_transaction()

      Vytvoří transaction. v aplikaci.

      :param transaction_user: Uživatel nebo osoba ``transaction_user``, v jejímž kontextu se operace provádí.
      :param success_message: Parametr ``success_message`` předává se do volání ``FedoraTransaction()``.
      :param error_message: Parametr ``error_message`` předává se do volání ``FedoraTransaction()``.

      :return: Vrací atribut objektu.


.. py:class:: DokumentSekvence

   Databázový model sekvence dokumentu podle roku a řady.


.. py:class:: Let

   Databázový model letu.

   **Metody:**

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací atribut objektu.

   .. py:method:: save()

      Uloží změny objektu.

      :param args: Parametr ``args`` se předává do volání ``save()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``save()``.

      :raises ValidationError: Vyvolá se při splnění podmínky ``not self._state.adding or FedoraRepositoryConnector.check_container_deleted_or_not_exists(self.ident_cely, 'let')``.

   .. py:method:: get_absolute_url()

      Vrací absolute url.

      :return: Vrací výsledek volání ``reverse()``.

