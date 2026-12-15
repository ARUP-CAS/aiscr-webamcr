# Přispívání do projektu — AMČR (aiscr-webamcr)

Děkujeme za zájem o přispívání do projektu!
Tento dokument popisuje vývojový postup, konvence a pravidla pro přispěvatele.

> Pro AI agenty viz také [AGENTS.md](AGENTS.md) — specifická pravidla pro chování agentů.

---

## Větve a prostředí

| Větev | Prostředí | Pravidlo |
| --- | --- | --- |
| `test` | Staging | Základna pro veškerý vývoj. Vždy větvete od `test`. |
| `main` | Stabilní / integrace | Merguje výhradně lidský reviewer. Nevytvářejte PR přímo do `main`. |

```text
test  ←  feature/<issue>
test  ←  bugfix/<issue>
test  ←  agents/{agent_name}/<topic>   # větve generované AI agenty
main  ←  (pouze humans, po stabilizaci test)
```

---

## Pojmenování větví

| Typ | Vzor | Příklad |
| --- | --- | --- |
| Nová funkce | `feature/<issue>` | `feature/142-import-pas` |
| Oprava chyby | `bugfix/<issue>` | `bugfix/98-migration-error` |
| Agentní obsah | `agents/{agent_name}/<topic>` | `agents/codex/orm-audit` |
| Hotfix na main | `hotfix/<issue>` | `hotfix/200-critical-security` |

---

## Postup pro přispěvatele

1. **Vytvořte issue** (nebo najděte existující) popisující problém nebo funkci.
2. **Větvete od `test`:**

   ```bash
   git checkout test
   git pull origin test
   git checkout -b feature/<číslo-issue>
   ```

3. **Implementujte změnu** — dodržujte konvence popsané níže a v `AGENTS.md`.
4. **Spusťte minimum testů** (viz sekce Testování).
5. **Vytvořte Pull Request** do větve `test`.

---

## Formát Pull Requestu

PR musí obsahovat:

- **Odkaz na issue:** `Closes #<číslo>` nebo `Refs #<číslo>`
- **Motivace:** proč je změna potřebná
- **Popis změny:** co bylo změněno a jak
- **Testování:** co bylo spuštěno, co prošlo, co nešlo spustit

Použijte **Draft PR**, pokud práce není připravena k review.

**Nevytvářejte PR do `main`** — mergování do `main` je výhradně v kompetenci maintainerů.

---

## Commit zprávy

Formát:

```markdown
[typ] stručný popis (#číslo-issue)
```

Povolené typy:

| Typ | Kdy použít |
| --- | --- |
| `feat` | Nová funkce |
| `fix` | Oprava chyby |
| `refactor` | Refactoring bez změny chování |
| `test` | Přidání nebo úprava testů |
| `docs` | Pouze dokumentace |
| `chore` | Build, závislosti, CI konfigurace |
| `style` | Formátování, bez logické změny |
| `perf` | Optimalizace výkonu |

Příklady:

```markdown
[feat] Přidat hromadný export lokalit do CSV (#142)
[fix] Opravit N+1 dotaz v přehledu akcí (#98)
[docs] Aktualizovat docstringy modulu pas (#0)
```

---

## Konvence kódu

### Python

#### Formátování

- `black` s délkou řádku 120
- `isort --profile black`
- `flake8` dle `.flake8`

Spouštění:

```bash
pre-commit run --all-files
```

#### Docstringy

- Jazyk: **výhradně čeština** (s výjimkou definic, názvů tříd apod.)
- Styl: **Sphinx** (`:param:`, `:return:`, `:raises:`)
- Nepoužívejte Google-style sekce (`Args:`, `Returns:`, `Raises:`)

Popisy musí být konkrétní k chování kódu — ne generické šablony.

Nepřijatelné formulace:

```markdown
"Vstupní hodnota"
"Navratová hodnota funkce"
```

Pravidla:

- `:return:` a `:raises:` vždy popisují konkrétní chování
- `:param:` popisuje vliv parametru na chování

Kontrola docstringů před odesláním PR:

```powershell
# Hledej zbývající Google-style bloky
Select-String -Pattern '^\s*(Args:|Returns:|Raises:)'

# Hledej generické formulace
Select-String -Pattern 'Popis parametru|Navratova hodnota funkce|Vstupni hodnota'
```

---

### JavaScript / SCSS

- Auditujte pouze vlastní kód AMČR.
- Vendorované knihovny (`*.min.js`, `vendor/`, `lib/`) neupravujte.
- Knihovny třetích stran přidávejte přes `package.json` (npm, přesná verze). Jen když to nejde (balíček neexistuje, nutné úpravy), vložte je do `webclient/static/vendor/<knihovna>/` a zapište verzi, licenci a zdroj do `webclient/static_vendor.json`; soulad kontroluje pre-commit hook `static-vendor-manifest`.
- Vlastní SCSS: dodržujte strukturu existujících souborů.
- Nové proměnné patří do `_variables.scss`.
- Inline `<script>` bloky minimalizujte — preferujte samostatné soubory.
- Žádný `console.log` v produkčním kódu.

---

## Testování

### Minimum před každým commitem

```bash
# 1. Python kompilace
.venv\Scripts\python.exe -m compileall -q webclient

# 2. Pre-commit hooks
pre-commit run --all-files
```

---

### Dle rozsahu změny

```bash
# Cílené Django testy
python manage.py test <app_name>

# Selenium testy — pouze při relevantním scope
bash scripts/start_selenium_tests.sh
```

---

### Fallback bez Pythonu

Pokud `python` / `python3` není dostupný v prostředí:

1. Uveďte to explicitně v PR / summary.
2. Proveďte alespoň statický diff:

   ```bash
   git diff -- '*.py'
   git diff -- docs/source/09_testovani/selenium_testy.rst
   ```

3. Nikdy neuvádějte, že testy prošly, pokud skripty nešlo spustit.

---

## Automatické kontroly a opravy CI

Workflow `.github/workflows/pre_commit.yml` má jeden požadovaný check `pre-commit`.
Druhý požadovaný check, `permission-policy`, patří samostatnému workflow popsanému
níže v části Kontrola matice oprávnění.
Release PR `test → main` (otevření, znovuotevření nebo aktualizace) obnoví
tranzitivní piny pomocí `scripts/compile_requirements.sh --upgrade` (režim `refresh`).
Poté nainstaluje zkompilované závislosti, spustí regresní testy workflow, obnoví
dokumentaci závislostí přes `docs/licenses/convert_to_rst.py` a provede hooky. Jeho
opravné PR míří do `test`, takže obnovené piny projdou běžným testovacím cyklem.
Ostatní PR do `main` (např. `hotfix/*`) a push do `main` běží v režimu `docs`:
kompilují bez `--upgrade`, obnoví dokumentaci závislostí a provedou hooky, takže do
nich nevstoupí nesouvisející upgrady pinů. Přímé autorské piny v `requirements*.in`
se nemění. Běžné PR do `test` kompilují bez `--upgrade`. Z dokumentace závislostí
v nich před hooky obnoví jen stránky Docker image, JavaScript knihoven a inventář
GitHub Actions (`docs/generate_module_docs.py --dependency-docs-only`), tabulku
Python knihoven ne.

Běhy vyvolané účtem s příponou `[bot]`, PR autora Dependabot a zdrojové větve
`dependabot/*`, `pre-commit-fixes/*` a `deps/python-pins-refresh` jsou úspěšné
no-op běhy s vysvětlením ve workflow summary. Vyloučení platí i při aktualizaci
nebo opakování běhu člověkem. Zahrnuje release commit z release App, který nese
`CITATION.cff`, `package.json` a `package-lock.json`: během release nevzniká další
opravné PR. Ruční výběr režimu vyloučení neobchází.

Ruční spuštění používá jediný vstup `mode` místo původních `dependencies` a
`upgrade_python_pins`:

| Režim | Kompilace a kontroly | Obnova pinů | Dokumentace závislostí |
| --- | --- | --- | --- |
| `checks` | Ano | Ne | Bez Python knihoven |
| `docs` (výchozí) | Ano | Ne | Ano |
| `refresh` | Ano | Ano | Ano |

CLI/API klienti musí posílat vstup `mode`, například:

```bash
gh workflow run pre_commit.yml --ref test -f mode=refresh
gh workflow run pre_commit.yml --ref test -f mode=docs -f bypass_docstring_exclusions=true

gh api --method POST repos/ARUP-CAS/aiscr-webamcr/actions/workflows/pre_commit.yml/dispatches \
  -f ref=test -f 'inputs[mode]=docs'
```

PR běh pracuje přímo se zdrojovým commitem PR; push a ruční běh s commitem daného
spuštění. Změny pinů, dokumentace a hooků se stageují společně a nabídnou v jediném
opravném PR. Oprava původního PR míří do jeho zdrojové větve; oprava po pushi do
`main` míří do `main`. Ruční běh cílí do vybrané větve. Tyto opravné PR nepřenášejí
historii cílové větve do zdrojové.

`scripts/pre_commit_report.py` jednou zachytí skutečný staged diff před commitem.
Popis opravného PR, sticky komentář na původním PR a Actions summary z něj sdílejí
seznam souborů, typy změn a počty přidaných/odebraných řádků. Uvádějí také režim,
zdrojový commit, cílovou větev, provedené operace a diagnostiku; komentář a summary
odkazují na vytvořené nebo aktualizované opravné PR. Neuvádějí možné změny, které
se nestaly. Bez změn opravné PR nevzniká; opakovaný běh aktualizuje existující PR
a komentář. Selhání kompilace, instalace, testů nebo generátoru zabrání publikaci.
Nenulový výsledek hooků zůstává záměrně selháním checku, i když jsou jejich
automatické opravy nabídnuty k review: hooky jako `black`, `isort` nebo generátory
dokumentace vracejí nenulový kód i tehdy, když soubor jen opraví. Původní PR proto
zůstane červené, dokud se jeho opravné PR nesloučí do zdrojové větve a další běh
neprojde. Po mergi tak nezůstávají zapomenuté opravné PR ani commity. Publikační
selhání je označeno samostatně.

Stránky závislostí (Docker image, JavaScript knihovny, inventář GitHub Actions) se
ale obnoví už před hooky, a to v každém režimu. Drift, který v nich zanechal dřívější
merge, typicky PR Dependabotu vyloučené z tohoto workflow, proto skončí v opravném
PR, ale check sám neshodí. Chybu generátoru, například neplatný odkaz na akci nebo
chybějící metadata Docker image, znovu ohlásí hook `generate-module-docs` a check
selže.

Konec logu hooků (`log_tail`, posledních 80 řádků) je dostupný ve sbalitelné sekci
všech tří reportů. Každý diagnostický výpis má limit 6 000 bajtů UTF-8; při
zkrácení konce logu zůstávají poslední řádky. Celkový rozpočet diagnostiky respektuje
60 000 bajtů reportu po vložení metadat a úplného seznamu změn. Zkrácení je označeno;
úplná diagnostika je v odkazovaném workflow logu. Velké výpisy tak nevytlačí ostatní
diagnostické sekce ani seznam změn ze sticky komentáře.

Cílené regresní testy lze spustit bez Dockeru a GitHub přístupu:

```bash
python -m unittest discover -s scripts -p 'test_pre_commit*.py' -v
python -m unittest discover -s scripts -p 'test_generate_*.py' -v
```

Testy nasazovacích skriptů potřebují `bash` (na Windows je spusťte ve WSL).

Workflow `pre-commit` spouští před hooky obě uvedené sady a také Django
testy oprávnění, stahování distribucí a trvalých identifikátorů nad jednorázovou
databází PostGIS. Selhání kterékoli z nich zabrání publikaci. Django testy lokálně
vyžadují Docker, závislosti z `webclient/requirements.txt` a nativní knihovny GDAL,
GEOS a libmagic. Z kořene repozitáře:

```bash
docker run -d --name permission-tests -e POSTGRES_PASSWORD=test-only-password \
  -p 127.0.0.1::5432 postgis/postgis:16-3.4
until docker exec permission-tests pg_isready -h 127.0.0.1 -U postgres; do sleep 1; done
port=$(docker port permission-tests 5432/tcp)
export PERMISSION_TEST_DB_PORT="${port##*:}" PERMISSION_TEST_DB_PASSWORD=test-only-password
(cd webclient && python manage.py test core.tests.test_permission_validation core.tests.test_permission_import \
  core.tests.test_permission_characterization core.tests.test_download_distribution_view \
  dokument.tests.test_permanentni_ident --settings=webclient.settings.permission_tests --noinput)
docker rm -f permission-tests
```

### Kontrola matice oprávnění

Samostatný workflow `.github/workflows/permission_policy.yml` s jobem
`permission-policy` ověřuje, že matice oprávnění pokrývá všechny routy aplikace.
Běží pro každé PR do `test` a `main`, tedy i pro PR automatizace (Dependabot,
obnova pinů, opravná PR), která workflow `pre-commit` vynechává, dále při pushi do
`main` a ručně (`gh workflow run permission_policy.yml --ref test`). U PR kontroluje
sloučený commit, nic neopravuje a nezakládá opravná PR.

Kontrolu spouští hook `permission-policy` z `.pre-commit-config.yaml`. Je ve fázi
`manual`: běžný commit ani `pre-commit run --all-files` ho nespouští, protože
potřebuje nativní knihovny GDAL, GEOS a libmagic a všechny závislosti z
`webclient/requirements.txt` (včetně `uwsgi`, kterou na čistém Windows nelze
sestavit). Na Linuxu nebo ve WSL s balíčky `libgdal-dev`, `libgeos-dev` a
`libmagic1` ho spustíte ručně:

```bash
pre-commit run --hook-stage manual permission-policy --all-files
```

V ochraně větví `test` a `main` musí být mezi požadovanými checky `pre-commit` i
`permission-policy`; bez druhého z nich neplatná matice sloučení neblokuje. Popis
validace a výjimek je v `docs/source/10_bezpecnost/autorizace.rst`.

---

## Generovaná dokumentace a artefakty

Některé soubory jsou modifikovány automaticky skripty nebo hooky:

| Skript | Co generuje |
| --- | --- |
| `docs/generate_module_docs.py` | Sphinx dokumentaci modulů, `docs/source/12_zavislosti/docker_images.rst` (tagy z `docker-compose*.yml` / `Dockerfile-DB` a metadata v `docs/docker_images_meta.yaml`), tabulku služeb compose souborů v `docs/source/02_instalace_nasazeni/nasazovani.rst` (služby z compose souborů režimů nasazení, popisy v `docs/compose_services_meta.yaml`) a další generované RST bloky; volba `--dependency-docs-only` obnoví jen stránky závislostí `docker_images.rst`, `javascript_knihovny.rst` a `github_actions.rst` |
| `docs/generate_selenium_test_docs.py` | Dokumentaci Selenium testů |
| `docs/licenses/convert_to_rst.py` | `docs/source/12_zavislosti/python_knihovny.rst` z `pip-licenses`; navíc obnoví `docker_images.rst`, `javascript_knihovny.rst` a `github_actions.rst` voláním `generate_module_docs.py --dependency-docs-only` |

Pravidla:

1. Ručně neupravujte auto-generované bloky.
2. Po změně Selenium testů spusťte generátor dokumentace.
3. Po změně závislostí zkontrolujte generování seznamu knihoven. Po změně tagů Docker image v compose nebo v `Dockerfile-DB` spusťte `docs/generate_module_docs.py` (nebo `docs/licenses/convert_to_rst.py`), aby zůstal v souladu soubor `docs/source/12_zavislosti/docker_images.rst`. Po přidání, odebrání nebo změně zdroje obrazu služby v `docker-compose.yml`, `docker-compose-proxy.yml`, `git_docker-compose.yml`, `git_docker-compose-proxy.yml` nebo `docker-compose-dev-local-db.yml` spusťte `docs/generate_module_docs.py`. Novou službu nejdřív popište v `docs/compose_services_meta.yaml` a popis odebrané služby z něj odstraňte, jinak generátor skončí chybou a tabulku služeb v `nasazovani.rst` nepřepíše.
4. Tabulka Node.js knihoven (`docs/source/12_zavislosti/javascript_knihovny.rst`): metadata z `node_modules/` se použijí jen při shodě instalované verze s přesným pinem v `package.json`. Při nesouladu generátor vypíše upozornění s doporučením `npm ci` a cizí URL ani licenci nepoužije. Sloupec Odkaz se bere z platných metadat; chybí-li, zůstane odkaz z posledního uloženého generovaného bloku, jinak se doplní URL na npmjs.com. Sloupec Licence se bere z `package-lock.json`, pak z platných metadat a nakonec z posledního uloženého generovaného bloku. Pro aktualizaci odkazů z `homepage` / `repository` spusťte `npm ci` a znovu `docs/generate_module_docs.py`.
5. Tabulka knihoven vkládaných jako statické soubory ve stejném souboru se generuje z `webclient/static_vendor.json`; upravujte manifest, ne RST.

---

## Selenium testy vs. větev `test`

Při ověřování popisů Selenium testů vůči větvi `test`:

```bash
git diff -w test -- webclient/*/tests/test_selenium.py
git diff -w test -- docs/source/09_testovani/selenium_testy.rst
```

Opravujte pouze změny, které mění **smysl testu**.

---

## Authoritative rule sources

Před většími změnami si přečtěte:

1. `CONTRIBUTING.md`
2. `docs/source/03_vyvoj/kodovaci_standardy.rst`
3. `docs/source/04_django_aplikace/04_01_core/docstring_style_guide.rst`
4. `.pre-commit-config.yaml`
5. `.flake8`

---

## OpenSpec workflow

Repozitář verzuje OpenSpec artefakty přímo:

- Specifikace schopností: `openspec/specs/<doména>/spec.md`
- Artefakty změn: `openspec/changes/<změna>/`
- Konfigurace a volba schématu: `openspec/config.yaml` (schéma `spec-driven`)

OpenSpec je vrstva požadavků (`co`); `AGENTS.md` a tento dokument zůstávají
vrstvou `jak` a schvalování. Po úpravě artefaktů spusťte validaci:

```bash
npm run openspec:validate
```

Vstupní body příkazů OpenSpec jsou dodány podle nástroje (např.
`.github/prompts/opsx-*.prompt.md` pro Copilot a skills `openspec-*`
pod `.claude/skills/` a ve sdíleném stromu `.agents/skills/`). Dodržujte schvalování „plan-first“ a přechody režimů
explore → plan → implement podle pravidla `aiscr-planning-core`.

---

## AI agenti

Větve generované AI agenty:

```markdown
agents/{agent_name}/<topic>
```

se větví od `test` a mergují do `test` **výhradně po lidském review**.

Agenti **nesmějí** cílit PR do `main`.

Podrobnosti o chování agentů viz `AGENTS.md`.

Technický dluh a auditní výstupy jsou evidovány v `.agents/`.

### Jak spustit review session

Otevřete nový kontext AI agenta a jako první zprávu vložte:

```text
Run the aiscr-review-codebase workflow (mode: full or update) and continue the review.
```

Agent si načte `AGENTS.md`, stav z `.agents/config/review_cache.json` a zahájí
další čekající task podle kanonického workflow `aiscr-review-codebase` (dodaného jako skill v `.claude/skills/` a ve sdíleném stromu `.agents/skills/`).

---

### Postup pro maintainera při review agentní větve

1. Zkontrolujte `.agents/reports/review_reports/<task_id>.md`.
2. Ověřte `.agents/reports/bugs.md`.
3. Zkontrolujte `.agents/reports/refactoring_backlog.md`.
4. Schvalte nebo zamítněte PR.

---

## Správa dokumentace repozitáře

Každý dokumentační soubor má jednu cílovou skupinu a jednu zodpovědnost.
Pravidla se neopakují — místo toho se používají křížové odkazy.

| Soubor | Cílová skupina | Zodpovědnost |
| --- | --- | --- |
| `README.md` / `README_en.md` | GitHub návštěvníci | Přehled projektu, quick start |
| `CONTRIBUTING.md` | Vývojáři (lidé i agenti) | Konvence kódu, větve, PR, testování |
| `CLAUDE.md` | Claude Code | Prostředí, příkazy, rychlá reference |
| `AGENTS.md` | AI agenti (obecně) | Governance, chování, scope |
| `aiscr-review-codebase` workflow (skill surfaces) | Review agent sessions | Operační postup review tasků |
| `.agents/config/review_config.toml` | Review agent runtime | Konfigurační hodnoty |

Pravidla:

1. **Neopakujte pravidla** — pokud je pravidlo definováno v `CONTRIBUTING.md`,
   ostatní soubory na něj odkazují místo kopírování.
2. **Kanonický zdroj** — pro každý typ informace existuje právě jeden
   kanonický soubor (viz tabulka výše).
3. **README soubory** jsou záměrně samostatné (self-contained) pro GitHub
   návštěvníky. Duplikace tech stacku a základního přehledu je přijatelná.
4. **Při změně pravidla** aktualizujte kanonický zdroj a ověřte, že
   odkazující soubory stále správně odkazují.
5. **README.md a README_en.md** musí být udržovány synchronně — jsou
   překlady téhož obsahu.

---

## Kontakt

- **Issues:** <https://github.com/ARUP-CAS/aiscr-webamcr/issues>
- **Dokumentace:** <https://aiscr-webamcr.readthedocs.io/cs/stable/>
- **Archeologický ústav AV ČR, Praha:** <amcr@arup.cas.cz>
