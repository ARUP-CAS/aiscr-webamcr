DJ signály
==========

Definice signálů.

.. py:currentmodule:: dj.signals

Funkce
------

.. py:function:: save_dokumentacni_jednotka(sender, instance, created, **kwargs)

   Metoda pro vytvoření pianu z katastru arch záznamu.

   Metoda se volá po uložením DJ.

   :param sender: Třída modelu, která signál vyslala.
   :param instance: Ukládaná instance dokumentační jednotky.
   :param created: True pokud byl záznam právě vytvořen, False při aktualizaci.
   :param kwargs: Další parametry signálu.

.. py:function:: pre_delete_dokumentacni_jednotka(sender, instance, **kwargs)

   Zpracuje odpojení pianu a jeho případné smazání před smazáním dokumentační jednotky.

   Maže nepotvrzený PIAN (``N-``), který už nepoužívá žádná jiná dokumentační jednotka.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Třída modelu, která signál vyslala.
   :param instance: Mazaná instance dokumentační jednotky.
   :param kwargs: Další parametry signálu.

.. py:function:: delete_dokumentacni_jednotka(sender, instance, **kwargs)

   Odstraní dokumentacni jednotka.

   Maže komponenty dokumentační jednotky, jejich objekty, předměty a vazbu; ne při ``suppress_signal``.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Třída modelu, která signál vyslala.
   :param instance: Smazaná instance dokumentační jednotky.
   :param kwargs: Další parametry signálu.
