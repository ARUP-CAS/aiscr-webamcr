NOTIFIKACE_PROJEKTY tests
=========================

Modul tests.

.. py:currentmodule:: notifikace_projekty.tests

Přehled modulu
--------------

Testy aplikace notifikací projektů.

Třídy
------

.. py:class:: PesOkresVolbyTest

   Volby okresů ve formuláři hlídacího psa, který používá admin uživatele i stránka hlídacích psů.

   **Metody:**

   .. py:method:: setUpTestData()

      Založí dva kraje a tři okresy s hranicemi; ``bulk_create`` obchází signály ukládání metadat.

   .. py:method:: _formular()

      Vytvoří nový formulář hlídacího psa pro okres a zachytí jeho SQL dotazy.

      :return: Dvojice (formulář, seznam zachycených dotazů).

   .. py:method:: test_volby_seskupene_podle_kraje()

      Okresy jsou ve skupinách podle kraje, kraje i okresy podle názvu, nový formulář začíná prázdnou volbou.

   .. py:method:: test_volby_nenacitaji_geometrie()

      Volby vzniknou jedním dotazem na okresy bez hranic a definičních bodů okresů a krajů.


Funkce
------

.. py:function:: _hranice(x, y)

   Vrátí čtvercovou hranici v S-JTSK se středem v zadaném bodě.

   :param x: Souřadnice X středu (EPSG:5514).
   :param y: Souřadnice Y středu (EPSG:5514).
   :return: ``MultiPolygon`` čtverce o straně 1 km.
