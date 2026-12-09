# AEGIS NEXUS frontend 0.12.1-working — financial data in the Workspace panel (FIN-1.0, follow-up)

Status: **prepared, not deployed.** Installing it needs a separate Project Lead Approval.
No release tag is created by this change. The worker stays off; C2/C3/C4, V14.6c and moving the
ML block are not part of it.

## Read first: four limits of this release

1. **The backend with the contract 0.23.0-working must be installed BEFORE this frontend**
   (`install_backend_0_23_0.sh`, then `install_frontend_0_12_1.sh`). The financial screens call the
   endpoints that exist only in contract `0.23.0-working` (the contract is **not changed** by this release:
   frontend `0.12.0-working` was already built against it). On a backend that still serves
   `0.22.0-working` the installer **refuses** with «install the backend first (run
   `install_backend_0_23_0.sh`, then this installer)». The order is not optional.
2. **Synthetic data, amounts in tenge (₸), a demonstration calculation.** The screens show loss by
   business service, ALE and ROSI of the controls for the synthetic demo model only. The numbers are not a
   forecast for a real organisation. The Kazakh translation of the new texts
   (`frontend/src/i18n/messages/fin.ts`) was **not reviewed by a native speaker**.
3. **The built-in backend UI is still NOT changed by this release.** `/ui` (`backend/src/aegis_nexus/web`)
   is part of the **API image**; `install_frontend_0_12_1.sh` builds and recreates the frontend
   container only, it never builds, recreates or touches the API.
4. **Re-run the financial demo script after installing.** The demo financial parameters changed in
   the repository (PR #14: `examples/fin/demo_financials.json`, `scripts/fin_demo_parameters.py`; the
   script now launches a Monte Carlo pair and compares the measures on it). They are **not part of the
   frontend image** and this installer does not run them. The financial parameters changed, so a run made
   with the old parameters has a different key: after the installation run the demo script again
   (`docs/fin/DEMO.md`, `docs/fin/DEMO_PARAMETERS.md`, with its own approval) to get new runs and a new
   pair; the financial blocks of the Workspace panel show the old runs as before, with the old numbers.

## Read first: the backend with contract 0.23.0 must be installed BEFORE this frontend (`install_backend_0_23_0.sh`)

This frontend is built against the OpenAPI contract **`0.23.0-working`**
(`frontend/contract/openapi-0.23.0-working.json`, generated types, `frontend/src/api/contractVersion.ts`),
**unchanged in this release** (frontend `0.12.0-working` was already built against `0.23.0-working`; it was
`0.22.0-working` before 0.12.0): the contract has the financial module (loss and ALE / ROSI calculation, financial
parameters, control costs). No backend change is part of this release.

- The version label **does not show it**: `/api/v1/version` (`app_version`) is still
  `0.16.2-working`; only the OpenAPI `info.version` moved. So the installer does not trust the label:
  `--preflight` reads `/api/openapi.json` **inside the `aegis-api` container**, requires
  `info.version == 0.23.0-working` and its canonical sha256 (OpenAPI digest) to equal that of
  `frontend/contract/openapi-0.23.0-working.json` in the release, and **refuses to install** otherwise
  («published OpenAPI is … ; frontend 0.12.1 is built against 0.23.0-working: install the backend first
  (run `install_backend_0_23_0.sh`, then this installer)»). On a backend that still serves `0.22.0-working`
  (`install_backend_0_22_0.sh`, `README_RELEASE_BACKEND_0_22_0.md`) the installer therefore stops and changes nothing.
- Order: **1.** `install_backend_0_23_0.sh` (backend, its own README and approval), **2.**
  `install_frontend_0_12_1.sh`. Frontend `0.12.0-working` keeps working on the backend it already runs on.
- This installer never builds, recreates or touches the API, postgres or the database.
- The required migrations check of this installer is a lower bound (`0001`–`0014` registered);
  a backend with `0015`–`0017` passes it. The migration registry is only read, before and after.

## What changes

Frontend `0.12.0-working` → `0.12.1-working` (`frontend/package.json`, `frontend/package-lock.json`,
the image tag `aegis-nexus-frontend:0.12.1-working` in `compose.backend.yaml`). Content
(see `frontend/CHANGELOG.md`):

- Financial data (FIN-1.0) in the Workspace panel, amounts in tenge (₸), synthetic data (PR #15, PR #16;
  `frontend/src/components/WorkspaceEconomics.tsx`, `WorkspaceServiceFinancials.tsx`, `RiskMoneyCard.tsx`,
  `FinancialPanel.tsx`, `frontend/src/lib/explanation.ts`):
  - the run page of the Workspace has the block «Финансовые последствия» (Financial impact / Қаржылық салдар):
    the loss by business service of the run, the same data as the tab «Финансы» of the console;
  - the same page shows «Экономика мер» for the paired run (the same scenario, parameter set, seed and number of
    iterations, one run without controls and one with controls), found automatically: ALE, ROSI and the
    payback period, with the choice of the event frequency; without a pair, without the right to compare runs or
    with an incomplete search an explanation is shown instead of numbers;
  - the infrastructure page of the Workspace shows the financial parameters of the business services
    (read-only; the values are edited in the technical console: «Изменить в консоли»);
  - the overview shows the money view of risks («Денежная оценка рисков»: the sum of ALE of the assessed risks and the
    risk with the highest ALE, with a note that the sum is indicative);
  - the financial facts are readable in the AI explanation fact list (loss per event, quantiles, loss by service,
    downtime, RTO breach).
- Workspace polish (PR #19; `components/FlushLink.tsx` and the pages of the Workspace):
  - instant route switch: the links of the Workspace (`FlushLink`) switch the page at once, with a loading line
    («Загрузка страницы…») instead of a frozen screen;
  - the launch wizard preselects the model, scenario and parameters, has a sticky navigation and a new kind
    «Оба запуска — для сравнения» (the pair without controls / with controls in one go: «Запустить оба расчёта»);
  - the run page starts with a money-first summary («Ожидаемый ущерб от сценария», the typical and the unfavourable
    repeat), a breadcrumb «Запуски», hides the AI explanation card when it is disabled and the empty outcome-spread tiles,
    and shows one heading «Экономика мер»;
  - the overview shows «Критических и высоких: до мер → после мер» and the latest run per scenario (repeated runs are
    collapsed, with a link to all runs);
  - the infrastructure map takes the full width and its rows wrap.
- Table fixes: the loss components of the finance service table are stacked in one cell; the risk register fits
  1280 px without horizontal scroll (the category is under the title, the scores before / after the controls in one
  cell); the ML tables of datasets and models and the risk register use a compact table class
  (`DataTable` got `tableClassName` and a column `className`).
- Wording: the «Нет в API» labels no longer carry the contract version, «paired» is «парное / жұптық» in RU / KK,
  the label of the series «Impact» in the comparison chart is translated, the warning about incomplete financial
  parameters says that some parameters are missing (not whole services), two unused keys of the simulation dictionary
  were removed. Texts: `frontend/src/i18n/messages/fin.ts`, `sim.ts`, `common.ts`. The Kazakh text was not reviewed by
  a native speaker.
- Unchanged from 0.12.0: the FIN-1.0 screens of the console, the demo data in EN / KK (PR #114), translated server
  error messages (PR #112), the RU / EN / KK interface and the language switch (`localStorage['aegis.lang']`, Russian by
  default). The release markers of 0.6.1–0.12.0 still hold. The rules for the dictionaries are in `docs/i18n.md`.
- Not part of the frontend image: the demo data of the repository changed (PR #14: `examples/fin/demo_financials.json`,
  `scripts/fin_demo_parameters.py`; PR #18: the demo script also creates the risk owners and a critical risk assessment
  DEMO-R04, `risk_story`). Re-run the demo script after the installation (see the fourth limit above).

Unchanged: API image and container (`aegis-nexus-api:0.16.2-working`), the built-in backend UI
(`/ui`), the database and migrations `0001`–`0014` (nothing is written), the OpenAPI contract
(`0.23.0-working`), backend permissions, nginx configuration and security headers, container
hardening, the edge, the worker (flag false or absent, `aegis_worker` NOLOGIN, no `aegis-ml-worker`).
The published installers `install_frontend_0_6_0.sh` … `install_frontend_0_12_0.sh` and their READMEs
are unchanged.

## Layouts: LAN and HTTPS edge (`https://aegis.lan`)

The stand is served through the edge proxy (`compose.cloud.yaml` overlay, see
`docs/deploy-lan-https.md`): `api` and `frontend` publish **no** ports, only `aegis-edge` listens on
80/443. The installer detects the layout by the presence of the `aegis-edge` container:

| | LAN layout (no edge) | HTTPS edge layout |
|---|---|---|
| compose files | `compose.yaml` + `compose.backend.yaml` | the same + `compose.cloud.yaml` (appended automatically, so the recreated frontend does not get its published port back) |
| API version, OpenAPI | `docker exec aegis-api python …` (inside the container, no port needed) | the same |
| frontend routes, headers, bundle, API via the frontend proxy | `http://${AEGIS_FRONTEND_BIND}` (default `192.168.1.192:8080`) | `http://<frontend container IP>:8080` on the internal Docker network (read with `docker inspect`) |
| through the edge | not applicable | `https://<AEGIS_PUBLIC_HOSTNAME>/` and `/api/v1/version` via `curl -k --resolve host:443:<AEGIS_EDGE_BIND_IPV4>` (the local CA is not trusted by root's curl, so the certificate is not verified by this check) must serve the new `index.html` and API `0.16.2-working` |

Edge layout preconditions: `AEGIS_PUBLIC_HOSTNAME` set and `AEGIS_EDGE_MODE=https` in `.env`;
`aegis-edge` healthy; its container ID is recorded and must be the same after the installation
(`--no-deps`: the edge is never recreated or stopped; nginx re-resolves the recreated frontend, the
check retries for up to 30 s). If `AEGIS_EDGE_MODE` is not `https` the installer refuses.
Limits: the edge check does not verify the certificate chain, HSTS or the redirect from HTTP; use the
checks of `docs/deploy-lan-https.md` for those.

## Installation (after a Project Lead Approval)

Baseline: the frontend `0.12.0-working` release (merge commit `6664987`, the backend already on contract `0.23.0-working`, API
`0.16.2-working`, migrations `0001`–`0014`, worker disabled), as it runs on the server **plus whatever the
later rollouts committed on the server's checkout** (the stand may be on a later `main` commit than `6664987`). The installer
does not trust any constant: it requires the server HEAD to equal `AEGIS_BASELINE_COMMIT` (detached,
clean worktree), the baseline to be on the reviewed line `origin/main`, and the release to be merged
into `origin/main` and to descend from the baseline. Both values must be full 40-character SHAs. The
running frontend must be `aegis-nexus-frontend:0.12.0-working` (or `0.12.1-working` on a re-run).

Release: the merge commit of the approved 0.12.1 PR on `main` (`<RELEASE_SHA>` below).

```bash
cd /opt/aegis-nexus
sudo git fetch --prune origin
RELEASE=<RELEASE_SHA>                   # full merge commit SHA of the approved 0.12.1 PR on main
BASELINE=$(git rev-parse HEAD)          # the commit the stand runs now (detached, clean)
sudo sh -c "git show $RELEASE:install_frontend_0_12_1.sh > /root/install_frontend_0_12_1.sh"
sudo chmod 0700 /root/install_frontend_0_12_1.sh
sudo sha256sum /root/install_frontend_0_12_1.sh
git show $RELEASE:install_frontend_0_12_1.sh | sha256sum      # must match the line above

# 1. read-only checks
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_12_1.sh --preflight
# 2. read-only checks + the exact plan
sudo AEGIS_RELEASE_COMMIT="$RELEASE" AEGIS_BASELINE_COMMIT="$BASELINE" bash /root/install_frontend_0_12_1.sh --dry-run
# 3. installation, independent of the SSH session; the log is created by root with umask 077 (mode 0600)
sudo sh -c "umask 077; AEGIS_RELEASE_COMMIT='$RELEASE' AEGIS_BASELINE_COMMIT='$BASELINE' \
  nohup setsid bash /root/install_frontend_0_12_1.sh > /root/install_frontend_0_12_1.log 2>&1 < /dev/null & \
  echo \$! > /root/install_frontend_0_12_1.pid"
sudo tail -f /root/install_frontend_0_12_1.log    # INSTALLATION COMPLETE or ERROR (Ctrl+C stops only tail)
```

Do not start a second instance (the installer holds a lock) and do not intervene on an error:
the installer rolls back by itself. The image build downloads npm packages (cached by BuildKit);
on the slow server link it can take a while. A re-run on an installed `0.12.1-working` is safe.
**If `--preflight` stops on the OpenAPI check, do not work around it: the backend is not the one this
frontend needs (see the first sections).**

### Preconditions (read-only, `--preflight`)

Root; required tools (`git docker curl sha256sum awk flock python3 cmp df`); the installer lock;
full SHAs; release present and merged into `origin/main`; release descends from the baseline;
server HEAD equals the baseline, is detached and the worktree is clean; baseline on `origin/main`;
the installer is byte-identical to the release blob; the release tree contains the Dockerfile,
nginx config, package files, the OpenAPI contract, the Workspace pages of Stage 2, 3 and
Infrastructure, `components/InfrastructureView.tsx`, `lib/launchDraftStorage.ts`,
`lib/executionSemantics.ts`, the i18n files `i18n/core.ts`, `i18n/messages/index.ts` and
`components/LangSwitch.tsx`, the server-message files `i18n/messages/problems.ts`,
`i18n/problemCatalog.json` and `api/problem.ts`, the demo data dictionary `i18n/demoData.ts`, the FIN-1.0 files (`i18n/messages/fin.ts`, `lib/finance.ts`,
`components/FinancialPanel.tsx`, `FinancialParams.tsx`, `ComparisonEconomics.tsx`, `RiskFinancialBlock.tsx`,
`pages/ControlsPage.tsx`), the Workspace finance files (`components/WorkspaceEconomics.tsx`,
`WorkspaceServiceFinancials.tsx`, `RiskMoneyCard.tsx`), the compose files (including `compose.cloud.yaml`) and this README;
`frontend/package.json` in the release is `0.12.1-working`; `compose.backend.yaml` in the release pins
`aegis-nexus-api:0.16.2-working` and `aegis-nexus-frontend:0.12.1-working`; `.env` present with the
worker flag false or absent; the layout line (`layout: LAN …` or `layout: HTTPS edge …`);
`aegis-postgres`, `aegis-api` and `aegis-frontend` (and `aegis-edge` on the edge layout) healthy;
API `0.16.2-working` (version via `docker exec`, image from the container); the published OpenAPI is
`0.23.0-working` and its canonical sha256 (OpenAPI digest) equals the digest of
`frontend/contract/openapi-0.23.0-working.json` in the release; running frontend `0.12.0-working` (or
`0.12.1-working` on a re-run) and its tag points at the running image; migrations 0001–0014 registered;
`aegis_worker` NOLOGIN without sessions; no `aegis-ml-worker` container; at least 5 GiB free for
backups and Docker.

### Expected dry-run plan

```
DRY RUN: backup: docker tag sha256:<running frontend image id> aegis-nexus-frontend:rollback-pre-0-12-1-<stamp>
DRY RUN: backup: git archive <baseline> -> /var/backups/aegis-nexus/releases/pre_frontend_0_12_1_<stamp>_<baseline12>.tar.gz (mode 0600, sha256 printed)
DRY RUN: backup: no database backup (the database is not written by this release; only SELECT statements are sent)
DRY RUN: checkout: git checkout --force --detach <RELEASE_SHA>
DRY RUN: build: docker compose -f compose.yaml -f compose.backend.yaml [-f compose.cloud.yaml] build --pull frontend -> aegis-nexus-frontend:0.12.1-working (unit tests + production build inside the image; API aegis-nexus-api:0.16.2-working kept)
DRY RUN: deploy: docker compose -f compose.yaml -f compose.backend.yaml [-f compose.cloud.yaml] up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)
DRY RUN: runtime checks: API container, version 0.16.2-working and OpenAPI <digest> unchanged; postgres not recreated; SPA routes … -> index.html with security headers; bundle markers …; 0.6.1 markers …; 0.7.0 markers …; 0.8.0 markers …; 0.9.0 markers …; 0.10.0 markers Потенциально затрагиваемых активов Целевое RTO не рассчитывается; 0.11.0 markers aegis.lang Қазақша English Язык интерфейса Interface language Интерфейс тілі; 0.11.1 markers Текст сервера Сервер мәтіні Не удалось войти Кіру мүмкін болмады Обязательное поле Міндетті өріс; 0.11.2 markers Төлем сервисі Data centre power failure halts most of the environment ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады; 0.12.0 markers Ущерб по бизнес-сервисам Экономика мер Штраф за нарушение RTO Loss by business service Economics of security controls Бизнес-сервистер бойынша шығын Шаралар экономикасы; 0.12.1 markers Финансовые последствия Денежная оценка рисков Составляющие ущерба Financial impact Money view of risks Қаржылық салдар Тәуекелдердің ақшалай бағасы Оба запуска — для сравнения Both runs — for comparison Екі іске қосу — салыстыру үшін Запустить оба расчёта Ожидаемый ущерб от сценария Expected damage from the scenario Сценарийден күтілетін залал Критических и высоких: до мер Critical and high: before controls Күрделі және жоғары: шараларға дейін; absent: Обновите frontend уровень риска высокий. При отказе пострадают ; API via proxy; container hardening; no aegis-ml-worker, aegis_worker NOLOGIN; migration registry unchanged
DRY RUN: keep: aegis-nexus-frontend:0.12.0-working is not rebuilt or retagged (the build writes aegis-nexus-frontend:0.12.1-working only; aegis-nexus-frontend:0.12.0-working -> sha256:<id>)
DRY RUN: rollback on failure: baseline checkout, frontend image tag aegis-nexus-frontend:0.12.0-working, frontend container; API, postgres and worker untouched
```

(`[-f compose.cloud.yaml]` appears on the edge layout only.)

### Backup and rollback artifacts

- `aegis-nexus-frontend:rollback-pre-0-12-1-<stamp>` — a second name for the image that actually
  ran before the installation (taken from the running container, not from a tag; the prechecks
  require the `0.12.0-working` tag to point at that same image);
- `/var/backups/aegis-nexus/releases/pre_frontend_0_12_1_<stamp>_<baseline12>.tar.gz` — `git
  archive` of the baseline, mode 0600, its sha256 is printed in the log;
- no database backup: the installer sends only `SELECT` statements to the database (pre- and
  post-checks) and never writes to it.

The build writes only `aegis-nexus-frontend:0.12.1-working`; `0.12.0-working` is neither rebuilt
nor moved (checked after the build and after the deploy). A re-run creates a new time-stamped
rollback tag and does not touch earlier ones.

### Sequence and runtime checks

prechecks → backups → checkout → build **frontend only** (the Dockerfile runs the frontend unit
tests and the production build) → recreate **frontend only** → runtime checks:

- HEAD is the release commit, detached, clean worktree;
- `aegis-frontend` runs `aegis-nexus-frontend:0.12.1-working` and is healthy;
- API container not recreated (same ID), healthy, `0.16.2-working`, OpenAPI digest unchanged;
  postgres container not recreated and healthy; on the edge layout the edge container not recreated and
  healthy; `0.12.0-working` still points at the same image;
- the 17 SPA routes (`/`, `/workspace`, `/workspace/infrastructure`, `/workspace/simulations/new`,
  `/workspace/simulations/test-run-id`, `/workspace/risks`, `/workspace/risks/test-risk-id`
  (dynamic IDs: only the SPA is checked), `/console`, `/console/infrastructure/models`,
  `/console/simulation`, `/console/simulation/runs`, `/console/risks`, `/console/settings` and the old
  `/infrastructure`, `/simulation/compare`, `/risks`, `/settings`) answer HTTP 200 with `index.html` and
  exactly one set of security headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
  Permissions-Policy), no nginx version;
- API via the frontend proxy: `0.16.2-working`, the same headers, `Cache-Control: no-store`;
- the JS bundle contains the markers of all earlier releases (0.6.1 health labels, 0.7.0 Stage 2,
  0.8.0 Stage 3, 0.9.0: `/workspace/infrastructure`, «Цифровая модель и связи»,
  «Открыть цифровую модель», «Паспорт актива», «Загрузить инфраструктуру», «Название актива недоступно»,
  `recovering:"восстанавливается"`, `degraded:"работает с ограничениями"`, 0.10.0:
  «Потенциально затрагиваемых активов», «Целевое RTO», «не рассчитывается»; 0.11.0: the storage key
  `aegis.lang`, the language names «Қазақша» and «English», and the accessible names of the switch
  «Язык интерфейса», «Interface language» and «Интерфейс тілі» (one per dictionary, so all three
  dictionaries are in the bundle)) and the 0.11.1 markers of the translated server messages: the label
  «Текст сервера» (and its Kazakh «Сервер мәтіні»), the title of `auth.invalid_credentials`
  «Не удалось войти» / «Кіру мүмкін болмады» and the field error «Обязательное поле» / «Міндетті өріс»
  (Russian and Kazakh dictionaries of `problems.ts` and `common.ts` are in the bundle), the 0.11.2 markers
  of the demo data dictionary: the Kazakh name of the asset «Платёжный сервис», «Төлем сервисі», and the
  English and Kazakh text of the scenario «Отказ электропитания ЦОД останавливает большую часть контура»:
  «Data centre power failure halts most of the environment» and «ДОД электр қоректенуінің істен шығуы
  контурдың көп бөлігін тоқтатады» (`demoData.ts` is in the bundle) and the 0.12.0 markers of the FIN-1.0
  dictionary (`fin.ts`, the three dictionaries are in the bundle): «Ущерб по бизнес-сервисам», «Экономика мер»,
  «Штраф за нарушение RTO», «Loss by business service», «Economics of security controls»,
  «Бизнес-сервистер бойынша шығын» and «Шаралар экономикасы», and the 0.12.1 markers of the same dictionary: «Финансовые последствия»,
  «Денежная оценка рисков», «Составляющие ущерба», «Financial impact», «Money view of risks», «Қаржылық салдар» and
  «Тәуекелдердің ақшалай бағасы», and, from the workspace polish (PR #19), «Оба запуска — для сравнения»,
  «Both runs — for comparison», «Екі іске қосу — салыстыру үшін», «Запустить оба расчёта», «Ожидаемый ущерб от сценария»,
  «Expected damage from the scenario», «Сценарийден күтілетін залал», «Критических и высоких: до мер»,
  «Critical and high: before controls» and «Күрделі және жоғары: шараларға дейін» (`sim.ts`). The stale strings «Обновите frontend», «уровень риска высокий.»
  (hard-coded pre-fix text; the real text «уровень риска критический» is assembled from a template and
  a label) and «При отказе пострадают » (the 0.9.0 map text reworded by the audit) must be absent.
  Since 0.11.0 the Russian text lives in the dictionaries and is still in the bundle as string
  literals, so the earlier markers keep working. `\uXXXX` escapes and quote styles are normalised; the
  same lists are checked against the real production bundle in CI
  (`frontend/e2e/release-bundle.spec.ts`);
- on the edge layout: `https://<AEGIS_PUBLIC_HOSTNAME>/` serves the same `index.html` and the API
  version through the edge is `0.16.2-working`;
- `aegis-frontend` hardening: non-root user, read-only root filesystem, `no-new-privileges`, all
  capabilities dropped, not privileged, memory limit;
- no `aegis-ml-worker`, `aegis_worker` NOLOGIN; the migration registry is unchanged.

### Checks after the installation (shell)

```bash
cd /opt/aegis-nexus
git rev-parse HEAD; git status --porcelain                       # <RELEASE_SHA>; empty
sudo docker inspect aegis-frontend --format '{{.Config.Image}}'  # aegis-nexus-frontend:0.12.1-working
sudo docker inspect aegis-api --format '{{.Id}} {{.Config.Image}} {{.State.StartedAt}}'       # unchanged
sudo docker inspect aegis-postgres --format '{{.Id}} {{.State.StartedAt}}'                     # unchanged
sudo docker inspect aegis-edge --format '{{.Id}} {{.State.StartedAt}}'                         # unchanged (edge layout)
sudo docker exec aegis-api python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version"))["version"], json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json"))["info"]["version"])'
                                                                  # 0.16.2-working 0.23.0-working
curl -fsS --ssl-no-revoke https://aegis.lan/api/v1/health/ready  # {"status":"ready","database":"available"} (edge layout)
sudo docker image ls aegis-nexus-frontend                        # 0.12.0-working, 0.12.1-working, rollback-pre-0-12-1-<stamp>
sudo docker ps -a --filter name=aegis-ml-worker                  # empty
```

LAN layout: `curl -fsS http://192.168.1.192:8000/api/v1/health/ready` instead of the edge URL.

### Manual browser acceptance (https://aegis.lan/ on the edge layout, http://192.168.1.192:8080/ on the LAN layout; hard reload Ctrl+F5)

**Do not create test data (runs, risks, assessments, measures) and do not upload datasets without a
separate Project Lead Approval.** Everything below is checked on existing data.

1. Finance in the Workspace (on an existing finished run, no new run is created): the run page of the
   Workspace has the block «Финансы» of the result («Финансовые последствия» / Financial impact / Қаржылық салдар)
   with the loss by business service, the amounts are in tenge (₸) and marked as synthetic data; a run made before
   the financial module shows the notice that there is no financial data. The loss components in the service
   table are stacked, the table does not scroll sideways at 1280 px.
2. Control economics: the run comparison and the Workspace run page (when the run has a pair without / with
   controls) show «Экономика мер» (Economics of security controls / Шаралар экономикасы) with ALE before / after,
   ROSI and the payback period; without a pair the explanation is shown instead of numbers. The cost of controls
   is edited on the controls page. The infrastructure page of the Workspace shows the financial parameters of the
   services read-only; the overview shows «Денежная оценка рисков» (Money view of risks / Тәуекелдердің ақшалай
   бағасы); the risk register fits 1280 px. Demo data in English and Kazakh (0.11.2) is still translated: switch the
   language to EN and then to KK. After the demo script is run again (see the fourth limit) the numbers follow the new
   financial parameters.
3. The switch **RU / EN / KK** is still on the login screen and in the top bar of `/workspace`; the
   default is Russian (a fresh browser profile or `localStorage.removeItem('aegis.lang')`); after a
   reload the choice is kept; `localStorage.getItem('aegis.lang')` is `ru`, `en` or `kk`.
4. Switching the language does not log out and does not change any data or numbers.
5. Russian is unchanged from 0.12.0: the infrastructure page and the map text «Потенциально
   затрагиваемых активов: N», «Целевое RTO», «не рассчитывается», the risk card «…уровень риска
   критический.», the label «Открыть в Технической консоли».
6. Kazakh: pages open and no raw dictionary keys (`section.key`) are shown; remember that the Kazakh
   text was **not reviewed by a native speaker**; report wording problems, they are not release blockers.
   Server error messages (a wrong password on the login screen) are still translated, the original text is
   under «Текст сервера» / «Server message» / «Сервер мәтіні» (0.11.1).
7. The built-in backend UI `/ui` looks as before (it is in the API image).
8. Mobile 390 px and 320 px: the financial tables and the language switch fit on the screen or scroll
   inside their own block, no horizontal scroll of the page.

## Rollback

1. Automatic on any installer failure: baseline checkout, frontend image tag and frontend
   container (with the same compose file set, the edge overlay included). The API, postgres, the edge,
   the database and the worker are never touched.
2. Manual back to `0.12.0-working` (the `0.12.0-working` tag stays on the installed image; the
   rollback tag is a second name; the source archive is in `/var/backups/aegis-nexus/releases/`):
   ```bash
   cd /opt/aegis-nexus
   sudo git checkout --force --detach <BASELINE>      # the commit printed as "Baseline commit" in the install log
   # only if the 0.12.0-working tag was removed or moved:
   sudo docker tag aegis-nexus-frontend:rollback-pre-0-12-1-<stamp> aegis-nexus-frontend:0.12.0-working
   sudo docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml up -d --no-build --force-recreate --no-deps frontend
   sudo docker inspect aegis-frontend --format '{{.Config.Image}}'   # aegis-nexus-frontend:0.12.0-working
   ```
   (LAN layout: drop `-f compose.cloud.yaml`.) Frontend 0.12.0 was built against the same contract
   `0.23.0-working`; the financial data of the Workspace panel disappears, the FIN-1.0 screens of the console, the demo
   data in EN / KK, the translated server messages, the language switch and the RU / EN / KK interface stay. Rolling the **backend** back is not part of
   this release (see the README of the backend release).

## Not changed

API, the built-in backend UI (`/ui`, `backend/src/aegis_nexus/web`, `i18n.js`: they are in the API
image), database, migrations, the OpenAPI contract, backend permissions, `aegis_backup.sh`, nginx
configuration, the edge, worker and its activation scripts, `install_frontend_0_6_0.sh` …
`install_frontend_0_12_0.sh` and their READMEs, release tags.
