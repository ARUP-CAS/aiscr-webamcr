HISTORIE signály
================

Definice signálů.

.. py:currentmodule:: historie.signals

Funkce
------

.. py:function:: soubor_update_metadata(sender, instance, **kwargs)

   Před uložením záznamu Historie nastaví snímek organizace podle přiřazeného uživatele.

   :param sender: Třída modelu, která signál vyslala.
   :param instance: Ukládaná instance záznamu Historie.
   :param kwargs: Další parametry signálu.
