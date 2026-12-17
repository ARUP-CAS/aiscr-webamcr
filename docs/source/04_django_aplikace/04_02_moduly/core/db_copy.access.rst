CORE db_copy.access
===================

Modul db_copy.access.

.. py:currentmodule:: core.db_copy.access

Přehled modulu
--------------

Čtecí přístup ke kopii DB: členství čtecích účtů ve čtecí roli a práva role na schémata kopie.

Účty a jejich hesla zakládají správci AMČR a IT admini; aplikace jen udržuje členství účtů ze seznamu
v nastavení ve čtecí roli a roli uděluje ``USAGE`` a ``SELECT`` na zveřejněná schémata, která založily
úlohy kopie. Přístup se slaďuje na začátku každé obnovy a snapshotu, takže účet odebraný ze seznamu
přijde o přístup, i když úloha potom selže.

Neuvedený člen role (kromě zapisujícího účtu), jehož členství mu dovoluje práva role používat
(``INHERIT`` nebo ``SET``), o členství přijde, i když má ``ADMIN OPTION``. PostgreSQL 16 dovolí
zapisujícímu účtu odebrat jen členství, která sám udělil; jiná ponechá s varováním. Proto se členství
po odebrání načtou znovu, a může-li neuvedený člen roli dál používat, slaďování selže s jeho názvem
a úloha skončí dřív, než čte produkci. Čtecí účty proto dostávají roli jen od úloh kopie.

Členství jen s ``ADMIN OPTION`` (bez ``INHERIT`` a ``SET``) zůstává, protože samo kopii číst nedovolí.
Jeho držitel ale může roli udělit jinému účtu i sám sobě. Udělí-li ji účtu, který v seznamu není,
zapisující účet takové členství neudělil a nemůže ho odebrat: příští úloha skončí dřív, než čte
produkci, a uvede název účtu. ``ADMIN OPTION`` na čtecí roli proto má jen zapisující účet. Čtecí roli
zakládají IT admini pod účtem superuživatele cílového serveru, aby takové členství nedostal žádný
správce: správce bez práv superuživatele, který roli založí s ``CREATEROLE``, ho od PostgreSQL 16
dostane automaticky.

Změna čtecí role: IT admini pod účtem superuživatele cílového serveru založí novou roli bez přihlášení
(``NOLOGIN``) a zapisujícímu účtu ji udělí s ``ADMIN OPTION``; superadmin novou roli zapíše do
nastavení kopie. Příští obnova nebo snapshot udělí novou roli uvedeným účtům a práva na všechna
zveřejněná schémata kopie, takže účty čtou i dříve vytvořené snapshoty. Práva staré role aplikace
neodebírá: po dokončení té úlohy je IT admini odstraní příkazem ``DROP OWNED BY <stará role>``
v databázi kopie a starou roli smažou.

Funkce
------

.. py:function:: reader_role_exists(target_kwargs, reader_role)

   Zjistí, zda na cílovém serveru existuje čtecí role.

   :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení.
   :param reader_role: Název čtecí role.
   :return: ``True``, pokud role existuje.

.. py:function:: sync_reader_access(target_kwargs, copy_settings)

   Sladí členství ve čtecí roli se seznamem účtů v nastavení a udělí roli přístup ke schématům kopie.

   Uvedeným existujícím účtům roli udělí a neexistující uvedené účty vrátí jako upozornění. Neuvedeným
   členům kromě zapisujícího účtu odebere členství, které jim dovoluje práva role používat, i když mají
   ``ADMIN OPTION``; členství jen s ``ADMIN OPTION`` ponechá. Roli z nastavení udělí ``USAGE``
   a ``SELECT`` na každé zveřejněné schéma se značkou kopie, takže po změně role čtou účty i dříve
   vytvořené snapshoty.

   :param target_kwargs: Parametry ``psycopg2.connect`` zapisujícího spojení.
   :param copy_settings: Ověřené nastavení kopie DB (:class:`core.db_copy.config.CopySettings`).
   :return: Upozornění ve tvaru ``{"id": <překladové ID>, "params": {...}}``.
   :raises psycopg2.Error: Pokud zapisující účet nemůže členství nebo práva změnit.
   :raises core.db_copy.pipeline.CopyJobError: ``core.db_copy.failure.reader_not_revoked`` s názvy účtů,
       které po odebrání mohou roli dál používat (členství udělila jiná role než zapisující účet).

.. py:function:: _unlisted_readers(members, listed, writer)

   Seřazení neuvedení členové kromě zapisujícího účtu, kterým členství dovoluje práva role používat.
