PAS modely
==========

Definice modelů.

Třídy
------

.. py:class:: PresunNalezuNeniMozny

   Nález už není ve výchozím projektu (souběžný nebo opakovaný přesun), proto se nepřesouvá znovu.


.. py:class:: SamostatnyNalez

   Databázový model samostatného nálezu.

   **Metody:**

   .. py:method:: initial_pristupnost()

      Vrací výchozí hodnotu dostupnosti.

      :return: Vrací atribut objektu.

   .. py:method:: initial_pristupnost()

      Provádí operaci initial pristupnost.

      :param value: Parametr ``value`` slouží jako vstup pro logiku funkce ``initial_pristupnost``.

   .. py:method:: save()

      Uloží změny objektu.

      :param args: Parametr ``args`` se předává do volání ``save()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``save()``.

   .. py:method:: set_zapsany()

      Metoda pro nastavení stavu zapsaný a uložení změny do historie pro samostatný nález.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.

   .. py:method:: set_vracen()

      Metoda pro vrácení o jeden stav méně a uložení změny do historie pro samostatný nález.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param new_state: Stavová nebo časová hodnota `new_state` používaná při rozhodování logiky.
      :param poznamka: Parametr ``poznamka`` se předává do volání ``Historie()``.

   .. py:method:: set_odeslany()

      Metoda pro nastavení stavu odeslaný a uložení změny do historie pro samostatný nález.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.

   .. py:method:: set_potvrzeny()

      Metoda pro nastavení stavu potvrzený a uložení změny do historie pro samostatný nález.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.

   .. py:method:: set_archivovany()

      Metoda pro nastavení stavu archivovaný a uložení změny do historie pro samostatný nález.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.

   .. py:method:: get_absolute_url()

      Metoda pro získaní absolut url záznamu podle identu.

      :return: Vrací výsledek volání ``reverse()``.

   .. py:method:: check_pred_archivaci()

      Ověří pred archivaci.

      :return: Vrací proměnná ``resp``.

   .. py:method:: check_pred_potvrzenim()

      Ověří pred potvrzenim.

      :param skip_soubory_check: Pokud ``True``, kontrola přítomnosti souborů se přeskočí,
          což prakticky způsobí, že metoda neprovede žádnou kontrolu. Parametr je přidán
          pro zachování konzistence s :meth:`check_pred_odeslanim` a může být užitečný
          v budoucnu.
      :return: Vrací proměnná ``resp``.

   .. py:method:: check_pred_odeslanim()

      Metoda na kontrolu prerekvizit pred posunem do stavu odeslaný:

      polia: obdobi, datum_nalezu, lokalizace, okolnosti, specifikace, druh_nalezu, nalezce, geom, hloubka, katastr jsou vyplněna.

      Samostaný nález má připojený alespoň jeden soubor (pokud ``skip_soubory_check`` není ``True``).

      :param skip_soubory_check: Pokud ``True``, kontrola přítomnosti souborů se přeskočí.

      :return: Vrací proměnná ``resp``.

   .. py:method:: nahled_soubor()

      Vrací náhledový soubor (první podle názvu, shodně s výpisem souborů).

      :return: První soubor nebo None, pokud žádný neexistuje.

   .. py:method:: large_thumbnail()

      Vrací cestu k velké miniaturě obrázku.

      :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, None.

   .. py:method:: small_thumbnail()

      Vrací cestu k malé miniaturě obrázku.

      :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, None.

   .. py:method:: generate_coord_forms_initial()

      Vygeneruje coord forms initial.

      :return: Vrací slovník.

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací hodnotu podle větve zpracování, typicky: atribut objektu, str.

   .. py:method:: get_permission_object()

      Vrací permission object.

      :return: Vrací proměnná ``self``.

   .. py:method:: get_create_user()

      Vrací create user.

      :return: Vrací n-tici.

   .. py:method:: get_create_org()

      Vrací create org.

      Zahrnuje organizaci projektu i cílovou organizaci nálezu (``predano_organizace``), pokud je nastavena
      a nejde o kontrolu oprávnění k přesunu nálezu (viz ``check_presun_permission``).

      :return: Vrací n-tici.

   .. py:method:: navrh_predano_organizace()

      Vrátí organizaci projektu navrženou k předvyplnění pole „Předáno organizaci“.

      Návrh vznikne jen tehdy, když nález nemá uloženou organizaci uložení (``predano_organizace``),
      jeho projekt má organizaci a typ této organizace je muzeum (``TYP_ORGANIZACE_MUZEUM_ID``).
      Metoda nic neukládá; zda návrh použít jako počáteční hodnotu formuláře, rozhoduje volající.

      :return: Organizace projektu, nebo ``None``, pokud návrh nevznikne.

   .. py:method:: redis_snapshot_id()

      Vrací identifikátor snímku v Redisu.

   .. py:method:: generate_redis_snapshot()

      Vygeneruje Redis snapshot tohoto záznamu (deleguje na :meth:`generate_redis_snapshots`).

      :return: N-tice (klíč, data); data jsou ``None``, pokud záznam v databázi neexistuje.

   .. py:method:: generate_redis_snapshots()

      Vygeneruje Redis snapshoty více záznamů jednou tabulkou ``SamostatnyNalezTable``.

      Související záznamy zobrazované v tabulce se načítají hromadně (``select_related`` /
      ``prefetch_related``), takže počet dotazů nezávisí na počtu záznamů.

      :param records: Instance modelu, pro které se snapshoty generují.
      :return: Slovník ``{redis_snapshot_id: data}`` pro záznamy nalezené v databázi.

   .. py:method:: presun_do_projektu()

      Přesune nález do jiného projektu.

      Nález dostane nový ident podle cílového projektu, v databázi zůstává stejný záznam (tím se zachová historie
      nálezu i jeho souborů). Kontejner a soubory ve Fedoře se přesunou přes ``record_ident_change`` s
      ``delete_container=False`` (původní kontejner se označí jako smazaný a nový dostane ``dcterms:replaces``).
      Již přidělené IGSN se v nálezu vyprázdní a nové se přidělí při další archivaci. Skrytí původního záznamu
      v DataCite (nevratné) se po commitu DB a Fedory zařadí jako Celery úloha s opakováním, takže při selhání
      nezůstane nález s mrtvým IGSN. Před výpočtem identu se ve stálém pořadí zamknou oba projekty a přesouvaný
      nález se znovu načte z DB, aby se neuložila zastaralá data. Údaj ``původní ident -> nový ident`` se doplní
      do poznámky záznamu SN01 v historii. Fedora transakci uzavírá až poslední ``save()`` (callback po commitu DB).

      :param novy_projekt: Cílový projekt typu průzkum.
      :param user: Uživatel provádějící přesun (nepoužívá se; historie přesunu se doplňuje do existujícího záznamu SN01).
      :param fedora_transaction: Aktivní Fedora transakce nálezu.
      :raises MaximalIdentNumberError: Pokud cílový projekt již dosáhl maxima nálezů.
      :raises PresunNalezuNeniMozny: Pokud už nález není ve výchozím projektu.

   .. py:method:: set_igsn()

      Nastaví igsn. v aplikaci.

   .. py:method:: _get_igsn_client()

      Vrací igsn client.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: igsn_exists()

      Určuje, zda existuje IGSN identifikátor.

   .. py:method:: igsn_delete()

      Provádí operaci igsn delete.

      :param check_status: Parametr ``check_status`` předává se do volání ``delete_record()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``delete_record()``.

   .. py:method:: igsn_hide()

      Provádí operaci igsn hide.

      :param check_status: Parametr ``check_status`` předává se do volání ``hide_record()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``hide_record()``.

   .. py:method:: igsn_publish()

      Provádí operaci igsn publish.

      :param check_status: Parametr ``check_status`` předává se do volání ``publish_record()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``publish_record()``.

   .. py:method:: igsn_update()

      Provádí operaci igsn update.

      :param check_status: Parametr ``check_status`` předává se do volání ``update_record()``, vstupuje do návratové hodnoty.
      :param reload_record: Parametr ``reload_record`` předává se do volání ``update_record()``, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``update_record()``.

   .. py:method:: igsn_url()

      Vrací URL odkaz na nález v IGSN databázi.


.. py:class:: UzivatelSpoluprace

   Databázový model spolupráce.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.

   .. py:method:: aktivni()

      Vrací hodnotu určující, zda je spolupráce aktivní.

   .. py:method:: muze_potvrdit()

      Zjišťuje, zda smí uživatel potvrdit žádost o spolupráci.

      Potvrdit smí určený vedoucí, uživatel ze stejné organizace jako vedoucí a archivář či administrátor.

      Větev pro stejnou organizaci záměrně nekontroluje roli: omezení na archeologa zajišťuje matice práv
      (``uzivatelska_prava.csv``, trasy ``spoluprace/aktivace-email/<int:pk>`` a ``spoluprace/aktivovat/<int:pk>``), která
      badateli přístup zakazuje (``Základní_B = X``) a archeologovi povoluje jen vlastní organizaci (``US.ours``).
      Metodu proto nelze volat z tras mimo matici práv bez vlastní kontroly role; závislost hlídá test
      ``MaticePravSpolupraceTest``.

      :param user: Uživatel, který žádost potvrzuje.
      :return: ``True``, pokud je uživatel vedoucí, archivář, administrátor nebo patří do organizace vedoucího, jinak ``False``.

   .. py:method:: set_aktivni()

      Metoda pro nastavení stavu aktivní a uložení změny do historie pro spolupráci.

      :param user: Uživatel zapisovaný do historie jako aktér, musí splňovat ``muze_potvrdit()``.
      :raises PermissionDenied: Pokud uživatel nesmí žádost potvrdit.

   .. py:method:: set_neaktivni()

      Metoda pro nastavení stavu neaktivní a uložení změny do historie pro spolupráci.

      :param user: Parametr ``user`` se předává do volání ``Historie()``.
      :param duvod: Textový důvod prováděné operace.

   .. py:method:: check_pred_aktivaci()

      Metoda na kontrolu prerekvizit pred posunem do stavu aktivní.

      Kontrola že stav není aktivný.

      :return: Vrací proměnná ``result``.

   .. py:method:: check_pred_deaktivaci()

      Metoda na kontrolu prerekvizit pred posunem do stavu neaktivní.

      Kontrola že stav není neaktivný.

      :return: Vrací proměnná ``result``.

   .. py:method:: __str__()

             Vrací textovou reprezentaci objektu.

      Textová reprezentace objektu.

      :return: Vrací hodnotu podle větve zpracování.

   .. py:method:: get_create_user()

      Vrací create user.

      :return: Vrací n-tici.

   .. py:method:: get_create_org()

      Vrací create org.

      :return: Vrací n-tici.

   .. py:method:: redis_snapshot_id()

      Vrací identifikátor snímku v Redisu.

   .. py:method:: generate_redis_snapshot()

      Vygeneruje Redis snapshot tohoto záznamu (deleguje na :meth:`generate_redis_snapshots`).

      :return: N-tice (klíč, data); data jsou ``None``, pokud záznam v databázi neexistuje.

   .. py:method:: generate_redis_snapshots()

      Vygeneruje Redis snapshoty více záznamů jednou tabulkou ``UzivatelSpolupraceTable``.

      Související záznamy zobrazované v tabulce se načítají hromadně (``select_related`` /
      ``prefetch_related``), takže počet dotazů nezávisí na počtu záznamů.

      :param records: Instance modelu, pro které se snapshoty generují.
      :return: Slovník ``{redis_snapshot_id: data}`` pro záznamy nalezené v databázi.

   .. py:method:: get_by_ident_cely()

      Vrací by ident cely.

      :param pk: Primární klíč zpracovávaného záznamu.

      :return: Vrací hodnotu podle větve zpracování, typicky: výsledek volání ``get()``, None.


Funkce
------

.. py:function:: _zaradit_skryti_igsn(pk, puvodni_ident, puvodni_igsn)

   Zařadí po commitu přesunu úlohu, která skryje původní IGSN v DataCite (s opakováním při chybě).

   Selhání zařazení (např. nedostupný broker) se zaloguje jako chyba s původním identem a IGSN; přesun je už hotový.

   :param pk: Primární klíč přesunutého nálezu (stabilní i při dalším přesunu).
   :param puvodni_ident: Ident nálezu před přesunem.
   :param puvodni_igsn: IGSN nálezu před přesunem.

.. py:function:: check_presun_permission(user, sn)

   Ověří, zda může uživatel přesunout samostatný nález do jiného projektu.

   Platí samostatné oprávnění ``pas_presunout`` (pravidla v ``uzivatelska_prava.csv``, ve výchozím stavu shodná s
   ``pas_edit``), ale vlastnictví odvozené z pole ``predano_organizace`` se při kontrole ignoruje.

   :param user: Uživatel, jehož oprávnění se ověřuje.
   :param sn: Samostatný nález, který se má přesunout.
   :return: ``True``, pokud uživatel nález smí přesunout, jinak ``False``.
