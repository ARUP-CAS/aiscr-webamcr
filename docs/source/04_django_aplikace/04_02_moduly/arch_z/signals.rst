ARCH_Z signály
==============

Definice signálů.

.. py:currentmodule:: arch_z.signals

Funkce
------

.. py:function:: invalidate_arch_z_related_models()

   Zneplatní cache pro modely Akce a Projekt po změně archeologického záznamu.

.. py:function:: create_arch_z_vazby(sender, instance, **kwargs)

   Metoda pro vytvoření historických vazeb arch záznamu.

   Metoda se volá pred uložením arch záznamu.

   :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
   :param instance: Instance archeologického záznamu; pokud nemá primární klíč, vytváří se nová vazba na historii.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: create_arch_z_metadata(sender, instance, **kwargs)

   Funkce pro aktualizaci metadat archeologického záznamu.

   :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
   :param instance: Instance archeologického záznamu; při změně přístupnosti nebo stavu se aktualizují metadata navázaných PIAN a ADB záznamů.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: update_akce_snapshot(sender, instance, **kwargs)

   Aktualizuje akce snapshot.

   :param sender: Třída modelu, která vyslala signál (Akce).
   :param instance: Instance akce; spouští aktualizaci Redis snapshotu a při změně projektu aktualizuje metadata projektu.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: create_externi_odkaz_metadata(sender, instance, **kwargs)

   Funkce pro aktualizaci metadat externího odkazu.

   :param sender: Třída modelu, která vyslala signál (ExterniOdkaz).
   :param instance: Instance externího odkazu; aktualizuje metadata navázaného archeologického záznamu a externího zdroje.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: delete_arch_z_repository_container_and_connections(sender, instance, **kwargs)

   Funkce pro aktualizaci metadat archeologického záznamu.

   Maže komponenty dokumentačních jednotek záznamu a jejich vazby.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
   :param instance: Instance archeologického záznamu; před smazáním odstraňuje komponenty a jejich vazby dokumentačních jednotek.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: delete_arch_z_repository_update_connected_records(sender, instance, **kwargs)

   Po smazání archeologického záznamu aktualizuje metadata projektu a zaznamená smazání v repozitáři.

   Zápisy do Fedory probíhají uvnitř DB transakce, aby chyba Fedory (např. 409 při souběžné práci
   na témže projektu) vedla k rollbacku smazání v DB. Do ``transaction.on_commit`` se odkládá jen
   commit Fedora transakce (#4437).

   :param sender: Třída modelu, která vyslala signál (ArcheologickyZaznam).
   :param instance: Instance smazaného archeologického záznamu; aktualizuje metadata navázaného projektu a zaznamenává smazání v repozitáři.
   :param kwargs: Dodatečné argumenty předané signálem.

.. py:function:: delete_externi_odkaz_repository_container(sender, instance, **kwargs)

   Funkce pro aktualizaci metadat archeologického záznamu.

   :param sender: Třída modelu, která vyslala signál (ExterniOdkaz).
   :param instance: Instance smazaného externího odkazu; aktualizuje metadata navázaného archeologického záznamu a externího zdroje.
   :param kwargs: Dodatečné argumenty předané signálem.
