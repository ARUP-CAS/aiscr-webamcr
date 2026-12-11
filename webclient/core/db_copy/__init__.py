"""
Čitelná kopie databáze AMČR mimo produkci.

Kopie je samostatná PostgreSQL databáze na cílovém serveru. Úloha obnovy čte produkci v jednom
snapshotu, nahraje exportní tabulky do pracovního schématu, doplní klíče, indexy a pohledy a teprve
potom je zveřejní přejmenováním schématu. Obsah balíčku:

- ``sql/<klíč>.sql`` – základní exportní dotazy ve tvaru CSV hromadného importu (geometrie jako WKT,
  bez ``ORDER BY``); klíč je klíč importní třídy nebo název referenční tabulky,
- ``views/<klíč>.sql`` – pohledy rozšířené varianty s čitelnými popisky ``*_pom`` nad tabulkami kopie,
- ``manifest.toml`` – druh tabulky, primární a cizí klíče, deklarované výjimky,
- ``drift.py`` – kontrola souladu dotazů s importem bez Djanga a bez DB (pre-commit hook
  ``scripts/check_db_copy_drift.py``).

Předpoklady na cílovém serveru (připravují správci AMČR a IT admini, aplikace je nezakládá):

1. Databáze kopie a zapisující účet, který je jejím vlastníkem (smí zakládat a mazat schémata).
2. Čtecí role bez přihlášení (``NOLOGIN``); zapisující účet ji má s ``ADMIN OPTION``, aby mohl
   spravovat její členství (PostgreSQL 16).
3. Čtecí účty (``LOGIN``) s hesly; aplikace jim jen uděluje a odebírá členství ve čtecí roli podle
   seznamu v nastavení.
4. Síťový přístup z Celery workerů na cílový server.
5. Heslo zapisujícího účtu v serverovém secretu ``/run/secrets/db_conf`` pod klíčem ``DB_COPY_PASS``;
   ostatní parametry připojení jsou v ``CustomAdminSettings`` (skupina ``db_copy``, položka
   ``db_copy_settings``) a heslo tam být nesmí.
"""
