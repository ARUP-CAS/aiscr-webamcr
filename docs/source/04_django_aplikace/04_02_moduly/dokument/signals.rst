DOKUMENT signály
================

Definice signálů.

.. py:currentmodule:: dokument.signals

Funkce
------

.. py:function:: create_dokument_vazby(sender, instance, **kwargs)

   Před uložením dokumentu připraví vazby historie a souborů.

   :param sender: Model, který signal vyvolal.
   :param instance: Ukládaná instance dokumentu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: create_dokument_cast_vazby(sender, instance, **kwargs)

   Před uložením části dokumentu zajistí vytvoření komponentové vazby.

   :param sender: Model, který signal vyvolal.
   :param instance: Ukládaná instance části dokumentu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: dokument_save_metadata(sender, instance, **kwargs)

   Po uložení dokumentu synchronizuje metadata navázaných objektů.

   :param sender: Model, který signal vyvolal.
   :param instance: Uložená instance dokumentu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: let_save_metadata(sender, instance, **kwargs)

   Po uložení letu zapíše metadata do repozitáře.

   :param sender: Model, který signal vyvolal.
   :param instance: Uložená instance letu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: dokument_delete_repository_container(sender, instance, **kwargs)

   Po smazání dokumentu odstraní repozitářové vazby a přegeneruje metadata.

   Maže komponenty částí dokumentu a přes ``record_deletion`` i soubory dokumentu.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Model, který signal vyvolal.
   :param instance: Smazaná instance dokumentu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: let_delete_repository_container(sender, instance, **kwargs)

   Po smazání letu zapíše jeho odstranění do repozitáře.

   :param sender: Model, který signal vyvolal.
   :param instance: Smazaná instance letu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: dokument_cast_save_metadata_save(sender, instance, created, **kwargs)

   Po uložení části dokumentu synchronizuje metadata navázaných záznamů.

   :param sender: Model, který signal vyvolal.
   :param instance: Uložená instance části dokumentu.
   :param created: Parametr ``created`` ovlivňuje větvení podmínek.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: dokument_cast_save_metadata_delete(sender, instance, **kwargs)

   Po smazání části dokumentu přepočítá metadata navázaných objektů.

   :param sender: Model, který signal vyvolal.
   :param instance: Smazaná instance části dokumentu.
   :param kwargs: Dodatečné argumenty předané Django signalem.

.. py:function:: tvar_save(sender, instance, created, **kwargs)

   Uloží metadata dokumentu při uložení tvaru.

   :param sender: Model, který signal vyvolal (Tvar).
   :param instance: Uložená instance tvaru.
   :param created: Zda je nová instance nebo aktualizace.
   :param kwargs: Dodatečné argumenty Djangoho signálu.

.. py:function:: tvar_delete(sender, instance, **kwargs)

   Po smazání tvaru přepočítá metadata navázaného dokumentu.

   :param sender: Model, který signal vyvolal.
   :param instance: Smazaná instance tvaru.
   :param kwargs: Dodatečné argumenty předané Django signalem.
