Správa tajných nastavení (Secrets)
===================================

Aplikace využívá Docker secrets pro bezpečné ukládání citlivých konfiguračních údajů.
Secrets jsou spravovány pomocí Docker Swarm a poskytují bezpečný způsob distribuce
hesel, API klíčů a dalších citlivých informací do kontejnerů.

Konfigurace pomocí Docker Secrets (PROD)
-----------------------------------------

V produkčním prostředí jsou citlivé údaje spravovány pomocí Docker secrets.
Jsou definovány následující secrets:

.. note::
   Použití v kontejneru: Docker mountuje každý secret jako soubor v ``/run/secrets/<název_secretu>``.
   Obsah je čistý text/JSON, takže jej stačí číst jako běžný soubor (např. ``cat /run/secrets/db_conf``).

**Aplikační konfigurace**

* ``db_conf`` - Konfigurační soubor se secrets pro backend (DB, Fedora, API klíče, e-mail)

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Klíč
     - Popis
   * - ``FILENAME``
     - Název souboru (např. ``"secrets.json"``), není vyžadováno
   * - ``SECRET_KEY``
     - Django ``SECRET_KEY`` pro kryptografii aplikace
   * - ``DB_NAME``
     - Název PostgreSQL databáze
   * - ``DB_PASS``
     - Heslo uživatele PostgreSQL
   * - ``DB_USER``
     - Uživatelské jméno PostgreSQL
   * - ``DB_HOST``
     - Host PostgreSQL
   * - ``DB_PORT``
     - Port PostgreSQL
   * - ``DB_COPY_PASS``
     - Nepovinné. Heslo zapisujícího účtu čitelné kopie databáze (viz :doc:`kopie_db`); bez něj úlohy kopie selžou s chybou nastavení
   * - ``RECAPTCHA_PUBLIC_KEY``
     - Veřejný klíč Google reCAPTCHA
   * - ``RECAPTCHA_PRIVATE_KEY``
     - Privátní klíč Google reCAPTCHA
   * - ``FEDORA_USER``
     - Uživatelské jméno pro běžné přístupy do Fedora repository
   * - ``FEDORA_USER_PASSWORD``
     - Heslo pro běžné přístupy do Fedora repository
   * - ``FEDORA_PROTOCOL``
     - Protokol pro Fedora endpoint (http/https)
   * - ``FEDORA_SERVER_HOSTNAME``
     - Hostname Fedora repository
   * - ``FEDORA_SERVER_NAME``
     - Název kořenového Fedora kontejneru (segment v URL)
   * - ``FEDORA_PORT_NUMBER``
     - Port Fedora repository
   * - ``FEDORA_ADMIN_USER``
     - Administrátorské uživatelské jméno pro Fedora repository
   * - ``FEDORA_ADMIN_USER_PASSWORD``
     - Administrátorské heslo pro Fedora repository
   * - ``FEDORA_TRANSACTION_URL``
     - Základ transakčního endpointu
   * - ``FEDORA_CONNECT_TIMEOUT``
     - Nepovinné. Timeout navázání spojení s Fedorou v sekundách (výchozí 10)
   * - ``FEDORA_READ_TIMEOUT``
     - Nepovinné. Maximální čekání na další data od Fedory v sekundách (výchozí 300); omezuje čekání na zámek ve Fedoře
   * - ``FEDORA_GET_READ_TIMEOUT``
     - Nepovinné. Read timeout pro čtení z Fedory mimo transakci (náhledy, stažení souborů, historie) v sekundách (výchozí 60); omezuje, jak dlouho zaseknutá Fedora drží worker při zobrazení stránky
   * - ``FEDORA_CONTENT_READ_TIMEOUT``
     - Nepovinné. Read timeout pro zápis obsahu souborů, náhledů a distribucí a pro commit transakce v sekundách (výchozí 600). Nemá být vyšší než ``uwsgi_read_timeout`` v ``proxy/default.conf``, jinak nginx vrátí 504, zatímco zápis doběhne
   * - ``FEDORA_IMPORT_WORKERS``
     - Nepovinné. Počet vláken, která v importu dat souběžně zapisují metadata do Fedory (výchozí 20, na vývojovém prostředí 10). Hodnota 1 zapisuje záznamy postupně jako dřív. Výchozí hodnota, kterou lze přepsat v administraci (viz rozpočet spojení v části Hromadný import v :doc:`/04_django_aplikace/04_01_core/settings`). Import drží až ``FEDORA_IMPORT_WORKERS + 1`` spojení do PostgreSQL, hodnota se tedy musí vejít do ``max_connections`` databáze. Prázdná, nečíselná nebo menší než 1 hodnota start nezastaví: použije se výchozí hodnota a na standardní chybový výstup kontejneru se vypíše varování. Proměnná se načte při startu procesu: její změna se projeví až po restartu služby Celery workeru nebo po úplném nasazení (``scripts/prod_deploy.sh -u`` aktualizuje jen ``web`` a ``proxy``). Bez restartu změňte hodnotu v administraci, projeví se od dalšího importu.
   * - ``FEDORA_IMPORT_FILE_WORKERS``
     - Nepovinné. Počet vláken, která v importu dat souběžně nahrávají soubory do Fedory a pak obnovují metadata dotčených záznamů (výchozí 4). Všechny soubory jednoho záznamu nahrává jedno vlákno. Každé vlákno drží celý nahrávaný soubor v paměti a vlastní spojení do PostgreSQL. Hodnota 1 nahrává soubory postupně jako dřív. Výchozí hodnota, kterou lze přepsat v administraci. Prázdná, nečíselná nebo menší než 1 hodnota start nezastaví: použije se výchozí hodnota a na standardní chybový výstup kontejneru se vypíše varování. Proměnná se načte při startu procesu: její změna se projeví až po restartu služby Celery workeru nebo po úplném nasazení (``scripts/prod_deploy.sh -u`` aktualizuje jen ``web`` a ``proxy``). Bez restartu změňte hodnotu v administraci, projeví se od dalšího importu.
   * - ``DIGIARCHIV_SERVER_URL``
     - Základní URL pro odkazy do Digiarchivu
   * - ``ALLOWED_HOSTS``
     - Povolené host adresy aplikace (může obsahovat více hodnot oddělených mezerou)
   * - ``CSRF_TRUSTED_ORIGINS``
     - Trusted origins pro CSRF (seznam oddělený mezerou)
   * - ``SITE_URL``
     - Veřejná základní URL aplikace
   * - ``DEFAULT_FROM_EMAIL``
     - Výchozí odesílatel e-mailů
   * - ``CLAMD_HOST``
     - Host ClamAV ``clamd`` pro antivirovou kontrolu
   * - ``DEBUG``
     - Přepínač Django ``DEBUG`` (True/False)
   * - ``REDIS_HOST``
     - Host Redis (cache/broker)
   * - ``REDIS_PORT``
     - Port Redis
   * - ``TEST_ENV``
     - Příznak testovacího prostředí (True/False)
   * - ``DIGIARCHIV_UPDATE``
     - URL pro volání indexace v Digiarchivu
   * - ``DIGIARCHIV_PURL``
     - základní URL pro generování odkazu na landing page v Digiarchivu
   * - ``OAI_PURL``
     - základní URL pro generování odkazu do OAI-PMH API
   * - ``DATACITE_URL``
     - API endpoint pro Datacite/IGSN DOI služby
   * - ``DOI_USER``
     - Uživatelské jméno pro Datacite DOI
   * - ``DOI_USER_PASSWORD``
     - Heslo pro Datacite DOI
   * - ``IGSN_USER``
     - Uživatelské jméno pro IGSN
   * - ``IGSN_USER_PASSWORD``
     - Heslo pro IGSN
   * - ``DOI_PREFIX``
     - Prefix DOI identifikátorů
   * - ``IGSN_PREFIX``
     - Prefix IGSN identifikátorů

**Elasticsearch a monitoring**

* ``logstash_elastic_pass`` - Heslo účtu ``amcr_logger``, kterým Logstash zapisuje do Elasticsearch
* ``postgresql_exporter`` - Konfigurace pro PostgreSQL Prometheus exporter
* ``postgresql_exporter_uri`` - URI připojení pro PostgreSQL exporter

**Grafana monitoring**

* ``grafana_admin_password`` - Administrátorské heslo pro Grafana

**Prometheus monitoring**

* ``prometheus_config`` - Konfigurační soubor pro Prometheus

**E-mail konfigurace**

* ``mail_conf`` - Konfigurační soubor s nastavením SMTP serveru pro odesílání emailů

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Klíč
     - Popis
   * - ``EMAIL_HOST``
     - SMTP server pro odesílání e-mailů
   * - ``EMAIL_HOST_USER``
     - Přihlašovací uživatel k SMTP serveru
   * - ``EMAIL_HOST_PASSWORD``
     - Heslo k SMTP serveru
   * - ``EMAIL_PORT``
     - Port SMTP serveru
   * - ``EMAIL_SERVER_DOMAIN_NAME``
     - Doména/server používaná v e-mailových šablonách (např. pro odkazy)

**Redis cache**

* ``redis_host`` - Adresa Redis serveru
* ``redis_pass`` - Heslo pro připojení k Redis serveru (``redis_host`` je načítán z ``db_conf``)

**Testovací konfigurace**

* ``test_conf`` - Konfigurační soubor pro testovací účely

Konfigurace pomocí konfiguračních souborů (DEV)
------------------------------------------------

Ve vývojovém prostředí, typicky při lokálním vývoji, se secrets nahrazují
konfiguračními soubory. Existuje několik přístupů:

**Lokální vývoj**

Pro lokální vývoj se secrets obvykle nahrazují environment proměnnými nebo
konfiguračními soubory uloženými lokálně (mimo verzovací systém).

**Docker Compose**

Při použití Docker Compose lze secrets definovat v ``docker-compose.yml``:

.. code-block:: yaml

   secrets:
     db_conf:
       file: ./secrets/db_conf.txt
     redis_pass:
       file: ./secrets/redis_pass.txt


Správa secrets
--------------

**Zobrazení seznamu secrets**

.. code-block:: bash

   sudo docker secret ls

**Vytvoření nového secretu**

.. code-block:: bash

   echo "secret_value" | sudo docker secret create secret_name -

**Vytvoření secretu ze souboru**

.. code-block:: bash

   sudo docker secret create secret_name /path/to/secret/file

**Odebrání secretu**

.. code-block:: bash

   sudo docker secret rm secret_name
