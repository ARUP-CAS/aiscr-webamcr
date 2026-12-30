"""
Pre-commit hook: soulad exportních dotazů kopie DB s hromadným importem.

Spouští ``webclient/core/db_copy/drift.py`` bez Djanga a bez databáze, takže běží i v pre-commit
workflow při každém pull requestu. Modul se načítá podle cesty, aby se nespouštěl ``__init__``
aplikačních balíčků. Při rozporu vypíše jeho popis a skončí kódem 1.
"""

import importlib.util
import sys
from pathlib import Path

DRIFT_MODULE = Path(__file__).resolve().parents[1] / "webclient" / "core" / "db_copy" / "drift.py"


def load_drift_module():
    """
    Načte modul ``drift.py`` podle cesty v repozitáři.

    :return: Načtený modul s funkcemi ``collect_errors`` a ``main``.
    """
    spec = importlib.util.spec_from_file_location("db_copy_drift", DRIFT_MODULE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(load_drift_module().main(sys.argv[1:]))
