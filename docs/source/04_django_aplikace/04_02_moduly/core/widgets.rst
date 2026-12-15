CORE widgety
============

Definice widgetů.

.. py:currentmodule:: core.widgets

Třídy
------

.. py:class:: ForeignKeyReadOnlyTextInput

   Widget pro textinput pro vazbu cizí klíč.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param value: Parametr ``value`` slouží jako vstup pro logiku funkce ``__init__``.
      :param attrs: Kolekce ``attrs`` zpracovávaná touto funkcí.

   .. py:method:: format_value()

      Formátuje hodnotu cizího klíče pro čtení jako textový popis.

      :param value: Primární klíč objektu k zobrazení.
      :return: Textový popis objektu.


.. py:class:: AutocompleteSelect2WidgetMixin

   Implementuje komponentu ``AutocompleteSelect2WidgetMixin`` v rámci aplikace.

   **Metody:**

   .. py:method:: build_attrs()

      Nastaveni placeholderu pro pole, pokud neni poskytnuto a zmena zakladni tridy.

      :param args: Parametr ``args`` se předává do volání ``build_attrs()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``build_attrs()``.

      :return: Vrací proměnná ``attrs``.


.. py:class:: AutocompleteListSelect2

   Implementuje komponentu ``AutocompleteListSelect2`` v rámci aplikace.


.. py:class:: AutocompleteSelect2Multiple

   Implementuje komponentu ``AutocompleteSelect2Multiple`` v rámci aplikace.


.. py:class:: AutocompleteModelSelect2

   Implementuje komponentu ``AutocompleteModelSelect2`` v rámci aplikace.


.. py:class:: AutocompleteModelSelect2Multiple

   Implementuje komponentu ``AutocompleteModelSelect2Multiple`` v rámci aplikace.

