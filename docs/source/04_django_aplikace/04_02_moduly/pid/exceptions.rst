PID exceptions
==============

Modul exceptions.

.. py:currentmodule:: pid.exceptions

Třídy
------

.. py:class:: DoiNoTransactionError

   Implementuje komponentu ``DoiNoTransactionError`` v rámci aplikace.


.. py:class:: DoiWriteError

   Implementuje komponentu ``DoiWriteError`` v rámci aplikace.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param status_code: HTTP stavový kód odpovědi z DataCite API.
      :param response_text: Textový obsah chybové odpovědi z DataCite API.
      :param request_url: URL adresa požadavku, který skončil chybou.


.. py:class:: DoiConnectionError

   Implementuje komponentu ``DoiConnectionError`` v rámci aplikace.

