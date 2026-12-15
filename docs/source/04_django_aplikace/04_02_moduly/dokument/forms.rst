DOKUMENT formuláře
==================

Definice formulářů.

.. py:currentmodule:: dokument.forms

Třídy
------

.. py:class:: AutoriField

   Třída pro správně zaobcházení s autormi, tak aby jejich uložení pořadí bylo stejné jako zadané uživatelem.

   **Metody:**

   .. py:method:: clean()

      Očistí a seřadí seznam autorů podle zadaného pořadí.

      :param value: Seznam ID autorů.
      :return: QuerySet autorů seřazený podle zadaného pořadí.


.. py:class:: CoordinatesDokumentForm

   Hlavní formulář pro editaci souřadnic v modelu 3D a PAS.


.. py:class:: EditDokumentExtraDataForm

   Hlavní formulář pro vytvoření, editaci a zobrazení Extra dat u dokumentu a modelu 3D.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje formulář pro editaci metadat dokumentu s kontrolou dostupnosti polí.

      :param args: Poziční argumenty pro ModelForm.
      :param readonly: Zda jsou pole jen pro čtení.
      :param required: Která pole jsou povinná.
      :param required_next: Která pole budou povinná v následující relaci.
      :param kwargs: Pojmenované argumenty včetně rada, let, dok_osoby a edit.


.. py:class:: RegionForm

   Samostatný formulář pro výběr regionu v modálním okně formuláře zapsání dokumentu.

   Používá se s prefixem, aby se id pole (``id_<prefix>-region``) nekřížilo se skrytým
   polem ``region`` hlavního :class:`EditDokumentForm` na téže stránce. Vybraná hodnota se
   z modalu kopíruje do skrytého pole pomocí JavaScriptu.


.. py:class:: EditDokumentForm

   Hlavní formulář pro vytvoření, editaci a zobrazení Dokumentu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje formulář s kontrolou práv a dostupnosti polí.

      :param args: Poziční argumenty pro ModelForm.
      :param readonly: Zda jsou pole jen pro čtení.
      :param required: Která pole jsou povinná.
      :param required_next: Která pole budou povinná v následující relaci.
      :param can_edit_datum_zverejneni: Zda lze editovat datum zveřejnění.
      :param kwargs: Klíčové argumenty včetně create, allow_vlastni_ident a region_zaznamu.

   .. py:method:: get_efektivni_region()

      Vrátí region, pod kterým se dokument zapisuje.

      Region nadřazeného záznamu má přednost před volbou uživatele v poli ``region``. Používá jej
      jak kontrola ručně zadaného identifikátoru, tak view při sestavení dočasného identifikátoru,
      aby se obě místa nemohla rozejít.

      :return: Prefix regionu ("C-" nebo "M-"), nebo ``None`` pokud region není znám.

   .. py:method:: clean()

      Ověří ručně zadaný identifikátor dokumentu a zjistí jeho řadu (#3421).

      Identifikátor se vyhodnocuje jen při zaškrtnuté volbě ``pouzit_vlastni_ident``; kontroluje se
      jeho vyplnění, tvar permanentního identu dokumentu, existence řady v hesláři, to, že jej dosud
      nemá jiný dokument, a shoda regionu se zvolenou regionální působností (u dokumentu zapisovaného
      do záznamu s regionem nadřazeného záznamu). Bez zaškrtnuté volby se případná zadaná hodnota
      zahodí, aby se dokument zapsal standardně s dočasným identifikátorem.

      :return: Očištěná data formuláře.


.. py:class:: CreateModelDokumentForm

   Hlavní formulář pro vytvoření, editaci a zobrazení modelu 3D.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje formulář pro vytvoření 3D modelu s nastavením dostupných typů.

      :param args: Poziční argumenty pro ModelForm.
      :param readonly: Zda jsou pole jen pro čtení.
      :param required: Která pole jsou povinná.
      :param required_next: Která pole budou povinná v následující relaci.
      :param kwargs: Pojmenované argumenty pro ModelForm.


.. py:class:: CreateModelExtraDataForm

   Hlavní formulář pro vytvoření, editaci a zobrazení extra dat modelu 3D.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje formulář pro zadání extra dat 3D modelu.

      :param args: Poziční argumenty pro ModelForm.
      :param readonly: Zda jsou pole jen pro čtení.
      :param required: Která pole jsou povinná.
      :param required_next: Která pole budou povinná v následující relaci.
      :param kwargs: Pojmenované argumenty pro ModelForm.


.. py:class:: PripojitDokumentForm

   Hlavní formulář připojení dokumentu do projektu nebo arch záznamu.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param ident_zaznam: Identifikátor ``ident_zaznam`` používaný pro dohledání cílového záznamu.
      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.


.. py:class:: DokumentCastForm

   Hlavní formulář pro zobrazení Dokument části.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje formulář pro editaci poznámky k součásti dokumentu.

      :param readonly: Zda jsou pole jen pro čtení.
      :param args: Poziční argumenty pro ModelForm.
      :param kwargs: Pojmenované argumenty pro ModelForm.


.. py:class:: DokumentCastCreateForm

   Hlavní formulář pro vytvoření, editaci Dokument části.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.


.. py:class:: TvarFormSetHelper

   Form helper pro správné vykreslení formuláře tvarů.

   **Metody:**

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param args: Parametr ``args`` se předává do volání ``__init__()``.
      :param kwargs: Parametr ``kwargs`` se předává do volání ``__init__()``.


.. py:class:: DokumentFilterForm

   Implementuje komponentu ``DokumentFilterForm`` v rámci aplikace.


Funkce
------

.. py:function:: make_region_field()

   Vytvoří pole pro výběr regionu (Čechy / Morava a Slezsko).

   Sdílené mezi :class:`EditDokumentForm` (skryté pole) a :class:`RegionForm` (pole
   v modálním okně), aby se nabídka i widget obou polí nelišily.

   :return: Instanci ``forms.ChoiceField`` pro výběr regionu.

.. py:function:: nastav_nabidku_osob(form, nazev_pole, vazba, poradi)

   Naplní nabídku widgetu pole s osobami popisky osob, které se mají vykreslit.

   Našeptávací widget vykresluje pouze vybrané hodnoty a popisek k nim hledá ve svých volbách;
   pro hodnotu bez odpovídající volby zobrazí místo jména holé ID. U odeslaného formuláře proto
   musí nabídka vycházet z odeslaných hodnot, jinak by se po neúspěšné validaci místo jmen osob
   zobrazila jejich čísla. U nového záznamu je nabídka prázdná, u existujícího vychází
   z navázaných osob v jejich pořadí.

   :param form: Formulář s polem ``nazev_pole`` a instancí záznamu, ke kterému jsou osoby navázány.
   :param nazev_pole: Název pole formuláře s výběrem osob (např. ``autori``).
   :param vazba: Lookup z ``Osoba`` na záznam formuláře (např. ``dokumentautor__dokument``).
   :param poradi: Lookup z ``Osoba`` na pořadí osoby u záznamu (např. ``dokumentautor__poradi``).

.. py:function:: nastav_nabidku_autoru(form)

   Naplní nabídku widgetu pole ``autori`` formuláře dokumentu popisky autorů (viz :func:`nastav_nabidku_osob`).

   :param form: Formulář dokumentu nebo 3D modelu s polem ``autori``.

.. py:function:: create_tvar_form(not_readonly)

   Funkce která vrací formulář Tvar pro formset.

   Pomocí ní je možné předat výběr formuláři.

   :param not_readonly: Číselná hodnota ``not_readonly`` použitá při výpočtu nebo transformaci.

   :return: Vrací proměnná ``TvarForm``.
