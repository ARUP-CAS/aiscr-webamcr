UZIVATEL signály
================

Definice signálů.

.. py:currentmodule:: uzivatel.signals

Funkce
------

.. py:function:: orgnaizace_save_metadata(sender, instance, **kwargs)

   Provádí operaci orgnaizace save metadata.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``orgnaizace_save_metadata``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``get_or_create_transaction()``, pracuje se s atributy ``ident_cely``, ``suppress_signal``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``orgnaizace_save_metadata``.

.. py:function:: osoba_save_metadata(sender, instance, **kwargs)

   Provádí operaci osoba save metadata.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``osoba_save_metadata``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``get_or_create_transaction()``, pracuje se s atributy ``ident_cely``, ``suppress_signal``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``osoba_save_metadata``.

.. py:function:: create_ident_cely(sender, instance, **kwargs)

   Přidelení identu celý pro usera.

   Zároveň potlačí navazující signál u uložení, které není změnou dat uživatele -- zápis
   ``last_login`` při přihlášení a přehashování hesla starým hasherem.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``create_ident_cely``.
   :param instance: Parametr ``instance`` předává se do volání ``filter()``, ``check_container_deleted_or_not_exists()``, pracuje se s atributy ``id``, ``old``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` se předává do volání ``len()``, ovlivňuje větvení podmínek.

   :raises ValidationError: Vyvolá se při splnění podmínky ``not FedoraRepositoryConnector.check_container_deleted_or_not_exists(instance.ident_cely, 'uzivatel')``.

.. py:function:: user_post_save_method(sender, instance, created, **kwargs)

   Provádí operaci user post save method.

   :param sender: Parametr ``sender`` se předává do volání ``send_deactivation_email()``, ``send_account_confirmed_email()``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``send_deactivation_email()``, pracuje se s atributy ``active_transaction``, ``ident_cely``, ovlivňuje větvení podmínek.
   :param created: Parametr ``created`` předává se do volání ``send_account_confirmed_email()``.
   :param kwargs: Parametr ``kwargs`` se předává do volání ``send_deactivation_email()``.

.. py:function:: send_deactivation_email(sender, instance, **kwargs)

   Signál pro poslání deaktivačního emailu uživately.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``send_deactivation_email``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``hasattr()``, pracuje se s atributy ``ident_cely``, ``old``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` pracuje se s atributy ``get``, ovlivňuje větvení podmínek.

.. py:function:: send_account_confirmed_email(sender, instance, created)

   signál pro zaslání emailu uživately o jeho konfirmaci.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``send_account_confirmed_email``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``send_eu02()``, pracuje se s atributy ``ident_cely``, ``created_from_admin_panel``, ovlivňuje větvení podmínek.
   :param created: Parametr ``created`` předává se do volání ``debug()``, ovlivňuje větvení podmínek.

.. py:function:: delete_user_connections(sender, instance, *args, **kwargs)

   Odstraní user connections.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``delete_user_connections``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``save_record_deletion_record()``, pracuje se s atributy ``ident_cely``, ``deleted_by_user``, ovlivňuje větvení podmínek.
   :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``delete_user_connections``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``delete_user_connections``.

.. py:function:: delete_profile(sender, instance, *args, **kwargs)

   Signál pro zaslání emailu uživately o jeho smazání.

   Maže vazbu historie uživatele.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``delete_profile``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``send_eu03()``, pracuje se s atributy ``ident_cely``, ``active_transaction``, ovlivňuje větvení podmínek.
   :param args: Parametr ``args`` slouží jako vstup pro logiku funkce ``delete_profile``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``delete_profile``.

.. py:function:: osoba_delete_repository_container(sender, instance, **kwargs)

   Zaznamená smazání osoby v repozitáři před odstraněním záznamu z databáze.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``osoba_delete_repository_container``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, pracuje se s atributy ``ident_cely``, ``active_transaction``, ``close_active_transaction_when_finished``, ``record_deletion``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``osoba_delete_repository_container``.

.. py:function:: osoba_close_repository_transaction(sender, instance, **kwargs)

   Uzavře Fedora transakci po potvrzení smazání osoby v databázi.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``osoba_close_repository_transaction``.
   :param instance: Parametr ``instance`` pracuje se s atributy ``ident_cely``, ``close_active_transaction_when_finished``, ``active_transaction``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``osoba_close_repository_transaction``.

.. py:function:: organizace_delete_repository_container(sender, instance, **kwargs)

   Zaznamená smazání organizace v repozitáři před odstraněním záznamu z databáze.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``organizace_delete_repository_container``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, pracuje se s atributy ``ident_cely``, ``active_transaction``, ``close_active_transaction_when_finished``, ``record_deletion``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``organizace_delete_repository_container``.

.. py:function:: organizace_close_repository_transaction(sender, instance, **kwargs)

   Uzavře Fedora transakci po potvrzení smazání organizace v databázi.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``organizace_close_repository_transaction``.
   :param instance: Parametr ``instance`` pracuje se s atributy ``ident_cely``, ``close_active_transaction_when_finished``, ``active_transaction``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``organizace_close_repository_transaction``.

.. py:function:: log_user_signin(sender, user, request, **kwargs)

   Provádí operaci log user signin.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``log_user_signin``.
   :param user: Parametr ``user`` se předává do volání ``create()``.
   :param request: Parametr ``request`` pracuje se s atributy ``META``.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``log_user_signin``.
