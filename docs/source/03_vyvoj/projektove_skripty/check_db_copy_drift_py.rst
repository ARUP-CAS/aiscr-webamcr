Skript check_db_copy_drift.py
=============================

Automaticky generovaná dokumentace skriptu ``scripts/check_db_copy_drift.py``.

.. py:currentmodule:: scripts.check_db_copy_drift

Přehled modulu
--------------

Pre-commit hook: soulad exportních dotazů kopie DB s hromadným importem.

Spouští ``webclient/core/db_copy/drift.py`` bez Djanga a bez databáze, takže běží i v pre-commit
workflow při každém pull requestu. Modul se načítá podle cesty, aby se nespouštěl ``__init__``
aplikačních balíčků. Při rozporu vypíše jeho popis a skončí kódem 1.

Funkce
------

.. py:function:: load_drift_module()

   Načte modul ``drift.py`` podle cesty v repozitáři.

   :return: Načtený modul s funkcemi ``collect_errors`` a ``main``.

Zdrojový kód
------------

.. literalinclude:: ../../../../scripts/check_db_copy_drift.py
   :language: python
   :linenos:
