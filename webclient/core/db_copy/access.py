"""
Členství čtecích účtů ve čtecí roli kopie DB.

Účty a jejich hesla zakládají správci AMČR a IT admini; aplikace jen udržuje členství účtů ze seznamu
v nastavení ve čtecí roli. Zapisující účet a členové s ``ADMIN OPTION`` se nikdy neodebírají.
"""

from __future__ import annotations

import logging

import psycopg2
from psycopg2 import sql

logger = logging.getLogger(__name__)

_MEMBERS = (
    "SELECT r.rolname, m.admin_option FROM pg_auth_members m "
    "JOIN pg_roles r ON r.oid = m.member JOIN pg_roles g ON g.oid = m.roleid WHERE g.rolname = %s"
)


def reader_role_exists(target_kwargs: dict, reader_role: str) -> bool:
    """
    Zjistí, zda na cílovém serveru existuje čtecí role.

    :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení.
    :param reader_role: Název čtecí role.
    :return: ``True``, pokud role existuje.
    """
    with psycopg2.connect(**target_kwargs) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (reader_role,))
        found = cursor.fetchone() is not None
    connection.close()
    return found


def sync_reader_access(target_kwargs: dict, copy_settings) -> list[dict]:
    """
    Sladí členství ve čtecí roli se seznamem účtů v nastavení.

    Uvedeným existujícím účtům roli udělí, neuvedeným členům ji odebere; zapisující účet a členy
    s ``ADMIN OPTION`` ponechá. Neexistující uvedené účty vrátí jako upozornění.

    :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení.
    :param copy_settings: Ověřené nastavení kopie DB (:class:`core.db_copy.config.CopySettings`).
    :return: Upozornění ve tvaru ``{"id": <překladové ID>, "params": {...}}``.
    """
    role = copy_settings.reader_role
    listed = list(copy_settings.reader_accounts)
    warnings: list[dict] = []
    connection = psycopg2.connect(**target_kwargs)
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (listed,))
            existing = {row[0] for row in cursor.fetchall()}
            cursor.execute(_MEMBERS, (role,))
            members = {name: admin for name, admin in cursor.fetchall()}
            for name in listed:
                if name not in existing:
                    warnings.append({"id": "core.db_copy.warning.missing_account", "params": {"account": name}})
                elif name not in members:
                    cursor.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(role), sql.Identifier(name)))
                    logger.info("core.db_copy.access.granted", extra={"account": name})
            for name, admin in members.items():
                if name not in listed and not admin and name != copy_settings.user:
                    cursor.execute(sql.SQL("REVOKE {} FROM {}").format(sql.Identifier(role), sql.Identifier(name)))
                    logger.info("core.db_copy.access.revoked", extra={"account": name})
    finally:
        connection.close()
    return warnings
