XML_GENERATOR generator
=======================

Modul generator.

.. py:currentmodule:: xml_generator.generator

Třídy
------

.. py:class:: AsText

   Implementuje komponentu ``AsText`` v rámci aplikace.


.. py:class:: ParsedComment

   Implementuje komponentu ``ParsedComment`` v rámci aplikace.


.. py:class:: DocumentGenerator

   Implementuje komponentu ``DocumentGenerator`` v rámci aplikace.

   **Metody:**

   .. py:method:: _get_schema_dict()

      Vrací schema dict.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_schema_name()

      Vrací schema name.

      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _create_xpath_query()

      Vytvoří xpath query.

      :param model_name: Název modelu používaný pro cílení operace.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: get_path_to_schema()

      Vrací path to schema.

      :return: Vrací výsledek volání ``join()``.

   .. py:method:: _get_schema_tree()

      Načte a naparsuje XSD schema; výsledek je cachovaný po dobu běhu vlákna.

      XSD soubor se během běhu nemění, opakované ``etree.parse()`` při každém
      volání :func:`_parse_schema`/:func:`get_ref_type_attribute_name` bylo
      zbytečné čtení a parsování ze disku (desítky ms na volání). Cache je
      per-vlákno (viz ``_schema_tree_local``), ne sdílená přes všechna vlákna -
      a klíčovaná podle ``schema_path``, ne jen jedna hodnota na vlákno, aby
      metoda respektovala svůj vlastní argument (kdyby o stejného vlákna žádal
      strom pro jinou cestu, dostal by mylně strom z první cesty).

      :param schema_path: Cesta k XSD schema souboru.
      :return: Naparsovaný ``lxml.etree._ElementTree``.

   .. py:method:: _parse_schema()

      Vrátí prvky XSD schématu pro daný model; výsledek je cachovaný po vlákno.

      XPath nad schématem je měřitelně drahý: volá se šestkrát na jeden dokument a
      zabere 3-4 ms (issue #3967), což při stovkách tisíc záznamů dělá desítky minut
      čistého CPU. Výsledek přitom závisí jen na ``model_name`` a na souboru se
      schématem, který se za běhu nemění.

      Cache leží ve stejném per-vláknovém úložišti jako samotný strom (viz
      ``_get_schema_tree``) - vrácené prvky totiž do toho stromu patří a `lxml` není
      bezpečné sdílet mezi vlákny. Prvky se používají jen pro čtení; výstupní dokument
      se skládá do zvláštního stromu.

      :param model_name: Název modelu používaný pro cílení operace.
      :return: Seznam prvků schématu.

   .. py:method:: _get_prefix()

      Vrací prefix.

      :param comment_text: Číselná hodnota ``comment_text`` použitá při výpočtu nebo transformaci.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _parse_comment()

             Zpracuje comment.

      :param comment_text: Číselná hodnota ``comment_text`` použitá při výpočtu nebo transformaci.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _get_cached_related()

      Ekvivalent ``getattr(record, attr_name[, default])``, ale ForeignKey se čte přes
      cache platnou po dobu života tohoto ``DocumentGenerator``.

      Jeden dokument odkazuje na tytéž řádky opakovaně (různé prvky schématu ukazují na
      stejnou klasifikaci, osobu, uživatele nebo katastr), takže se bez cache tentýž
      ``SELECT`` posílá znovu a znovu. Měřeno (issue #3967): duplicitní dotazy tvořily
      11-24 % všech dotazů na jeden dokument, nejčastěji ``auth_user``, ``osoba``,
      ``heslar`` a ``ruian_katastr``. Cache nepřežije jeden dokument, takže nehrozí
      zastaralá data napříč záznamy; generování dokumentu je navíc jen čtení.

      Klíč zahrnuje i cílový model - samotné ``pk`` nestačí, protože stejné číslo běžně
      existuje ve víc tabulkách (``Osoba`` 5 vs ``User`` 5).

      :param record: Instance modelu (nebo ``None``), ze které se atribut čte.
      :param attr_name: Název atributu/pole.
      :param default: Výchozí hodnota při chybějícím atributu; není-li zadána,
          chová se jako ``getattr`` bez výchozí hodnoty (vyhodí ``AttributeError``).
      :return: Hodnota atributu.

   .. py:method:: _get_attribute_of_record()

      Vrací attribute of record.

      :param attribute_name: Textový název nebo klíč ``attribute_name`` používaný v rámci operace.
      :param record: Parametr ``record`` předává se do volání ``getattr()``, ``isinstance()``, pracuje se s atributy ``__class__``, ``pk``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _get_attribute_of_record_unbounded()

      Vrací attribute of record unbounded.

      :param record: Parametr ``record`` předává se do volání ``get_attribute()``.
      :param parsed_comment: Parametr ``parsed_comment`` se předává do volání ``get_attribute()``, pracuje se s atributy ``value_field_name``, ``attribute_field_names``, ovlivňuje větvení podmínek.
      :param schema_element: Parametr ``schema_element`` slouží jako vstup pro logiku funkce ``_get_attribute_of_record_unbounded``.
      :return: Načtená data odpovídající zadaným vstupům.

   .. py:method:: _create_element()

      Vytvoří element.

      :param schema_element: Parametr ``schema_element`` se předává do volání ``SubElement()``, pracuje se s atributy ``attrib``.
      :param parent_element: Parametr ``parent_element`` předává se do volání ``SubElement()``.
      :param parsed_comment: Parametr ``parsed_comment`` se předává do volání ``_get_attribute_of_record()``, pracuje se s atributy ``value_field_name``, ``attribute_field_names``, ovlivňuje větvení podmínek.
      :param document_object: Parametr ``document_object`` předává se do volání ``_get_attribute_of_record()``, ovlivňuje větvení podmínek.
      :param id_field_prefix: Parametr ``id_field_prefix`` ovlivňuje větvení podmínek.
      :param ref_type: Parametr ``ref_type`` předává se do volání ``get_ref_type_attribute_name()``, ovlivňuje větvení podmínek.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: _create_many_to_many_ref_elements()

      Vytvoří many to many ref elements.

      :param schema_element: Parametr ``schema_element`` se předává do volání ``SubElement()``, pracuje se s atributy ``attrib``.
      :param parent_element: Parametr ``parent_element`` předává se do volání ``SubElement()``.
      :param related_records: Parametr ``related_records`` předává se do volání ``enumerate()``.
      :param parsed_comment: Parametr ``parsed_comment`` se předává do volání ``len()``, pracuje se s atributy ``attribute_field_names``, ovlivňuje větvení podmínek.
      :param prefix: Číselná hodnota ``prefix`` použitá při výpočtu nebo transformaci.
      :param ref_type: Parametr ``ref_type`` předává se do volání ``get_ref_type_attribute_name()``, ovlivňuje větvení podmínek.
      :return: Nově vytvořená hodnota připravená touto funkcí.

   .. py:method:: _parse_scheme_create_element()

             Zpracuje scheme create element.

      :param schema_element: Parametr ``schema_element`` se předává do volání ``_create_element()``, ``_parse_schema()``, pracuje se s atributy ``__class__``, ``getnext``, ovlivňuje větvení podmínek.
      :param parent_element: Parametr ``parent_element`` předává se do volání ``_create_element()``, ``_parse_scheme_create_nested_element()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _iterate_unbound_records()

             Provádí operaci iterate unbound records.

      :param related_records: Parametr ``related_records`` slouží jako vstup pro logiku funkce ``_iterate_unbound_records``.
      :param schema_element: Parametr ``schema_element`` se předává do volání ``_parse_schema()``, ``_parse_scheme_create_nested_element()``, pracuje se s atributy ``attrib``.
      :param parent_element: Parametr ``parent_element`` předává se do volání ``_parse_scheme_create_nested_element()``.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: _parse_scheme_create_nested_element()

             Zpracuje scheme create nested element.

      :param schema_element: Parametr ``schema_element`` slouží jako vstup pro logiku funkce ``_parse_scheme_create_nested_element``.
      :param parent_element: Parametr ``parent_element`` předává se do volání ``SubElement()``.
      :param document_object: Parametr ``document_object`` předává se do volání ``_create_element()``, ``_get_attribute_of_record()``.
      :param child_parent_element_name: Textový název nebo klíč ``child_parent_element_name`` používaný v rámci operace.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: get_ref_type_attribute_name()

      Vrací ref type attribute name.

      :param type_name: Parametr ``type_name`` předává se do volání ``get()``, pracuje se s atributy ``replace``, ovlivňuje větvení podmínek, vstupuje do návratové hodnoty.

      :return: Vrací výsledek volání ``get()``.

   .. py:method:: _replace_redundant_namespaces()

             Provádí operaci replace redundant namespaces.

      :param xml_string: Parametr ``xml_string`` se předává do volání ``sub()``, ``fromstring()``, pracuje se s atributy ``decode``, vstupuje do návratové hodnoty.
      :return: Výstup funkce odpovídající implementované logice.

   .. py:method:: generate_document()

      Vygeneruje document. v aplikaci.

      :return: Vrací proměnná ``xml_string``.

   .. py:method:: __init__()

      Inicializuje instanci třídy.

      :param document_object: Parametr ``document_object`` slouží jako vstup pro logiku funkce ``__init__``.


Funkce
------

.. py:function:: sdilena_fk_cache(modely)

   Context manager, který na dobu bloku zapne sdílenou cache číselníkových FK.

   Mimo blok se nic nemění, takže běžný provoz aplikace není dotčený. Uvnitř bloku
   se řádky vyjmenovaných modelů načtou z DB nejvýš jednou za celý běh místo jednou
   za dokument.

   Cache je sdílená přes všechna vlákna (ne thread-local), aby se nedržela N× v paměti.
   Zápis do dictu je pod GIL atomický, takže nejhorší možný důsledek souběhu je, že si
   dvě vlákna tentýž řádek načtou dvakrát - ne poškozená data.

   Instance v cache se **nesmí měnit**; generování dokumentu je jen čtení.

   :param modely: Iterovatelný seznam ``"app_label.Model"``, které se smí sdílet.
   :return: Context manager.

.. py:function:: stable_related_records(related_manager)

   Vrátí záznamy relace v deterministickém pořadí doplněním primárního klíče jako posledního kritéria.

   Výchozí řazení modelů není jednoznačné (např. ``Soubor.nazev`` nebo ``NalezObjekt.druh__razeni``
   se mohou opakovat) a PostgreSQL pořadí řádků se shodným klíčem negarantuje. Bez tiebreakeru
   pak tentýž záznam generuje XML s přeházenými elementy a v OCFL vzniká zbytečná verze.

   Volání ``order_by()`` obchází prefetch cache: pokud by se do cesty generátoru přidal
   ``prefetch_related``, přednačtená data se nepoužijí a relace se dotáže znovu.

   :param related_manager: Manažer nebo QuerySet relace, ze které se načítají navázané záznamy.
   :return: QuerySet se stabilním řazením; při nemožnosti doplnit řazení původní QuerySet.
