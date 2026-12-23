Správa souborů
================================

Adresářová struktura
---------------------

Zde nalezneme dokumentaci adresářové struktury. Je zde popsané členění aplikace a jednotlivé pomocné adresáře.

Migrace souborů
----------------

Soubory je možné migrovat z napojeného disku. Adresář disku je potřeba připojit v souboru `docker-compose.yml`

.. code::

    volumes:
      - static_data:/vol/web
      - locale_data:/vol/web/locale
      - nginx_data:/vol/web/nginx/data
      - /home/migrace:/vol/data-migrace

Dále je potřeba pomocí `docker ps` zjistit jméno kontejneru `web`.

.. code::

  CONTAINER ID   IMAGE                                                  COMMAND                  CREATED             STATUS                       PORTS                                       NAMES
  e194b701484f   docker.elastic.co/kibana/kibana:8.7.0                  "/bin/tini -- /usr/l…"   About an hour ago   Up About an hour             5601/tcp                                    swarm_webamcr_kibana.1.4px4trp5xijig0ejcqz1acg5d
  3402cefa27e7   docker.elastic.co/logstash/logstash:8.7.0              "/usr/local/bin/dock…"   About an hour ago   Up About an hour             5044/tcp, 9600/tcp                          swarm_webamcr_logstash.1.71klpmeb3q272lzcc1pakoqjf
  7b3be0411ce4   aiscr/webamcr:latest                                   "celery -A webclient…"   About an hour ago   Up About an hour (healthy)                                               swarm_webamcr_celery_beat.1.g1zndizd68dfu708230td1tfy
  0cf413cdc3b1   aiscr/webamcr:latest                                   "entrypoint.sh"          About an hour ago   Up About an hour (healthy)                                               swarm_webamcr_web.1.1q93chcyn82p3zdo8iu984uri
  cef2470cc831   prom/prometheus:latest                                 "/bin/prometheus --c…"   About an hour ago   Up About an hour             9090/tcp                                    swarm_webamcr_prometheus.1.osz30uu1pckcogflzh9se7tmd
  5cab21877946   aiscr/webamcr:latest                                   "celery -A webclient…"   About an hour ago   Up About an hour (healthy)                                               swarm_webamcr_celery_worker.1.752w4bsoyableg6x1zdnrcwgr
  850b1657a7a1   aiscr/webamcr-redis:latest                             "/scripts/docker-ent…"   9 hours ago         Up 9 hours (healthy)         6379/tcp                                    swarm_webamcr_redis.1.xslv39mgzz2zudr3z72v4thjy
  f19ba9884667   eeacms/rsync:latest                                    "/docker-entrypoint.…"   9 hours ago         Up 9 hours                                                               swarm_webamcr_sidecar.1.sg7q4p5cyh8l91m0krfdvihxl
  a5231bf3a418   selenium/standalone-chrome-debug:latest                "/opt/bin/entry_poin…"   9 hours ago         Up 9 hours                   4444/tcp, 5900/tcp                          swarm_webamcr_selenium.1.xibwehurioq04rd6xg03754f9
  d18717dde41a   gcr.io/cadvisor/cadvisor:v0.47.2                       "/usr/bin/cadvisor -…"   9 hours ago         Up 9 hours (healthy)         8080/tcp                                    swarm_webamcr_cadvisor.1.24gby7pk1b3348kx4dt1gusoq
  ce64c257ab86   quay.io/prometheuscommunity/postgres-exporter:latest   "/bin/postgres_expor…"   9 hours ago         Up 9 hours                   9187/tcp                                    swarm_webamcr_postgresql_exporter.1.mez0feh4u795p6k1egxqa039x
  86525998ff16   grafana/grafana-enterprise:8.2.0                       "/run.sh"                9 hours ago         Up 9 hours                   3000/tcp                                    swarm_webamcr_grafana.1.5yuq1l4hrvxplx9b2dcghdvzj
  9abf78420bd6   docker.elastic.co/elasticsearch/elasticsearch:8.7.0    "/bin/tini -- /usr/l…"   9 hours ago         Up 9 hours                   9200/tcp, 9300/tcp                          swarm_webamcr_elasticsearch.1.tysx1j4ls70ugef3e9v99ited
  ba0e5ae5d249   portainer/portainer-ce:latest                          "/portainer"             9 hours ago         Up 9 hours                   8000/tcp, 9000/tcp, 9443/tcp                tooling_portainer.1.l0spxbs4cp2cbas9m20cltz4g
  7d5bffc3d20d   aiscr/webamcr-proxy:latest                             "/docker-entrypoint.…"   9 hours ago         Up 9 hours (healthy)         8080/tcp                                    swarm_webamcr_proxy.1.ks8xasq9q09ldme8d1ophkx1n
  79b452459fe9   fcrepo/fcrepo:6.4.0                                    "catalina.sh run"        7 months ago        Up 5 weeks                   0.0.0.0:8081->8080/tcp, :::8081->8080/tcp   fcrepo
  633a10eb8ccf   postgres:12.3                                          "docker-entrypoint.s…"   7 months ago        Up 2 months                  0.0.0.0:5433->5432/tcp, :::8081->8080/tcp   fcrepo-postgres

Např. v tomto případě je název `swarm_webamcr_web.1.1q93chcyn82p3zdo8iu984uri`. Název je pak třeba vložit do příkazu
pro spuštění Django shellu.

.. code::

  docker exec -it swarm_webamcr_web.1.1q93chcyn82p3zdo8iu984uri python3 manage.py shell --settings=webclient.settings.production

Migraci provádějí příkazy ``save_single_file_from_storage`` a ``save_files_from_storage``; Django shell ani import
třídy ``FedoraRepositoryConnector`` už není potřeba. Příkaz se spouští stejně jako shell, jen místo ``shell`` se uvede
název příkazu a jeho argumenty.

Pro migraci konkrétního souboru slouží ``save_single_file_from_storage``. Prvním argumentem je ID záznamu, druhým
namapovaný adresář v kontejneru. Ve složce se soubory by název souboru měl být ve formátu `ID.ext`, např. `646372.txt`.

.. code::

  docker exec -it swarm_webamcr_web.1.1q93chcyn82p3zdo8iu984uri python3 manage.py save_single_file_from_storage 646372 /vol/data-migrace --settings=webclient.settings.production

Pro import většího množství souborů slouží ``save_files_from_storage``. Prvním argumentem je namapovaný adresář, soubory
se vybírají přepínačem ``--pks`` (seznam ID) nebo ``--range START END`` (rozsah ID).

.. code::

  docker exec -it swarm_webamcr_web.1.1q93chcyn82p3zdo8iu984uri python3 manage.py save_files_from_storage /vol/data-migrace --range 646372 646373 --settings=webclient.settings.production

Oba příkazy mají volitelné přepínače ``--save-thumbs`` (vygenerovat náhledy) a ``--disable-antivirus``.

.. note::

  Fotografie PAS (soubory samostatných nálezů) procházejí při obnově stejným zpracováním jako při nahrání: odstraní se
  z nich GPS a kontroluje se rozměr (viz :ref:`fotografie-pas-gps`). Fotografii, kterou nelze bezpečně zpracovat nebo
  která překračuje limit rozměru, příkaz neuloží a záznam zůstane beze změny. ``save_single_file_from_storage`` skončí
  chybou, ``save_files_from_storage`` vypíše chybový řádek s číslem záznamu, pokračuje dalším souborem a na konci
  skončí chybou se seznamem neobnovených záznamů; důvod je i ve varování ``pas_image_rejected`` v logu. Chybou dávky
  končí výjimky při obnově (včetně odmítnuté fotografie PAS). Záznam, k němuž ve skladišti chybí soubor, neprošel
  antivirovou kontrolou nebo jehož typ se nepodařilo rozpoznat, se jako dosud jen přeskočí a dávku neukončí chybou
  (``--range`` běžně zahrnuje i záznamy bez souboru ve skladišti).


.. _fotografie-pas-gps:

Fotografie PAS: GPS metadata a velikost
---------------------------------------

Fotografie přiložené k samostatným nálezům (JPEG, PNG, TIFF, HEIC, HEIF) se při nahrání přes web a API, při importu
dat i při obnově ze skladiště před archivací zbavují GPS souřadnic. Úprava probíhá přímo v bajtech souboru
(``core.gps_strip``) a obraz se **nedekóduje ani nepřekóduje**:
pixely, komprese, barevný profil, rozlišení i ostatní metadata zůstanou shodná s originálem a délka souboru se
nemění. Odstraňuje se ukazatel na GPS IFD včetně jeho hodnot a XMP, které obsahuje GPS. Soubor bez GPS se archivuje
beze změny. Jedinou výjimkou je PNG s profilem ``Raw profile type exif`` / ``APP1`` v textovém chunku (výstup
ImageMagick): profil je uložený jako hexadecimální text a nedá se upravit na místě, takže se při nálezu GPS neutralizuje
celý včetně ostatních tagů v něm.

Modul rozumí i kontejneru AVIF (stejná struktura boxů jako HEIF); PAS ho jako MIME typ nepřijímá, ale odstranění
GPS (včetně příkazu ``remove_gps_data``) ho zpracuje.

Pokud soubor nelze spolehlivě rozebrat (poškozená struktura, nepodporovaná varianta jako BigTIFF) nebo po úpravě
GPS obsahuje, vyvolá se ``GpsDataRemovalError`` a soubor se **neuloží**: webové rozhraní i API vrací HTTP 422
a import dat zastaví s hlášením o selhání odstranění GPS.

Rozšířené XMP v JPEG (``xmp/extension``, XMP nad 64 kB rozdělené do více segmentů APP1, např. mapa hloubky z Google
Camera) se skládá podle GUID a offsetu a kontroluje se jako celek, aby text GPS rozdělený na hranici dvou segmentů
neunikl. Najde-li se GPS, neutralizují se všechny segmenty daného GUID; neúplné nebo nesouvislé rozšířené XMP (mezera,
překryv, jiná celková délka) se odmítne. Binární data vložená do XMP (dlouhé úseky base64) se při hledání textu ``GPS``
přeskakují, protože tři náhodná písmena se v nich vyskytují běžně a falešný nález by smazal mapu hloubky nebo zvuk.

Fotografie PAS, u níž má některá strana více než 20 000 px, se odmítne (``PasImageTooLargeError``, HTTP 413).
Rozměr se zjišťuje z hlavičky souboru (``core.image_dimensions``).

Generování náhledů u všech nahrávaných obrázků:

- **JPEG** se dekóduje přes ``Image.draft`` rovnou ve zmenšeném měřítku (1/8), takže i obrázek se stovkami milionů
  pixelů stojí v paměti jen desítky MB. Pillow kontroluje limit ``Image.MAX_IMAGE_PIXELS`` už v ``Image.open`` a nad
  jeho dvojnásobkem obrázek nevrátí, proto se JPEG v takovém případě otevře přímo přes ``JpegImageFile`` a platí
  vlastní strop ``THUMB_JPEG_MAX_PIXELS`` (1 miliarda pixelů); nad ním se použije ikona typu. U **progresivního JPEG**
  ``draft`` paměť neušetří (dekodér drží koeficienty celého obrazu, naměřeno +310 MB při 100 milionech pixelů proti
  +11 MB u baseline), proto pro něj platí nižší strop ``THUMB_PROGRESSIVE_JPEG_MAX_PIXELS`` (100 milionů pixelů). Totéž platí pro
  víceskenový baseline JPEG (u velkých obrazů se spočítají segmenty ``SOS``). Měřítko ``draft`` volí Pillow podle
  kratší strany, takže obraz s extrémním poměrem stran (např. 65535 × 3199) by se nezmenšil; proto se po nastavení
  ``draft`` ověří počet pixelů, které se opravdu dekódují, proti ``MAX_THUMBNAIL_PIXELS`` a nad ním se použije ikona.
- **Ostatní formáty** (PNG, TIFF, BMP a další) se dekódují celé, a proto se u nich po otevření (jen hlavička)
  hlídá práh ``MAX_THUMBNAIL_PIXELS`` (200 milionů pixelů, šířka krát výška). Větší obrázek se nedekóduje a místo
  náhledu se rovnou použije ikona, jako při neúspěšném generování.
- Limit dekompresní bomby Pillow (``Image.MAX_IMAGE_PIXELS``) se při startu aplikace v ``core.apps.CoreConfig.ready``
  nastavuje na stejných 200 milionů pixelů, takže se obrázky do této velikosti dekódují bez varování.

Podmínky nahrávání ostatních souborů se tím nemění.

Klientské nahrávání (``dz.js``): prohlížeče neumí zobrazit TIFF a HEIC/HEIF, takže Dropzone pro ně nevytvoří náhled
v prohlížeči a hlásí chybu náhledu. U těchto formátů se chyba ignoruje a soubor se nahraje (náhled vznikne na serveru).
U ostatních formátů (JPEG, PNG...) chyba náhledu dál znamená poškozený obrázek, zobrazí se a nahrání se zruší.

Nasazení: fail-closed odstranění GPS musí platit pro všechny procesy, které fotografie PAS zpracovávají (web i Celery
workery pro import dat). Skript ``scripts/prod_deploy.sh -u <tag>`` aktualizuje jen image služeb ``web`` a ``proxy``.
Pouhý restart workerů nestačí, protože znovu použije původní image. Starý worker přitom nepracuje správně nejen při
chybě: původní ``remove_gps_data`` vracelo originál, kdykoli EXIF chyběl, neobsahoval GPS nebo se soubor nepodařilo
otevřít, a v ostatních případech upravovalo jen EXIF. Starý worker proto mohl archivovat fotografie s GPS jen v XMP
a soubory, které nešlo otevřít (například HEIC/HEIF), beze změny a bez chyby; má také starý limit
dekompresní bomby Pillow. Po ``-u <tag>`` je proto nutné aktualizovat image i služeb s workery
(``docker service update --image <nový image> <služba workeru>``) nebo použít plné nasazení ``prod_deploy.sh -t <tag>``.
Totéž platí při návratu na předchozí verzi: ``prod_deploy.sh -u <starý tag>`` vrátí jen ``web`` a ``proxy``, takže
``celery_worker`` zůstane na nové verzi s fail-closed odstraněním GPS a import může dál odmítat soubory, zatímco webové
rozhraní už je vrácené. Při návratu použijte ``prod_deploy.sh -t <starý tag>`` nebo aktualizujte image workerů ručně.
Rozpor v nápovědě skriptu (``-u`` je popsáno jako aktualizace všech služeb) sleduje issue #4541.

Po nasazení je vhodné dořešit data archivovaná před touto verzí:

- **Náhledy:** fotografie, jimž dřív náhled nevznikl (například velké obrázky), mají místo něj ikonu typu. Náhledy se
  vygenerují příkazem ``generate_thumbs --force`` (výběr souborů ``--pks``, ``--range`` nebo ``--csv``); bez ``--force``
  se existující náhledy přeskočí. HEIC/HEIF ani po tomto příkazu skutečný náhled nedostanou, protože aplikace nemá
  dekodér těchto formátů (``pillow-heif``) a vždy se použije ikona typu.
- **GPS ve starších fotografiích:** soubory archivované před touto verzí nebyly zbaveny GPS (HEIC/HEIF a fotografie
  s GPS jen v XMP). Odstraní se příkazem ``remove_gps_data <csv>``, kde CSV obsahuje sloupec ``record`` s cestami
  souborů. Soubory, které nejde spolehlivě rozebrat, příkaz nepřepíše a započítá je jako chyby; po běhu proto zkontrolujte
  řádky s chybou ve výstupu a v logu (``core.management.commands.remove_gps_data.error``) a takové soubory řešte ručně.
