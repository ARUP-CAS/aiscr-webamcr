CORE signály
============

Definice signálů.

.. py:currentmodule:: core.signals

Funkce
------

.. py:function:: news_feed_settings_capture_previous_identity(sender, instance, raw, **kwargs)

   Zachová původní identitu nastavení před jeho uložením.

   :param sender: Model, který vyslal signál.
   :param instance: Ukládaná instance nastavení.
   :param raw: Příznak načítání surových dat, při kterém se změna ignoruje.
   :param kwargs: Další argumenty signálu.

.. py:function:: _apply_news_feed_setting_change(previous, current)

   Zneplatní cache a naplánuje obnovu novinek po potvrzení změny nastavení.

   :param previous: Původní skupina, identifikátor a hodnota nastavení; při vytvoření chybí.
   :param current: Uložená skupina, identifikátor a hodnota nastavení; při smazání chybí.

.. py:function:: news_feed_settings_saved(sender, instance, raw, **kwargs)

   Naplánuje reakci na uložené nastavení zpráv po potvrzení transakce.

   :param sender: Model, který vyslal signál.
   :param instance: Uložená instance nastavení.
   :param raw: Příznak načítání surových dat, při kterém se změna ignoruje.
   :param kwargs: Další argumenty signálu.

.. py:function:: news_feed_settings_deleted(sender, instance, **kwargs)

   Naplánuje reakci na smazání nastavení zpráv po potvrzení transakce.

   :param sender: Model, který vyslal signál.
   :param instance: Smazaná instance nastavení.
   :param kwargs: Další argumenty signálu.

.. py:function:: soubor_get_rozsah(sender, instance, **kwargs)

   Určí počet stran/snímků souboru (PDF, TIF) a uloží jej do ``rozsah``.

   :param sender: Model ``Soubor``, který signál vyslal.
   :param instance: Instancia ``Soubor`` předaná k uložení.
   :param kwargs: Dodatečné argumenty signálu.

.. py:function:: soubor_save_update_record_metadata(sender, instance, **kwargs)

   Aktualizuje metadata nadřazeného archeologického záznamu po uložení souboru.

   :param sender: Model ``Soubor``, který signál vyslal.
   :param instance: Instancia ``Soubor`` která byla uložena.
   :param kwargs: Dodatečné argumenty signálu.

.. py:function:: soubor_delete_connections(sender, instance, **kwargs)

   Odstraní historii záznamu spojené se souborem před jeho fyzickým smazáním.

   Maže vazbu historie souboru, a to i při nastaveném ``suppress_signal``.
   Při změně mazání v tomto signálu je nutné upravit i ``ImportModelMapper._get_records_deleted_by_signals``
   (``core.import_data_mappers``), podle které validace hromadného importu pozná záznamy smazané spolu s jiným.

   :param sender: Model ``Soubor``, který signál vyslal.
   :param instance: Instancia ``Soubor`` určená ke smazání.
   :param kwargs: Dodatečné argumenty signálu.

.. py:function:: soubor_delete_update_metadata(sender, instance, **kwargs)

   Aktualizuje metadata nadřazeného archeologického záznamu po smazání souboru.

   :param sender: Model ``Soubor``, který signál vyslal.
   :param instance: Instancia ``Soubor`` která byla smazána.
   :param kwargs: Dodatečné argumenty signálu.
