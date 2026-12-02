"""
Čtecí přístup ke kopii DB: členství čtecích účtů ve čtecí roli a práva role na schémata kopie.

Účty a jejich hesla zakládají správci AMČR a IT admini; aplikace jen udržuje členství účtů ze seznamu
v nastavení ve čtecí roli a roli uděluje ``USAGE`` a ``SELECT`` na zveřejněná schémata, která založily
úlohy kopie. Zapisující účet a členové s ``ADMIN OPTION`` se nikdy neodebírají. Přístup se slaďuje na
začátku každé obnovy a snapshotu, takže účet odebraný ze seznamu přijde o přístup, i když úloha potom
selže.

Změna čtecí role: IT admini založí novou roli bez přihlášení (``NOLOGIN``) a zapisujícímu účtu ji
udělí s ``ADMIN OPTION``; superadmin novou roli zapíše do nastavení kopie. Příští obnova nebo snapshot
udělí novou roli uvedeným účtům a práva na všechna zveřejněná schémata kopie, takže účty čtou i dříve
vytvořené snapshoty. Práva staré role aplikace neodebírá: po dokončení té úlohy je IT admini odstraní
příkazem ``DROP OWNED BY <stará role>`` v databázi kopie a starou roli smažou.
"""

from __future__ import annotations

import logging

import psycopg2
from core.db_copy import pipeline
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
    Sladí členství ve čtecí roli se seznamem účtů v nastavení a udělí roli přístup ke schématům kopie.

    Uvedeným existujícím účtům roli udělí, neuvedeným členům ji odebere; zapisující účet a členy
    s ``ADMIN OPTION`` ponechá. Neexistující uvedené účty vrátí jako upozornění. Roli z nastavení udělí
    ``USAGE`` a ``SELECT`` na každé zveřejněné schéma se značkou kopie, takže po změně role čtou účty
    i dříve vytvořené snapshoty.

    :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení.
    :param copy_settings: Ověřené nastavení kopie DB (:class:`core.db_copy.config.CopySettings`).
    :return: Upozornění ve tvaru ``{"id": <překladové ID>, "params": {...}}``.
    :raises psycopg2.Error: Pokud zapisující účet nemůže členství nebo práva změnit.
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
            for schema in pipeline.published_schemas(cursor):
                cursor.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role))
                )
                cursor.execute(
                    sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(role)
                    )
                )
    finally:
        connection.close()
    return warnings
