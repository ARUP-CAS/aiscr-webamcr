"""
Nastavení kopie DB a připojení k produkci a k cílové databázi.

Parametry cílového serveru jsou v ``CustomAdminSettings`` (skupina ``db_copy``, položka
``db_copy_settings``, hodnota JSON); heslo zapisujícího účtu je jen v serverovém secretu pod klíčem
``DB_COPY_PASS`` (``settings.DB_COPY_PASS``) a v nastavení být nesmí.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from django.conf import settings
from django.core.exceptions import ValidationError

SETTINGS_GROUP = "db_copy"
SETTINGS_ITEM = "db_copy_settings"
SECRET_KEY_NAME = "DB_COPY_PASS"
DEFAULT_PORT = 5432
DEFAULT_PARALLEL_CONNECTIONS = 4
MAX_PARALLEL_CONNECTIONS = 16
APPLICATION_NAME = "amcr-db-copy"

#: Povinné klíče hodnoty nastavení a jejich typ.
REQUIRED_KEYS = {"HOST": str, "NAME": str, "USER": str, "READER_ROLE": str}
#: Volitelné klíče hodnoty nastavení a jejich typ.
OPTIONAL_KEYS = {"PORT": int, "READER_ACCOUNTS": list, "REFRESH_TIME": str, "PARALLEL_CONNECTIONS": int}
_SECRET_LIKE_KEY = re.compile(r"PASS|PWD|SECRET|TOKEN", re.IGNORECASE)
_ROLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.@-]{0,62}$")
_REFRESH_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
#: Klíče ``OPTIONS`` Django spojení, které zpracuje jen Django a ``psycopg2.connect`` je nepřijme.
_DJANGO_ONLY_OPTIONS = frozenset({"isolation_level", "server_side_binding", "pool", "assume_role"})


class CopyConfigurationError(Exception):
    """Kopie DB není nastavená, nebo chybí secret s heslem zapisujícího účtu."""


@dataclass(frozen=True)
class CopySettings:
    """
    Ověřené nastavení kopie DB.

    :ivar host: Hostitel cílového DB serveru.
    :ivar port: Port cílového DB serveru.
    :ivar name: Název databáze kopie.
    :ivar user: Zapisující účet (vlastník databáze kopie).
    :ivar reader_role: Čtecí role, jejímž členům aplikace zpřístupňuje kopii a snapshoty.
    :ivar reader_accounts: Účty, které mají být členy čtecí role.
    :ivar refresh_time: Denní čas plánované obnovy ``(hodina, minuta)``, nebo ``None`` bez plánu.
    :ivar parallel_connections: Počet paralelních čtecích spojení do produkce.
    """

    host: str
    port: int
    name: str
    user: str
    reader_role: str
    reader_accounts: tuple[str, ...] = field(default_factory=tuple)
    refresh_time: tuple[int, int] | None = None
    parallel_connections: int = DEFAULT_PARALLEL_CONNECTIONS

    def public_summary(self) -> dict:
        """
        Vrátí parametry připojení pro zobrazení v administraci, bez hesla.

        :return: Slovník hostitele, portu, databáze a zapisujícího účtu.
        """
        return {"host": self.host, "port": self.port, "name": self.name, "user": self.user}


def parse_settings_value(raw_value) -> CopySettings:
    """
    Ověří hodnotu nastavení kopie DB a převede ji na :class:`CopySettings`.

    :param raw_value: Text JSON z ``CustomAdminSettings.value`` nebo již načtený slovník.
    :return: Ověřené nastavení.
    :raises ValueError: Pokud hodnota není objekt JSON, obsahuje neznámý nebo heslu podobný klíč,
        chybí v ní povinný klíč nebo má některá hodnota nesprávný typ či tvar.
    """
    value = json.loads(raw_value) if isinstance(raw_value, str) else raw_value
    if not isinstance(value, dict):
        raise ValueError("The db_copy_settings value must be a JSON object.")
    secret_like = sorted(key for key in value if _SECRET_LIKE_KEY.search(key))
    if secret_like:
        raise ValueError(
            f"Passwords and secrets must not be stored here ({', '.join(secret_like)}); "
            f"the writer password belongs in the server secret {SECRET_KEY_NAME}."
        )
    unknown = sorted(set(value) - set(REQUIRED_KEYS) - set(OPTIONAL_KEYS))
    if unknown:
        raise ValueError(f"Unknown keys: {', '.join(unknown)}.")
    missing = sorted(key for key in REQUIRED_KEYS if not value.get(key))
    if missing:
        raise ValueError(f"Missing required keys: {', '.join(missing)}.")
    for key, expected in {**REQUIRED_KEYS, **OPTIONAL_KEYS}.items():
        if key in value and not (isinstance(value[key], expected) and not isinstance(value[key], bool)):
            raise ValueError(f"{key} must be of type {expected.__name__}.")
    port = value.get("PORT", DEFAULT_PORT)
    if not 1 <= port <= 65535:
        raise ValueError("PORT must be between 1 and 65535.")
    parallel = value.get("PARALLEL_CONNECTIONS", DEFAULT_PARALLEL_CONNECTIONS)
    if not 1 <= parallel <= MAX_PARALLEL_CONNECTIONS:
        raise ValueError(f"PARALLEL_CONNECTIONS must be between 1 and {MAX_PARALLEL_CONNECTIONS}.")
    accounts = value.get("READER_ACCOUNTS", [])
    for name in [value["USER"], value["READER_ROLE"], *accounts]:
        if not isinstance(name, str) or not _ROLE_NAME.match(name):
            raise ValueError(f"{name!r} is not a valid PostgreSQL role name.")
    refresh_time = None
    if value.get("REFRESH_TIME"):
        match = _REFRESH_TIME.match(value["REFRESH_TIME"])
        if not match:
            raise ValueError("REFRESH_TIME must be in the form HH:MM.")
        refresh_time = (int(match.group(1)), int(match.group(2)))
    return CopySettings(
        host=value["HOST"],
        port=port,
        name=value["NAME"],
        user=value["USER"],
        reader_role=value["READER_ROLE"],
        reader_accounts=tuple(dict.fromkeys(accounts)),
        refresh_time=refresh_time,
        parallel_connections=parallel,
    )


def validate_custom_admin_setting(instance) -> None:
    """
    Ověří položku ``CustomAdminSettings`` skupiny ``db_copy`` před uložením.

    :param instance: Ukládaná instance administrátorského nastavení.
    :raises ValidationError: Pokud jde o jinou položku skupiny ``db_copy``, položka už existuje,
        nebo hodnota neprojde :func:`parse_settings_value`.
    """
    if instance.item_group != SETTINGS_GROUP:
        return
    if instance.item_id != SETTINGS_ITEM:
        raise ValidationError(
            {"item_id": f"The only supported setting of the {SETTINGS_GROUP} group is {SETTINGS_ITEM}."}
        )
    from core.setting_models import CustomAdminSettings

    duplicates = CustomAdminSettings.objects.filter(item_group=SETTINGS_GROUP, item_id=SETTINGS_ITEM)
    if instance.pk:
        duplicates = duplicates.exclude(pk=instance.pk)
    if duplicates.exists():
        raise ValidationError({"item_id": f"A {SETTINGS_ITEM} setting already exists."})
    try:
        parse_settings_value(instance.value)
    except (ValueError, TypeError, json.JSONDecodeError) as err:
        raise ValidationError({"value": str(err)}) from err


def load_settings() -> CopySettings | None:
    """
    Načte a ověří nastavení kopie DB z ``CustomAdminSettings``.

    :return: Ověřené nastavení, nebo ``None``, pokud položka chybí nebo je neplatná (kopie není nastavená).
    """
    from core.setting_models import CustomAdminSettings

    item = CustomAdminSettings.objects.filter(item_group=SETTINGS_GROUP, item_id=SETTINGS_ITEM).last()
    if item is None:
        return None
    try:
        return parse_settings_value(item.value)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def writer_password() -> str:
    """
    Vrátí heslo zapisujícího účtu ze serverového secretu.

    :return: Heslo z ``settings.DB_COPY_PASS``.
    :raises CopyConfigurationError: Pokud secret heslo neobsahuje; zpráva uvádí jen název klíče.
    """
    password = getattr(settings, SECRET_KEY_NAME, "")
    if not password:
        raise CopyConfigurationError(f"The server secret has no {SECRET_KEY_NAME} key for the copy writer account.")
    return password


def production_connection_kwargs() -> dict:
    """
    Sestaví parametry psycopg2 pro čtecí spojení do produkce.

    Vychází z nastavení spojení ``default`` (v testech ukazuje na testovací databázi) včetně jeho
    ``OPTIONS`` (např. ``sslmode``). Nahradí jen volbu ``options``, která u aplikačních spojení nastavuje
    ``statement_timeout``: exportní dotazy smějí běžet déle než 90 s. Klíče ``OPTIONS``, které zpracovává
    jen Django a nejsou parametry libpq, vynechá.

    :return: Parametry pro ``psycopg2.connect``.
    """
    from django.db import connections

    database = connections["default"].settings_dict
    options = {key: value for key, value in (database.get("OPTIONS") or {}).items() if key not in _DJANGO_ONLY_OPTIONS}
    return {
        **options,
        "dbname": database["NAME"],
        "user": database["USER"],
        "password": database["PASSWORD"],
        "host": database["HOST"],
        "port": database["PORT"],
        "application_name": APPLICATION_NAME,
        "options": "-c statement_timeout=0",
    }


def target_connection_kwargs(copy_settings: CopySettings) -> dict:
    """
    Sestaví parametry psycopg2 pro zapisující spojení do databáze kopie.

    :param copy_settings: Ověřené nastavení kopie DB.
    :return: Parametry pro ``psycopg2.connect``.
    :raises CopyConfigurationError: Pokud v secretu chybí heslo zapisujícího účtu.
    """
    return {
        "dbname": copy_settings.name,
        "user": copy_settings.user,
        "password": writer_password(),
        "host": copy_settings.host,
        "port": copy_settings.port,
        "application_name": APPLICATION_NAME,
        "options": "-c statement_timeout=0",
    }
