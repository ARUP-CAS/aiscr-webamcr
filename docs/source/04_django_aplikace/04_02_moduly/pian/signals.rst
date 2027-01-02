PIAN signály
============

Definice signálů.

.. py:currentmodule:: pian.signals

Funkce
------

.. py:function:: create_pian_vazby(sender, instance, **kwargs)

   Metoda pro vytvoření historických vazeb pianu.

   Metoda se volá pred uložením záznamu.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``create_pian_vazby``.
   :param instance: Parametr ``instance`` pracuje se s atributy ``pk``, ``historie``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``create_pian_vazby``.

.. py:function:: pian_save_metadata(sender, instance, **kwargs)

   Metoda pro vytvoření historických vazeb pianu.

   Metoda se volá pred uložením záznamu.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``pian_save_metadata``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, ``save_metadata()``, pracuje se s atributy ``ident_cely``, ``suppress_signal``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``pian_save_metadata``.

.. py:function:: samostatny_nalez_okres_delete_repository_container(sender, instance, **kwargs)

   Provádí operaci samostatny nalez okres delete repository container.

   Maže vazbu historie PIANu, a to i při nastaveném ``suppress_signal``.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Parametr ``sender`` slouží jako vstup pro logiku funkce ``samostatny_nalez_okres_delete_repository_container``.
   :param instance: Parametr ``instance`` předává se do volání ``debug()``, pracuje se s atributy ``ident_cely``, ``suppress_signal``, ovlivňuje větvení podmínek.
   :param kwargs: Parametr ``kwargs`` slouží jako vstup pro logiku funkce ``samostatny_nalez_okres_delete_repository_container``.
