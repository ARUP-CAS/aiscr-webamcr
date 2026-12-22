GitHub Actions: závislosti a důvěra
========================================

Externí akce v ``.github/workflows/`` odkazují na úplný, 40znakový commit SHA.
Na stejném řádku zůstává komentář úplné verze, například ``# v7.0.1``.
Pravidlo platí také pro akce organizací ``actions`` a ``github``. Lokální
volání ``./.github/workflows/publish_images.yml`` používá obsah stejné revize
repozitáře. SHA identifikuje kód akce; neověřuje bezpečnost tohoto kódu ani
neměnnost stažených nástrojů, kontejnerů, databází nebo síťových služeb.

Inventář závislostí
----------------------------------------

Tabulku sestavuje ``docs/generate_module_docs.py`` z aktivních YAML položek
``uses`` v jobech a krocích workflow. Zahrnuje GitHub i third-party akce;
komentované kroky, shellový text a lokální volání vynechává. Opakovaná volání
stejného vydání sdružuje, rozdílné verze téže akce ponechává samostatně.
Zdrojem verze a commitu jsou workflow, nikoli ručně udržovaný seznam.

.. BEGIN GENERATED GITHUB ACTIONS

.. list-table:: Aktivní externí GitHub Actions
   :header-rows: 1

   * - Akce
     - Vlastník
     - Vydání
     - Commit a zdroj
     - Workflow
   * - ``actions/attest``
     - `actions <https://github.com/actions>`__
     - `v4.2.2 <https://github.com/actions/attest/releases/tag/v4.2.2>`__
     - `1e69f48acb82d1966a394da916b4c1698aa569d6 <https://github.com/actions/attest/tree/1e69f48acb82d1966a394da916b4c1698aa569d6>`__
     - ``.github/workflows/publish_images.yml:211``, ``.github/workflows/publish_images.yml:222``
   * - ``actions/attest-build-provenance``
     - `actions <https://github.com/actions>`__
     - `v4.2.2 <https://github.com/actions/attest-build-provenance/releases/tag/v4.2.2>`__
     - `4d101475d8b20a2381f78447822ac1eab6504dd8 <https://github.com/actions/attest-build-provenance/tree/4d101475d8b20a2381f78447822ac1eab6504dd8>`__
     - ``.github/workflows/publish_images.yml:185``, ``.github/workflows/publish_images.yml:193``
   * - ``actions/cache``
     - `actions <https://github.com/actions>`__
     - `v6.1.0 <https://github.com/actions/cache/releases/tag/v6.1.0>`__
     - `55cc8345863c7cc4c66a329aec7e433d2d1c52a9 <https://github.com/actions/cache/tree/55cc8345863c7cc4c66a329aec7e433d2d1c52a9>`__
     - ``.github/workflows/permission_policy.yml:42``, ``.github/workflows/pre_commit.yml:126``, ``.github/workflows/pre_commit.yml:135``
   * - ``actions/checkout``
     - `actions <https://github.com/actions>`__
     - `v7.0.1 <https://github.com/actions/checkout/releases/tag/v7.0.1>`__
     - `3d3c42e5aac5ba805825da76410c181273ba90b1 <https://github.com/actions/checkout/tree/3d3c42e5aac5ba805825da76410c181273ba90b1>`__
     - ``.github/workflows/deployment.yml:69``, ``.github/workflows/deployment.yml:76``, ``.github/workflows/new-version.yml:273``, ``.github/workflows/new-version.yml:69``, ``.github/workflows/permission_policy.yml:32``, ``.github/workflows/pre_commit.yml:111``, ``.github/workflows/publish_images.yml:74``, ``.github/workflows/run-tests.yml:79``
   * - ``actions/create-github-app-token``
     - `actions <https://github.com/actions>`__
     - `v3.4.0 <https://github.com/actions/create-github-app-token/releases/tag/v3.4.0>`__
     - `f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc <https://github.com/actions/create-github-app-token/tree/f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc>`__
     - ``.github/workflows/new-version.yml:265``, ``.github/workflows/new-version.yml:61``, ``.github/workflows/pre_commit.yml:316``
   * - ``actions/github-script``
     - `actions <https://github.com/actions>`__
     - `v9.0.0 <https://github.com/actions/github-script/releases/tag/v9.0.0>`__
     - `3a2844b7e9c422d3c10d287c895573f7108da1b3 <https://github.com/actions/github-script/tree/3a2844b7e9c422d3c10d287c895573f7108da1b3>`__
     - ``.github/workflows/pre_commit.yml:375``
   * - ``actions/setup-python``
     - `actions <https://github.com/actions>`__
     - `v7.1.0 <https://github.com/actions/setup-python/releases/tag/v7.1.0>`__
     - `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 <https://github.com/actions/setup-python/tree/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0>`__
     - ``.github/workflows/permission_policy.yml:37``, ``.github/workflows/pre_commit.yml:120``
   * - ``actions/upload-artifact``
     - `actions <https://github.com/actions>`__
     - `v7.0.2 <https://github.com/actions/upload-artifact/releases/tag/v7.0.2>`__
     - `cf430e030ddbb5b0abf93d22962f4752f3646cd9 <https://github.com/actions/upload-artifact/tree/cf430e030ddbb5b0abf93d22962f4752f3646cd9>`__
     - ``.github/workflows/run-tests.yml:228``
   * - ``aquasecurity/trivy-action``
     - `aquasecurity <https://github.com/aquasecurity>`__
     - `v0.36.0 <https://github.com/aquasecurity/trivy-action/releases/tag/v0.36.0>`__
     - `ed142fd0673e97e23eac54620cfb913e5ce36c25 <https://github.com/aquasecurity/trivy-action/tree/ed142fd0673e97e23eac54620cfb913e5ce36c25>`__
     - ``.github/workflows/publish_images.yml:202``, ``.github/workflows/publish_images.yml:233``
   * - ``docker/build-push-action``
     - `docker <https://github.com/docker>`__
     - `v7.4.0 <https://github.com/docker/build-push-action/releases/tag/v7.4.0>`__
     - `c3c9e263c25d99ce0380d002d59b67737d91b0dc <https://github.com/docker/build-push-action/tree/c3c9e263c25d99ce0380d002d59b67737d91b0dc>`__
     - ``.github/workflows/docker_scout.yml:57``, ``.github/workflows/publish_images.yml:127``
   * - ``docker/login-action``
     - `docker <https://github.com/docker>`__
     - `v4.8.0 <https://github.com/docker/login-action/releases/tag/v4.8.0>`__
     - `8aa5831fb8d48d8f76594c7ddde61ae58019f550 <https://github.com/docker/login-action/tree/8aa5831fb8d48d8f76594c7ddde61ae58019f550>`__
     - ``.github/workflows/docker_scout.yml:34``, ``.github/workflows/publish_images.yml:100``, ``.github/workflows/publish_images.yml:93``
   * - ``docker/metadata-action``
     - `docker <https://github.com/docker>`__
     - `v6.2.0 <https://github.com/docker/metadata-action/releases/tag/v6.2.0>`__
     - `dc802804100637a589fabce1cb79ff13a1411302 <https://github.com/docker/metadata-action/tree/dc802804100637a589fabce1cb79ff13a1411302>`__
     - ``.github/workflows/docker_scout.yml:43``, ``.github/workflows/publish_images.yml:107``
   * - ``docker/scout-action``
     - `docker <https://github.com/docker>`__
     - `v1.30.0 <https://github.com/docker/scout-action/releases/tag/v1.30.0>`__
     - `b265cd48f8a1451d2680815b3e8dc4ed65ee16e7 <https://github.com/docker/scout-action/tree/b265cd48f8a1451d2680815b3e8dc4ed65ee16e7>`__
     - ``.github/workflows/docker_scout.yml:73``
   * - ``docker/setup-buildx-action``
     - `docker <https://github.com/docker>`__
     - `v4.4.1 <https://github.com/docker/setup-buildx-action/releases/tag/v4.4.1>`__
     - `f87e5991a6d7451dcb8d9637bfbc97413f497069 <https://github.com/docker/setup-buildx-action/tree/f87e5991a6d7451dcb8d9637bfbc97413f497069>`__
     - ``.github/workflows/docker_scout.yml:30``, ``.github/workflows/publish_images.yml:90``
   * - ``github/codeql-action/upload-sarif``
     - `github <https://github.com/github>`__
     - `v4.39.6 <https://github.com/github/codeql-action/releases/tag/v4.39.6>`__
     - `819595899d1cfe1cc8699600736abce75d59edb3 <https://github.com/github/codeql-action/tree/819595899d1cfe1cc8699600736abce75d59edb3/upload-sarif>`__
     - ``.github/workflows/publish_images.yml:242``
   * - ``sigstore/cosign-installer``
     - `sigstore <https://github.com/sigstore>`__
     - `v4.1.4 <https://github.com/sigstore/cosign-installer/releases/tag/v4.1.4>`__
     - `881c63bd87e38389154debd8331404ce7ca8a3ab <https://github.com/sigstore/cosign-installer/tree/881c63bd87e38389154debd8331404ce7ca8a3ab>`__
     - ``.github/workflows/publish_images.yml:173``

.. END GENERATED GITHUB ACTIONS

Ponechané third-party integrace
----------------------------------------

* ``docker/login-action`` (vlastník ``docker``) přijímá registry tokeny.
  ``docker/setup-buildx-action`` připravuje builder,
  ``docker/metadata-action`` vytváří tagy a metadata a
  ``docker/build-push-action`` sestavuje a publikuje image. Tyto integrace
  Dockeru poskytují potřebnou práci s registry a buildy; publikační job má
  oprávnění ``packages: write``. SHA wrapperů nepinuje Buildx, builder image
  ani vstupní image.
* ``docker/scout-action`` (vlastník ``docker``) zajišťuje existující přehled
  bezpečnosti image a komentáře s oprávněním ``pull-requests: write``.
  Využívá registry a stažené nástroje služby Docker Scout.
* ``aquasecurity/trivy-action`` (vlastník ``aquasecurity``) poskytuje oba
  potřebné výstupy, SBOM a SARIF. Ponechání upstream wrapperu zachovává jeho
  instalační a cache logiku bez vlastní implementace instalátoru CLI. Job má
  mimo jiné ``id-token: write`` a ``packages: write``; stažený Trivy a jeho
  databáze zůstávají dalšími závislostmi. Verze wrapperu není verzí Trivy CLI.
* ``sigstore/cosign-installer`` (vlastník ``sigstore``) zajišťuje instalaci
  nástroje pro podepisování image v GHCR a Docker Hubu. Upstream instalátor
  obsahuje bootstrap kontrolní součty a ověření dalších vydání, které by jinak
  musel zajišťovat vlastní instalátor. Zůstává důvěra v Sigstore, OIDC a registry;
  SHA instalátoru sama neověřuje výsledný podpis image.

Aktualizace a obnova dokumentace
----------------------------------------

Dependabot používá týdenní ekosystém ``github-actions`` s cílem ``test``
a skupinami ``docker-actions`` a ``attest``. Aktualizace prochází běžným
lidským review závislostí. GitHub popisuje aktualizaci SHA i komentáře verze
v `podporovaných ekosystémech Dependabotu <https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories>`_.

Inventář obnovuje existující pre-commit hook ``generate-module-docs`` společně
s další dokumentací závislostí, bez síťových volání a přihlašovacích údajů:

.. code-block:: bash

   pre-commit run generate-module-docs --all-files

Generátor také kontroluje tvar SHA a verzního komentáře; při změně dokumentace
vrátí standardní nenulový kód hooku. Změněné soubory projdou běžnou kontrolou
diffu a dalším spuštěním hooku. Ručně upravovaný text mimo generovaný blok
zachovává. Implementace parseru i inventáře je v ``docs/generate_module_docs.py``;
regresní testy jsou v ``scripts/test_pre_commit_actions_trust.py`` a
``scripts/test_generate_github_actions.py`` a spouští je existující CI test job.

Sdílené CI dokumentace vynechává větve Dependabotu a dalších botů. Inventář
se proto nemusí změnit už v prvním diffu Dependabot PR. Workflow ``Pre-commit``
ho při dalším běhu v každém režimu obnoví před hooky
(``docs/generate_module_docs.py --dependency-docs-only``) a změnu nabídne
v opravném PR, aniž by kvůli ní check selhal. Neplatný odkaz na akci check
dál shodí, protože ho znovu ohlásí hook. Nevzniká samostatný údržbový workflow
ani další pravidelná revize.

Při ručním přidání či opravě pinu lze zjistit commit vydání pomocí
``gh api repos/OWNER/REPO/git/ref/tags/vX.Y.Z``. Je-li ``object.type`` rovno
``tag``, pokračujte přes URL tagového objektu až k typu ``commit``.
SHA anotovaného tagu ani souboru není commit. Alternativou je rozbalený záznam
``^{}`` ve výstupu ``git ls-remote``. Zapište ověřený commit a odpovídající
``# vX.Y.Z`` na stejný řádek; zachovejte subpath a shodné odkazy na stejné vydání.
Lokální kontrola neověřuje existenci commitu v upstream repozitáři.

Relevantní nekompatibilita nebo bezpečnostní omezení patří k vysvětlení dané
aktualizace. Pin wrapperu nepinuje všechny jeho runtime závislosti a Dependabot
nesleduje libovolné verze nástrojů zadané přes ``with: version``.

Nativní SSH agent pro testy na DEV
--------------------------------------

``Run tests`` spouští nativní ``ssh-agent`` a načítá ``SSH_PRIVATE_KEY_SERVER``
z prostředí ``DEV`` pomocí ``ssh-add`` po odstranění CR znaků.
Agenta spouští, klíč načítá a hostitele zapisuje sdílený pomocník
``scripts/ssh_agent.sh``, který používá i workflow nasazení.
Klíč je předán proměnnou prostředí pouze inicializačnímu kroku, bez shellového
trasování a bez zápisu do artefaktů. Mezi kroky se přes ``GITHUB_ENV`` přenášejí
jen ``SSH_AUTH_SOCK`` a ``SSH_AGENT_PID``. Proto agent slouží pozdějšímu SSH
i kroku pro získání výsledků aktuálního pokusu. Neúspěšná inicializace
uklidí agenta ihned; krok s ``always()`` zajišťuje úklid po použití agenta
i po chybě SSH/SCP. Po úklidu agenta se odpojí VPN.
Záznam hostitele ze ``SSH_KNOWN_HOST`` prostředí ``DEV`` zapíše pomocník v inicializačním
kroku do ``known_hosts`` s oprávněním 700 pro ``~/.ssh`` a 644 pro soubor.
Připojení VPN popisuje oddíl o workflow nasazení níže.

Stažený ``test_summary.env`` se čte pouze jako data: musí obsahovat právě
jeden záznam ``PASSED`` a jeden ``FAILED`` s nezáporným celočíselným počtem.
Chybějící, duplicitní, neznámé či neplatné záznamy a binární obsah způsobí
neúspěch před zápisem výstupů a souhrnné tabulky. Obsah souboru se nespouští
jako shell. Konce řádků LF i CRLF a chybějící poslední nový řádek jsou
podporované. V přehledu se počty zobrazí bez úvodních nul.
Úklid agenta proběhne i při odmítnutí souhrnu.

Souhrn načítá Python modul ``webclient/test_run_results.py`` přes
``scripts/collect_test_results.py``. Čtení je omezeno na 4097 bajtů a obsah
delší než 4096 bajtů se odmítne před zpracováním. ``PASSED`` počítá skutečně
úspěšné testy. Přeskočené testy a očekávaná selhání mají vlastní řádky
v přehledu a pole v metadatech. ``FAILED`` zahrnuje chyby, selhání
i neočekávané úspěchy. ``outcome.json`` verze 2 obsahuje také celkový počet
a všechny čtyři kategorie. Ověřují se jejich celočíselné typy, součet, shoda
se dvěma klíči souhrnu a návratový kód procesu. Běh složený jen z očekávaných
selhání může uspět s ``PASSED=0`` a ``FAILED=0``; běžný běh se všemi testy
přeskočenými je chyba. Runner a konzument se nasazují společně; starší ani
smíšená schémata se jako nový výsledek nepřijímají.

Workflow nasazení předává privátní klíč pouze svému kroku SSH. Agent se v něm
načte, použije a ukončí pomocí EXIT trapu při úspěchu i chybě načtení klíče
nebo vzdáleného příkazu. Jeho stav se nepřenáší do dalších kroků a úklid
nezmění původní neúspěšný výsledek na úspěch. Krok načte oba pomocníky SSH
dřív, než spustí agenta, takže chybějící soubor zastaví krok bez agenta.
Životnost agenta, tedy EXIT trap a případné předání přes ``GITHUB_ENV``, si
řídí každé workflow samo; sdílený pomocník ji nemění.

Tag nasazení a vstupy testů se načítají z proměnných prostředí kroku.
Před připojením VPN se ověří formát tagu, režim testů, boolean nasazení
a číselný obsah každého zadaného ``test_cislo``; režim ``konkretni`` číslo
vyžaduje. Vstupy i názvy referencí se předávají jako argumenty se samostatným
uvozením pro vzdálený shell. Tělo vzdáleného testovacího skriptu zůstává
statické; lokální uvozovky samy neřeší další interpretaci příkazu přes SSH.
Oba workflow používají společné sestavení argumentů v
``scripts/ssh_arguments.sh`` a přípravu SSH v ``scripts/ssh_agent.sh``.
Workflow nasazení čte oba soubory i konfiguraci OpenVPN
``.github/vpn/openvpn20_huldio_ci.ovpn`` z odděleného checkoutu na
``github.workflow_sha``. Zvolený tag nadále určuje vlastní soubory nasazení
a skript na serveru. Starší tag lze proto zvolit i při ručním návratu na
předchozí verzi, přestože ještě neobsahuje pomocné skripty SSH, pokud projde
kontrolou původu popsanou níže; nejstarší takové vydání je ``1.2.1-beta3``.
Při návratu na starší tag se na serveru spustí nasazovací skript z tohoto
tagu, včetně jeho původní kontroly připravenosti a návratových kódů. Některé
starší skripty mohou skončit úspěšně a zapsat ``last_deployment_tag.txt``
i po chybě nasazení nebo kontroly. Při schválené kontrole proto ověřte
skutečně nasazenou verzi a připravenost cílového stacku nezávisle na stavu
workflow a záznamu tagu.

Krok ``Verify release provenance`` běží po obou checkoutech a před prvním
použitím jakéhokoli secretu. Odmítne tag, jehož commit není předkem
``origin/main``, a pro obrazy webu, proxy a redis ve zvoleném registru spustí
``gh attestation verify`` s podepisujícím workflow ``publish_images.yml``,
referencí ``refs/heads/main`` a zákazem self-hosted runnerů. Každý obraz musí
vést na právě jeden digest; ten krok předá jako výstup. Žádný vstup kontrolu
nevypne. Vydání sestavená před ``1.2.1-beta3`` mají atestaci z větve ``dev``
a tag ``v0.4.68`` v historii ``main`` není, proto je workflow odmítne.

Ověřené digesty jdou na server jako argumenty se samostatným uvozením.
Statické vzdálené tělo je před použitím ověří proti tvaru
``sha256:<64 hex>`` a předá je v ``AMCR_WEB_DIGEST``, ``AMCR_PROXY_DIGEST``
a ``AMCR_REDIS_DIGEST``. ``scripts/prod_deploy.sh`` od této změny přijme jen
všechny tři platné digesty a obrazy nasadí jako ``<obraz>:<tag>@<digest>``;
bez nich zůstává nasazení podle tagu. Zbývající mezery: skripty podepsaných
vydání před touto změnou digesty ignorují a stahují obrazy podle tagu, takže
mezi ověřením na runneru a stažením na serveru zůstává krátké okno; atestace
prokazuje původ obrazu, ne jeho verzi, takže starší podepsaný obraz pod
novějším tagem by prošel a nasadil by starší revidované vydání; ruční
produkční nasazení zatím původ obrazů neověřuje.

Certifikáty, klíč a heslo VPN zapisují oba workflow z proměnných prostředí
kroku do ``$RUNNER_TEMP/vpn`` s maskou 077, tedy mimo jakýkoli checkout
repozitáře. OpenVPN se spouští s ``--cd`` na tuto složku, uvedeným před
``--config``; konfigurace obsahuje jen názvy souborů, které se proto vyhodnotí
ve složce aktuálního běhu. Workflow nasazení tak ze zvoleného tagu nečte
konfiguraci VPN ani nezapisuje do jeho checkoutu. Kroky VPN dostávají secrets
a adresu serveru jen přes proměnné prostředí a jejich shellový zdroj neobsahuje
výrazy ``${{ }}``; obojí kontrolují regresní testy v
``scripts/test_pre_commit_actions_trust.py``.

Testy na DEV a nasazení na DEV sdílejí concurrency skupinu
``deploy-<repozitář>-DEV`` s ``cancel-in-progress: false``. Platí to i pro
testy bez nasazení, které používají stejný stack. Nasazení na TEST má vlastní
skupinu. GitHub tím nezaručuje FIFO pořadí ani zachování všech čekajících běhů.

Neinteraktivní příkazy nasazení a testování mají uzavřený standardní vstup.
Nemohou tak přečíst zbytek skriptu předávaného vzdálenému Bash přes stdin.
Regresní test používá náhradu nasazení, která stdin skutečně spotřebuje,
a kontroluje následné spuštění všech režimů i zastavení po chybě nasazení.

Runner ověřuje návratový kód migrace i testovacího procesu a před vyhodnocením
dočte oba výstupní proudy. Chybějící či rozporný souhrn, chyba startu a nulový
běžný běh znamenají chybu. Jen režim neúspěšných testů s platným předchozím
vstupem a prázdným výběrem smí skončit jako výslovné ``no-tests``. V režimu
``neuspesne`` chybějící nebo neplatná kořenová tabulka zastaví výběr s chybou.
V režimu ``konkretni`` výběr selže, pokud požadované číslo neurčuje právě
jeden test v nasazené sadě Selenium.

Vlastní diagnostika runneru uvádí ověřenou identitu pokusu, pevně pojmenovanou
fázi selhání, typ výjimky a její zprávu, například
``Chyba testovacího běhu (publication): ValueError: …``. Nakonfigurovaný kořen
výsledků se ve zprávě nahradí značkou ``<results-root>`` v zadaném, absolutním
i vyřešeném tvaru, řídicí znaky včetně zalomení řádku se nahradí mezerou
a délka je omezená. Stejný jednořádkový text runner zapíše do ``outcome.json``.
Workflow u chybového výsledku zobrazí příčinu v souhrnu kroku a jako jednu
chybovou anotaci zakódovanou jako data příkazu workflow, takže text výjimky
nemůže spustit jiný příkaz. Pokud selže i zveřejnění chybového výsledku,
runner vypíše obě příčiny a vrátí neúspěch bez tracebacku. Repozitář je
veřejný, takže zprávy výjimek jsou v logu viditelné; nahrazuje se jen kořen
výsledků. Zachycený výstup samotných testů se tím nefiltruje.

Každý pokus má identitu ``<github.run_id>-<github.run_attempt>``; samostatné
spuštění vygeneruje lokální identitu. Na začátku běhu runner přesune adresář
``current/`` ve svazku výsledků do ``previous/``, starší ``previous/`` smaže
a vytvoří prázdný ``current/``. Je-li ``current/`` nebo ``previous/`` odkaz či
junction, běh skončí chybou a nic nesmaže. Runner předá ``current/``
testovacímu nastavení přes ``AMCR_TEST_OUTPUT_DIR``; souhrn, nová tabulka,
snímky a výstup tak patří jedinému běhu. Kořenový ``results.xlsx`` poskytuje
výsledky pro výběr v režimu ``neuspesne``. Režim ``konkretni`` vyhledá číslo
ve zdrojových souborech nasazené sady Selenium. Po dokončeném dílčím běhu se
aktualizují řádky spuštěných testů a ostatní výsledky se zachovají. Dokončený
číslovaný běh kořenovou tabulku založí, pokud dosud chybí. Záznam
``outcome.json`` s identitou, režimem, stavem a otisky souborů se atomicky
zveřejní poslední. Adresář ``previous/`` uchovává výstup předchozího běhu
pro diagnostiku.

Souběh běhů z CI vylučuje concurrency skupina DEV. Ruční spuštění testů na
serveru během běhu z CI podporováno není, protože oba běhy sdílejí
``current/``. Workflow i v takovém případě odmítne výsledek s jinou identitou
nebo se změněnými soubory.

Selenium registruje ukončení ovladače ihned po jeho vytvoření. Úklid proběhne
i po chybě další inicializace nebo čtení či zápisu tabulky a zachová původní
chybu. Výsledek řádku tabulky vychází z chyb právě zpracovávaného testu.

Workflow stáhne ``current/outcome.json``, ověří jeho schéma a identitu
očekávaného pokusu a teprve potom stahuje přesně pojmenované soubory. Před zveřejněním počtů ověří jejich otisky
a vzájemný soulad. Staré soubory bez identity, jiné pokusy a chybějící či
smíšené artefakty jsou odmítnuty. Výsledkový krok běží i po chybě testů,
aby uchoval aktuální diagnostiku. Při ověřeném kladném počtu ``FAILED``
vypíše anotaci GitHub Actions a vrátí původní nenulový kód. Krok předává
pouze příznak ``ARTIFACTS``; stav a počty zůstávají v přehledu a příslušných
souborech výsledku. Dočasný seznam souborů pro stažení je mimo artefakt
a po skončení kroku se odstraní. Artefakt obsahuje jen ověřený aktuální
balík, u ``no-tests`` žádnou starou tabulku.

Povinné operace sestavení, stažení image, odstranění existujícího stacku,
nasazení a klonování databáze propagují neúspěch přes všechny obaly až do
workflow. PTY obal používá ``script --return`` a nepředává procesu zbytek
vzdáleného skriptu na stdin. Ověřená absence starého stacku je při úklidu
přípustná; chyba jeho inspekce není totéž. Chyba volitelné kompakce paměti
zůstává varováním. Aktuální nasazovací skripty změní záznam posledního
úspěšně nasazeného tagu až po úspěchu povinné přípravy a kontroly
připravenosti. Výběr staršího tagu je ruční.

``scripts/deployment_helpers.sh`` sdílí kontrolu Swarmu, sítě a odstranění stacku,
propagaci návratových kódů a inicializaci logů obou CI wrapperů. Nalezne se
vůči umístění vstupního skriptu. Neaktivní Swarm vypíše příčinu před ukončením.
Rotace odstraňuje pouze přímé soubory ``deployment_*.log`` splňující původní
pravidlo ``-mtime +5``; aktuální log, novější logy, záznam posledního úspěšného
tagu a ostatní soubory zůstávají zachovány.

Klonování databáze i spuštění testů vyhledávají právě jeden aktuální
kontejner webové služby přes společný helper. Jestliže žádný nebo více
kontejnerů odpovídá filtru nebo vyhledání selže, závislý příkaz se nespustí.
``scripts/test_deploy.sh`` podporuje výchozí nasazení bez přepínače,
``-b``, ``-q``, ``-x`` a ``-h``. Nepodporované volby odmítne před voláním Dockeru.

Oba CI nasazovací skripty používají společnou kontrolu připravenosti přes
Python 3 a jeho standardní knihovnu na nasazovacím hostiteli. Očekávané služby
odvodí z Compose konfigurace sloučené Docker CLI. Kontrolují jen cílový stack,
počty a stav požadovaných úloh, probíhající či neúspěšný rollout a skutečné
zdraví dostupných kontejnerů. ``starting`` ani ``unhealthy`` není připravenost.
Chybějící služby, neúplná či chybující inspekce a vypršení desetiminutového
limitu znamenají neúspěch. Záměrně nulové repliky, očekávané dokončené úlohy
a služby bez healthchecku mají výslovné výjimky; cizí kontejnery hostitele
výsledek neovlivňují.

Lokální testy používají dočasný testovací klíč a izolované procesy, nikoli
produkční secrets nebo DEV připojení. Kombinovaná fixture zachovává spustitelné
oprávnění kopírovaných náhrad příkazů a před lokálním i emulovaným vzdáleným
krokem ověřuje jejich skutečný výběr shellem. Chybějící, nespustitelná nebo
zastíněná náhrada test zastaví; neočekávaný neúspěch jiné fáze není platnou
negativní kontrolou. Tato cesta se ověřuje také na Linuxu.
Společné nalezení Bashe v ``scripts/test_shell_utils.py`` dává ve Windows
přednost interpretu vedle nalezené instalace Gitu a jinak používá ``PATH``;
spouštěč WSL se za Bash pro tyto fixture nepovažuje. Chybějící interpret
ukončí test s výslovnou diagnostikou.
Skutečný kontrolní běh potřebuje samostatné schválení cíle a operace.
Před během s ``nasadit_verzi: false`` ověřte, že nasazený spouštěcí skript na DEV
předává identitu pokusu a běžící kontejner webu publikuje
``current/outcome.json`` verze 2. Pokud některá součást ještě používá starší verzi, vyčkejte na
kompatibilní nasazení nebo nejdříve schvalte kontrolu s nasazením. Pro kontrolu
bez nasazení výslovně změňte výchozí hodnotu ``true`` na ``false``, zvolte platné
``test_mod`` a předem dohodnutý test (v režimu ``konkretni`` také odpovídající
``test_cislo``). Uložte URL běhu, revizi workflow i nasazené verze, identitu
pokusu a výsledek SSH i následného stažení výsledků SCP.

Přihlašovací údaje vydání a nasazení
----------------------------------------

Secrets nasazení jsou v prostředích ``DEV`` a ``TEST`` pod stejnými názvy
(``DEPLOYMENT_SERVER``, ``SSH_KNOWN_HOST``, ``SSH_PRIVATE_KEY_SERVER``
a ``VPN_*``); na úrovni repozitáře žádný není. Workflow nasazení deklaruje
prostředí podle vstupu ``environment``. ``Run tests`` deklaruje ``DEV``
s ``deployment: false``, protože testovací běh není záznamem nasazení. ``TEST``
připouští jen běhy z ``main`` a vyžaduje schválení určeným nasazujícím, který
smí schválit i vlastní běh; běh pro TEST z jiné větve skončí dřív, než secrets
dostane. ``DEV`` nemá politiku větví ani schvalovatele, aby šly testy spustit
z libovolné větve. Regresní testy hlídají deklarace prostředí a to, že žádný
job nečte secret s příponou ``_DEV`` nebo ``_TEST``.

Přijatá zbytková rizika: klíč SSH pro DEV a identita VPN, kterou DEV a TEST
sdílejí, jsou dostupné workflow spuštěnému z libovolné větve, a tím každému
s právem zápisu. Administrátoři mohou ochranu prostředí i pravidla PR obejít.
Větve založené před přesunem secrets do prostředí čtou dřívější názvy; pro
``Run tests`` je rebasujte na ``test``.

Přihlašovací údaje pro vydání jsou v prostředí ``release``, které připouští
pouze běhy z větve ``main`` a nemá vlastní schvalovatele; vydání dál schvaluje
krok ``release_gate`` v prostředí ``testing`` nebo ``production``. Prostředí
deklarují s ``deployment: false`` jen joby ``update_files`` a ``new_version``
v ``new-version.yml`` a job ``build_publish_images`` v ``publish_images.yml``.
Reusable workflow ho musí deklarovat sám, protože ``secrets: inherit``
nepředává secrets prostředí. V ``release`` je privátní klíč aplikace vydání
``aiscr-amcr-actions`` (``AISCR_AMCR_ACTIONS_KEY``) a zapisovací token Docker
Hub (``DOCKER_HUB_TOKEN``). Aplikace vydání má jako jediná výjimku v pravidlech
větve ``main``, protože ``new-version.yml`` zapisuje release commit přímo do
``main``; v pravidlech větve ``test`` výjimku nemá.

Job ``update_files`` při každém vydání zapíše tag do ``CITATION.cff`` a tag bez
prefixu ``v`` do ``package.json`` a obou kořenových polí ``version``
v ``package-lock.json``; verzi zapisuje ``npm version`` z runneru bez skriptů
životního cyklu. Vydání skončí chybou, pokud zapsaná verze neodpovídá tagu nebo
pokud se v manifestech změnilo víc než řádky kořenové verze. Všechny tři soubory
pak commitne a pushne jediný krok ``Commit release metadata`` před krokem
``Set final SHA``, takže tag ukazuje na commit, který je nese.

Opravné PR z pre-commit zakládá samostatná aplikace ``aiscr-pre-commit``
s oprávněním zápisu ``contents`` a ``pull_requests``, bez výjimky v jakémkoli
rulesetu. Její klíč ``AISCR_PRECOMMIT_KEY`` a proměnná
``AISCR_PRECOMMIT_CLIENT_ID`` jsou na úrovni repozitáře, protože pre-commit
běží i pro PR do ``main`` a ``test``. Workflow z libovolné větve tak s tímto
klíčem získá jen oprávnění, která má sám přispěvatel s právem zápisu.

Docker Scout se k Docker Hub přihlašuje samostatným tokenem jen pro čtení
``DOCKER_SCOUT_TOKEN`` na úrovni repozitáře, protože běží pro PR do ``main``,
které prostředí ``release`` nepřipouští. ``GITHUB_TOKEN`` nesmí vytvářet ani
schvalovat pull requesty; obojí vypíná jediné nastavení oprávnění workflow
v repozitáři. Opravné PR zakládá aplikace pre-commit, na jejíž token se toto
nastavení nevztahuje. Zápis do GHCR
přes ``GITHUB_TOKEN`` s ``packages: write`` omezit na ``main`` nelze; ochranou
je ověření původu image při nasazení.

Regresní testy v ``scripts/test_pre_commit_actions_trust.py`` hlídají, že
``release`` deklarují a klíč vydání i zapisovací token Docker Hub čtou právě
uvedené joby, že klíč aplikace pre-commit čte jen pre-commit a že Docker Scout
nedeklaruje žádné prostředí.

Zapnutí vynucení a obnova
-----------------------------

Nastavení je pro celý repozitář. Pinování pouze na ``test`` nestačí, pokud
``main``, vydávaný tag nebo jiná spouštěná větev používá staré akce. GitHub
vynucuje SHA i pro vlastní akce; jeho pravidlo pro reusable workflows je
odlišné. Zdejší lokální kontrola záměrně požaduje SHA u všech externích
``uses``, lokální ``./`` volání zachovává. Podrobnosti:
`nastavení GitHub Actions <https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository>`_.

1. Po lidském review dostaňte připnuté workflow do ``test`` a následně
   schválenou cestou do ``main``. Vyjmenujte všechny další refy určené ke
   spouštění; připravte je, nebo výslovně ukončete podporu jejich opakovaných
   běhů. Publikované tagy se nepřesouvají. Prohlédněte i závislosti v composite
   akcích, které budou na těchto refech skutečně použity.
2. Dokončete schválený DEV kontrolní běh a zaznamenejte skutečné Dependabot PR.
   Před aktivací znovu načtěte stav a zachovejte všechna ostatní nastavení:

   .. code-block:: bash

      gh api repos/ARUP-CAS/aiscr-webamcr/actions/permissions

3. Předložte ke schválení přesnou změnu ``sha_pinning_required`` a kontrolní
   probe. Teprve po připravenosti všech podporovaných refů zapněte v
   ``Settings → Actions → General`` požadavek na úplný commit SHA. Potvrďte
   stejným čtecím API ``sha_pinning_required: true`` a nezměněný zbytek nastavení.
4. Na schváleném dočasném refu spusťte neškodný připnutý kontrolní workflow
   a odpovídající variantu s akcí odkazovanou tagem. Oba mají být bez secrets,
   přístupu k infrastruktuře, publikace image a write tokenu. Připnutá kontrola
   musí projít, varianta s tagem musí být odmítnuta konkrétně kvůli SHA politice.
   Uložte URL, commit a výsledek obou běhů a schválenou cestou odstraňte probe.

Při problému s vybranou akcí nejdříve zvolte jiný ověřený kompatibilní SHA.
Vrácení mutabilních tagů při zapnutém vynucení by obnovu zablokovalo. Vyžaduje-li
nouzová obnova vypnutí pravidla, předem schvalte přesný zásah, zaznamenejte
dočasný stav a teprve pak vraťte workflow. Před opětovným zapnutím zopakujte
kontrolu refů, nastavení a oba probe. Úprava workflow sama vynucení nezapíná.
