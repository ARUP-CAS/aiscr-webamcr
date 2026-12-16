CORE db_copy.config
===================

Modul db_copy.config.

.. py:currentmodule:: core.db_copy.config

Přehled modulu
--------------

Nastavení kopie DB a připojení k produkci a k cílové databázi.

Parametry cílového serveru jsou v ``CustomAdminSettings`` (skupina ``db_copy``, položka
``db_copy_settings``, hodnota JSON); heslo zapisujícího účtu je jen v serverovém secretu pod klíčem
``DB_COPY_PASS`` (``settings.DB_COPY_PASS``) a v nastavení být nesmí.

Třídy
------

.. py:class:: CopyConfigurationError

   Kopie DB není nastavená, nebo chybí secret s heslem zapisujícího účtu.


.. py:class:: CopySettings

   Ověřené nastavení kopie DB.

   :ivar host: Hostitel cílového DB serveru.
   :ivar port: Port cílového DB serveru.
   :ivar name: Název databáze kopie.
   :ivar user: Zapisující účet (vlastník databáze kopie).
   :ivar reader_role: Čtecí role, jejímž členům aplikace zpřístupňuje kopii a snapshoty.
   :ivar reader_accounts: Účty, které mají být členy čtecí role.
   :ivar refresh_time: Denní čas plánované obnovy ``(hodina, minuta)``, nebo ``None`` bez plánu.
   :ivar parallel_connections: Počet paralelních čtecích spojení do produkce.

   **Metody:**

   .. py:method:: public_summary()

      Vrátí parametry připojení pro zobrazení v administraci, bez hesla.

      :return: Slovník hostitele, portu, databáze a zapisujícího účtu.


Funkce
------

.. py:function:: parse_settings_value(raw_value)

   Ověří hodnotu nastavení kopie DB a převede ji na :class:`CopySettings`.

   :param raw_value: Text JSON z ``CustomAdminSettings.value`` nebo již načtený slovník.
   :return: Ověřené nastavení.
   :raises ValueError: Pokud hodnota není objekt JSON, obsahuje neznámý nebo heslu podobný klíč,
       chybí v ní povinný klíč nebo má některá hodnota nesprávný typ či tvar.

.. py:function:: validate_custom_admin_setting(instance)

   Ověří položku ``CustomAdminSettings`` skupiny ``db_copy`` před uložením.

   :param instance: Ukládaná instance administrátorského nastavení.
   :raises ValidationError: Pokud jde o jinou položku skupiny ``db_copy``, položka už existuje,
       nebo hodnota neprojde :func:`parse_settings_value`.

.. py:function:: load_settings()

   Načte a ověří nastavení kopie DB z ``CustomAdminSettings``.

   :return: Ověřené nastavení, nebo ``None``, pokud položka chybí nebo je neplatná (kopie není nastavená).

.. py:function:: writer_password()

   Vrátí heslo zapisujícího účtu ze serverového secretu.

   :return: Heslo z ``settings.DB_COPY_PASS``.
   :raises CopyConfigurationError: Pokud secret heslo neobsahuje; zpráva uvádí jen název klíče.

.. py:function:: production_connection_kwargs()

   Sestaví parametry psycopg2 pro čtecí spojení do produkce.

   Vychází z nastavení spojení ``default`` (v testech ukazuje na testovací databázi) včetně jeho
   ``OPTIONS`` (např. ``sslmode``). Nahradí jen volbu ``options``, která u aplikačních spojení nastavuje
   ``statement_timeout``: exportní dotazy smějí běžet déle než 90 s. Klíče ``OPTIONS``, které zpracovává
   jen Django a nejsou parametry libpq, vynechá.

   :return: Parametry pro ``psycopg2.connect``.

.. py:function:: target_connection_kwargs(copy_settings)

   Sestaví parametry psycopg2 pro zapisující spojení do databáze kopie.

   :param copy_settings: Ověřené nastavení kopie DB.
   :return: Parametry pro ``psycopg2.connect``.
   :raises CopyConfigurationError: Pokud v secretu chybí heslo zapisujícího účtu.
