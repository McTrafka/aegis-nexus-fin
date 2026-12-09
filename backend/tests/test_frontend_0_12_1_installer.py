"""Frontend 0.12.1-working release: install_frontend_0_12_1.sh (frontend 0.12.0 -> 0.12.1, API contract 0.23.0).

Static checks, real --preflight/--dry-run runs and full installation runs (success, safe re-run,
automatic rollback after a failed build or deploy, a wrong running image, a moved 0.12.0-working
tag, missing 0.12.1 markers, stale strings and failed runtime checks) against a throw-away Git
repository with the docker/curl/id/df test doubles (tests/fixtures/v14_6b_stubs). A thin wrapper in
front of the docker and curl doubles serves what the installer reads: image IDs behind tags, image
user, container hardening, the image of aegis-frontend before/after the deploy, the frontend address,
the python snippets run inside the aegis-api container (API version, OpenAPI), index.html, headers
and bundle, and both layouts (LAN with a published port, HTTPS edge with the compose.cloud.yaml overlay).

The 0.12.1 frontend needs the OpenAPI contract 0.23.0-working while /api/v1/version still says
0.16.2-working: the installer must refuse an API that publishes another contract.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

import test_v14_6b_installer as c1

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_frontend_0_12_1.sh"
README = ROOT / "README_RELEASE_FRONTEND_0_12_1.md"
CONTRACT = "frontend/contract/openapi-0.23.0-working.json"
STAGE3_FILES = ("frontend/src/pages/WorkspaceRisksPage.tsx", "frontend/src/pages/WorkspaceRiskPage.tsx",
                "frontend/src/lib/riskCard.ts")
STAGE4_FILES = ("frontend/src/pages/WorkspaceInfrastructurePage.tsx", "frontend/src/lib/infrastructureView.ts",
                "frontend/src/lib/runOutcome.ts")
STAGE5_FILES = ("frontend/src/components/InfrastructureView.tsx", "frontend/src/lib/launchDraftStorage.ts",
                "frontend/src/lib/executionSemantics.ts")
STAGE6_FILES = ("frontend/src/i18n/core.ts", "frontend/src/i18n/messages/index.ts", "frontend/src/components/LangSwitch.tsx")
STAGE7_FILES = ("frontend/src/i18n/messages/problems.ts", "frontend/src/i18n/problemCatalog.json", "frontend/src/api/problem.ts")
STAGE8_FILES = ("frontend/src/i18n/demoData.ts",)
STAGE9_FILES = ("frontend/src/i18n/messages/fin.ts", "frontend/src/lib/finance.ts", "frontend/src/components/FinancialPanel.tsx",
                "frontend/src/components/FinancialParams.tsx", "frontend/src/components/ComparisonEconomics.tsx",
                "frontend/src/components/RiskFinancialBlock.tsx", "frontend/src/pages/ControlsPage.tsx")
STAGE10_FILES = ("frontend/src/components/WorkspaceEconomics.tsx", "frontend/src/components/WorkspaceServiceFinancials.tsx",
                 "frontend/src/components/RiskMoneyCard.tsx", "frontend/src/components/FlushLink.tsx")
RELEASE_FILES = [
    "install_frontend_0_12_1.sh", "README_RELEASE_FRONTEND_0_12_1.md", "compose.yaml", "compose.backend.yaml",
    "frontend/Dockerfile", "frontend/nginx.conf", "frontend/package.json", "frontend/package-lock.json", CONTRACT,
    "frontend/src/pages/NewSimulationPage.tsx", "frontend/src/pages/SimulationRunPage.tsx", *STAGE3_FILES, *STAGE4_FILES, *STAGE5_FILES,
    *STAGE6_FILES, *STAGE7_FILES, *STAGE8_FILES, *STAGE9_FILES, *STAGE10_FILES, "compose.cloud.yaml",
]
REGISTERED = [*c1.REGISTERED, "0012", "0013", "0014"]
BASELINE_0_8_0 = "0bb4bc9f9e51a506084f7061fb83ab67ad3dae29"
BASELINE_0_9_0 = "474cab7956dec2f7d9d62647ba767c33aaa2bb82"  # the 0.9.0 release commit
BASELINE_0_10_0 = "3f87d2f1f46a57acfced338f7f8583c7d6a71653"  # the 0.10.0 release commit
BASELINE_0_11_0 = "4cb900ce330c5d4f7fa102a886690262879e7add"  # the 0.11.0 release (merge of PR #111)
BASELINE_0_11_1 = "f4d659b232c75fafa369d952ccdde32f7b74689c"  # the 0.11.1 release (merge of PR #113)
BASELINE_0_11_2 = "0aa1a5ac1b8c43d3451d29d71d8dc744ad7f0fea"  # the 0.11.2 release commit
INSTALLED_BASELINE = "66649877bcdfac5f01793789d5a3fff6013c6ba7"  # the 0.12.0 release (merge of PR #12); the stand runs it
API_IMAGE = "aegis-nexus-api:0.16.2-working"
OLD_FRONTEND = "aegis-nexus-frontend:0.12.0-working"
NEW_FRONTEND = "aegis-nexus-frontend:0.12.1-working"
RUNNING_ID = "sha256:" + "0" * 64
MOVED_ID = "sha256:" + "1" * 64
OPENAPI = json.loads((ROOT / CONTRACT).read_text(encoding="utf-8"))

# Published installers and READMEs are immutable: sha256 of the published files
# (0.6.0 at 45a3502e, 0.6.1 at 61ad353d, 0.7.0 at 7e0f7155, 0.8.0 at 0bb4bc9f, 0.9.0 at 474cab7, 0.10.0 at 3f87d2f, 0.11.0 at 4cb900c, 0.11.1 at f4d659b, 0.11.2 at 0aa1a5a, 0.12.0 at 6664987).
PUBLISHED = {
    "install_frontend_0_6_0.sh": ("45a3502e4c4fe0e91eae6bc14bd294a715ed4145", "cf6a9be168fb01a25b3cd31b0e48f81f166771f1eef530779c057fc9d006ece5"),
    "README_RELEASE_FRONTEND_0_6_0.md": ("45a3502e4c4fe0e91eae6bc14bd294a715ed4145", "22d40899ed9b22eb3303169d224ddb5000a57463ddf52413871d5e061ac4ee4f"),
    "install_frontend_0_6_1.sh": ("61ad353d71ca1078b703d69c163c31f15c219df3", "220f7b427c23865d8ebbf10056934a72b0ac76d883e5c4c3fd7dc758c3af4547"),
    "README_RELEASE_FRONTEND_0_6_1.md": ("61ad353d71ca1078b703d69c163c31f15c219df3", "8b70506ca17f5ad972f81948a5ae0cd857046f6e9e7fd3d9e4eb8a117809edc9"),
    "install_frontend_0_7_0.sh": ("7e0f7155a9ac1f187466d5be0282f44fbb7e92c2", "cceed727a67a1205cb761e3818e0b04f4af944ab0e397acda5321882d4d9ea79"),
    "README_RELEASE_FRONTEND_0_7_0.md": ("7e0f7155a9ac1f187466d5be0282f44fbb7e92c2", "9e3f61fb25c5fb21eb136145dda4a86355e09afe1fe3f44bc434622b88d08d6a"),
    "install_frontend_0_8_0.sh": (BASELINE_0_8_0, "3934ce1ff945c2be71a4bf4c698a3c311a3982ab592f6878efba43f5711e860a"),
    "README_RELEASE_FRONTEND_0_8_0.md": (BASELINE_0_8_0, "05050625748f57766261607d92b295b97c3fdde0b75f745e10c8ada1a5b8bb6a"),
    "install_frontend_0_9_0.sh": (BASELINE_0_9_0, "3de0c4c0e1fb90f2e8b5c4ca4983d6e2cd8edea6ee721481110ed5445da3793f"),
    "README_RELEASE_FRONTEND_0_9_0.md": (BASELINE_0_9_0, "1980ecd377ab268d5cc69e9e4ebefe049a073209fefc21c989f96953e50ce2fc"),
    "install_frontend_0_10_0.sh": (BASELINE_0_10_0, "2562402c14711ef4a33642223eb1a33a8c4263926df87da00d85025159043285"),
    "README_RELEASE_FRONTEND_0_10_0.md": (BASELINE_0_10_0, "0894218646aae15504ac34beee7383831d6393509f3361f935f240821096f01a"),
    "install_frontend_0_11_0.sh": (BASELINE_0_11_0, "ea9ca74f285213927ebb0ca1a48200ccfe2f93535fb7c455c59f8714dbcae514"),
    "README_RELEASE_FRONTEND_0_11_0.md": (BASELINE_0_11_0, "3fa6c21045b57085d81ce2bd249c3df613db457e8decceaf0b6ee973ba1bdd6b"),
    "install_frontend_0_11_1.sh": (BASELINE_0_11_1, "4bf5225413f698d93eb48640a32bfde0fcdfafb14a9fe36a43a816b39193a07e"),
    "README_RELEASE_FRONTEND_0_11_1.md": (BASELINE_0_11_1, "688cbe0a49d23f59308754960a23afc69d496b2c7eaa1d6b5bfd567fdb6c70ad"),
    "install_frontend_0_11_2.sh": (BASELINE_0_11_2, "3aee7370ba6c9f749736b5f9bd5f752369573471f3fd76b2b1556f65cfff2d53"),
    "README_RELEASE_FRONTEND_0_11_2.md": (BASELINE_0_11_2, "f9d6acb9aac553863f9407d35f9f19de4eb65e346f7ede8e9e4f4cdb476de89a"),
    "install_frontend_0_12_0.sh": (INSTALLED_BASELINE, "563a33c4c7c0d909300f58692d01e7d0ea18dfd1e8ecb4aa06c260c8919c4c70"),
    "README_RELEASE_FRONTEND_0_12_0.md": (INSTALLED_BASELINE, "44c3e26d84223055d61c17c5d55a31b006658053908f81da52b08dafc5cdbb16"),
}

# Minified-looking bundles (non-ASCII partly escaped as esbuild may do).
BASE_0_6_1 = (
    'const r=["/workspace","/console/simulation","/console/risks/datasets"],p="/training-eligibility",'
    'q="/preparations";const R="ready",D="available";const S={ok:"\\u0434\\u043e\\u0441\\u0442\\u0443\\u043f'
    '\\u0435\\u043d",warn:"требует внимания",error:"недоступен"};x("Сервер: ",S[t]);'
    'k=[["Контракт API backend",a],["OpenAPI сборки frontend",o]];'
)
STAGE2 = (
    'const W={workspaceNewRun:"/workspace/simulations/new",workspaceRun:"/workspace/simulations/:runId"},'
    'u=e=>`/workspace/simulations/${encodeURIComponent(e)}`;h({title:"\\u041d\\u043e\\u0432\\u044b\\u0439 запуск моделирования"});'
    'c({title:"Краткий вывод"});l("Сопоставимый запуск с мерами защиты");b(["Технические детали ",y]);'
)
STAGE3 = (
    'const V={workspaceRisks:"/workspace/risks",workspaceRisk:"/workspace/risks/:riskId"};'
    'n({id:"risks",label:"\\u0420\\u0438\\u0441\\u043a\\u0438",description:"Оценки и меры реагирования"});'
    'j("span",{children:"Следующее действие"});m({title:"До мер"});m({title:"После мер"});'
    'g({title:"Меры реагирования"});g({title:"Затронутые активы"});'
    'L({"data-testid":"risk-to-console",children:"Открыть в Технической консоли"});'
    'const vu={critical:"критический",high:"высокий"};f=e=>`Назначить меры реагирования: уровень риска ${vu[e]}.`;'
)
STAGE4 = (
    'const I={workspaceInfrastructure:"/workspace/infrastructure"};n({id:"infrastructure",label:"Инфраструктура",'
    'description:"\\u0426\\u0438\\u0444\\u0440\\u043e\\u0432\\u0430\\u044f модель и связи"});b([" Открыть цифровую модель"]);'
    'c({title:"Паспорт актива"});b([" Загрузить инфраструктуру"]);'
    'const Z7="Название актива недоступно",I7={failed:"отказ",recovered:"восстановлен",recovering:"восстанавливается",degraded:"работает с ограничениями"};'
)
STAGE5 = (
    'f=`Потенциально затрагиваемых активов: ${n}. По связям зависимостей`;h({header:"Целевое RTO"});'
    'const N7=e=>typeof e=="number"?`${e} мин`:"\u043d\u0435 рассчитывается";'
)
STAGE6 = (
    'const LK="aegis.lang",LN={ru:"Русский",en:"English",kk:"\\u049a\\u0430\\u0437\\u0430\\u049b\\u0448\\u0430"};'
    'const D1={language:"Язык интерфейса"},D2={language:"Interface language"},D3={language:"Интерфейс тілі"};'
)
STAGE7 = (
    'const E1={errServerText:"\\u0422\\u0435\\u043a\\u0441\\u0442 сервера",feMissing:"Обязательное поле","auth.invalid_credentials":"Не удалось войти"};'
    'const E2={errServerText:"Server message",feMissing:"Required field"};'
    'const E3={errServerText:"Сервер мәтіні",feMissing:"Міндетті өріс","auth.invalid_credentials":"Кіру мүмкін болмады"};'
)
STAGE8 = (
    'const A8=[["Платёжный сервис","Payment service","Төлем сервисі"],'
    '["Отказ электропитания ЦОД останавливает большую часть контура","Data centre power failure halts most of the environment",'
    '"ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады"]];'
)
STAGE9 = (
    'const F1={tabFinance:"\\u0424\\u0438\\u043d\\u0430\\u043d\\u0441\\u044b",servicesTitle:"Ущерб по бизнес-сервисам",econTitle:"Экономика мер",colPenalty:"Штраф за нарушение RTO"};'
    'const F2={tabFinance:"Finance",servicesTitle:"Loss by business service",econTitle:"Economics of security controls"};'
    'const F3={tabFinance:"Қаржы",servicesTitle:"Бизнес-сервистер бойынша шығын",econTitle:"Шаралар экономикасы"};'
)
STAGE10 = (
    'const F4={wsRunFinTitle:"Финансовые последствия",ovMoneyTitle:"Денежная оценка рисков",colBreakdown:"Составляющие ущерба"};'
    'const F5={wsRunFinTitle:"Financial impact",ovMoneyTitle:"Money view of risks"};'
    'const F6={wsRunFinTitle:"Қаржылық салдар",ovMoneyTitle:"Тәуекелдердің ақшалай бағасы"};'
    'const P1={nsKindBoth:"Оба запуска — для сравнения",nsLaunchPair:"Запустить оба расчёта",roSumFinLoss:"Ожидаемый ущерб от сценария: {v}.",'
    'ovKpiBeforeAfter:"Критических и высоких: до мер {before} → после мер {after}"};'
    'const P2={nsKindBoth:"Both runs — for comparison",roSumFinLoss:"Expected damage from the scenario: {v}.",'
    'ovKpiBeforeAfter:"Critical and high: before controls {before} → after controls {after}"};'
    'const P3={nsKindBoth:"Екі іске қосу — салыстыру үшін",roSumFinLoss:"Сценарийден күтілетін залал: {v}.",'
    'ovKpiBeforeAfter:"Күрделі және жоғары: шараларға дейін {before} → шаралардан кейін {after}"};'
)
OLD_IMPACT = 'f=`При отказе пострадают ${n}: ${l}`;'  # the 0.9.0 map text, reworded by the audit of 2026-12-01
GOOD_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5 + STAGE6 + STAGE7 + STAGE8 + STAGE9 + STAGE10
OUTDATED_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + OLD_IMPACT  # the 0.9.0 client: no 0.10.0, 0.11.0, 0.11.1, 0.11.2, 0.12.0 or 0.12.1 markers
NO_I18N_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5  # the 0.10.0 client: no language switch
NO_PROBLEMS_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5 + STAGE6  # the 0.11.0 client: server messages not translated
NO_DEMO_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5 + STAGE6 + STAGE7  # the 0.11.1 client: demo data not translated
NO_FIN_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5 + STAGE6 + STAGE7 + STAGE8  # the 0.11.2 client: no FIN-1.0 screens
NO_WSFIN_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE4 + STAGE5 + STAGE6 + STAGE7 + STAGE8 + STAGE9  # the 0.12.0 client: no financial data in the Workspace panel
NO_INFRA_BUNDLE = BASE_0_6_1 + STAGE2 + STAGE3 + STAGE5 + STAGE6 + STAGE7 + STAGE8 + STAGE9 + STAGE10  # no Workspace Infrastructure
OLD_IMPACT_BUNDLE = GOOD_BUNDLE + OLD_IMPACT
PRE_FIX_BUNDLE = GOOD_BUNDLE + 'r("Назначить меры реагирования: уровень риска высокий.");'
STALE_BUNDLE = GOOD_BUNDLE + 'n(". Обновите frontend.");'

DOCKER_WRAPPER = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
state_path = Path(os.environ["STUB_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
RUNNING_ID = "sha256:" + "0" * 64
def save():
    state_path.write_text(json.dumps(state), encoding="utf-8")
def logged():
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"argv": argv}) + "\n")
def done(text=""):
    logged()
    print(text)
    sys.exit(0)
if argv[:2] == ["image", "inspect"]:
    fmt = argv[argv.index("--format") + 1]
    if fmt == "{{.Id}}":
        ids = state.setdefault("image_ids", {})
        if argv[2] not in ids and argv[2] in state.get("absent_tags", []):
            logged()
            print("Error: No such image", file=sys.stderr)
            sys.exit(1)
        done(ids.get(argv[2], RUNNING_ID))
    done("10001:10001")
if argv and argv[0] == "tag":
    ids = state.setdefault("image_ids", {})
    ids[argv[2]] = argv[1] if argv[1].startswith("sha256:") else ids.get(argv[1], RUNNING_ID)
    save()
if argv[:3] == ["exec", "aegis-api", "python"]:
    # The installer reads the API from inside the container (no published port on the edge stand).
    script = argv[-1]
    if "openapi.json" in script:
        done(json.dumps(state.get("openapi", {})))
    if "v1/version" in script:
        done(state.get("api_version", ""))
    logged()
    sys.exit(1)
if argv[:1] == ["ps"] and any("aegis-edge" in a for a in argv):
    done("aegis-edge" if state.get("edge") else "")
if argv and argv[0] == "inspect" and argv[1] == "aegis-frontend":
    fmt = argv[argv.index("--format") + 1]
    if "NetworkSettings.Networks" in fmt:
        done(state.get("frontend_ip", "172.18.0.5") + " ")
    answers = {"{{.HostConfig.ReadonlyRootfs}}": "true", "{{json .HostConfig.SecurityOpt}}": '["no-new-privileges:true"]',
               "{{json .HostConfig.CapDrop}}": '["ALL"]', "{{.HostConfig.Privileged}}": "false",
               "{{.HostConfig.Memory}}": "268435456"}
    if fmt in answers:
        done(answers[fmt])
    if fmt == "{{.Image}}":
        done(state.get("running_frontend_id", RUNNING_ID))
if argv and argv[0] == "compose" and "build" in argv and "frontend" in argv:
    if state.get("build_fails"):
        logged()
        print("failed to solve: simulated build failure", file=sys.stderr)
        sys.exit(1)
    if state.get("build_moves_baseline_tag"):
        state.setdefault("image_ids", {})["aegis-nexus-frontend:0.12.0-working"] = "sha256:" + "1" * 64
    save()
if argv and argv[0] == "compose" and "up" in argv and "frontend" in argv and state.get("deploy_fails") and not state.get("frontend_ups"):
    state["frontend_ups"] = 1
    save()
    logged()
    print("Error response from daemon: simulated deploy failure", file=sys.stderr)
    sys.exit(1)
if argv and argv[0] == "compose" and "up" in argv and "frontend" in argv:
    # First `up frontend` is the deploy (the release image, or the image the test wants to see);
    # a second one is the rollback (the baseline image).
    ups = state.get("frontend_ups", 0) + 1
    state["frontend_ups"] = ups
    images = state.setdefault("images", {})
    images["aegis-frontend"] = state.get("deployed_image", "aegis-nexus-frontend:0.12.1-working") if ups == 1 \
        else state["baseline_frontend"]
    if ups == 1:
        for key, value in state.get("after_deploy", {}).items():
            if key == "container_ids":
                state.setdefault("container_ids", {}).update(value)
            else:
                state[key] = value
    save()
os.execv(os.environ["REAL_DOCKER"], [os.environ["REAL_DOCKER"], *argv])
'''

CURL_WRAPPER = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import urlparse
argv = sys.argv[1:]
url = argv[-1]
if ":8080/" not in url and not url.startswith("https://"):
    os.execv(os.environ["REAL_CURL"], [os.environ["REAL_CURL"], *argv])
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": ["curl", *argv]}) + "\n")
state = json.loads(Path(os.environ["STUB_STATE"]).read_text(encoding="utf-8"))
path = urlparse(url).path
if url.startswith("https://"):
    # The site through the edge (curl -k --resolve host:443:<addr>).
    if state.get("edge_down"):
        print("curl: (22) The requested URL returned error: 502", file=sys.stderr)
        sys.exit(22)
    if path == "/api/v1/version":
        print(json.dumps({"version": state.get("edge_api_version", state.get("api_version"))}))
    elif state.get("edge_old_index"):
        print('<!doctype html><html><head><script type="module" src="/assets/index-old.js"></script></head>'
              '<body><div id="root"></div></body></html>')
    else:
        print('<!doctype html><html><head><script type="module" src="/assets/index-abc.js"></script></head>'
              '<body><div id="root"></div></body></html>')
    sys.exit(0)
if path in state.get("missing_routes", []):
    print("curl: (22) The requested URL returned error: 404", file=sys.stderr)
    sys.exit(22)
headers = ["HTTP/1.1 200 OK", state.get("server_header", "Server: nginx"), "Content-Security-Policy: default-src 'self'",
           "X-Content-Type-Options: nosniff", "X-Frame-Options: DENY", "Referrer-Policy: no-referrer",
           "Permissions-Policy: camera=()"]
if path in state.get("duplicate_header_routes", []):
    headers.append("X-Frame-Options: DENY")
if path.startswith("/api/"):
    headers.append("Cache-Control: no-store")
if "-D" in argv:
    print("\r\n".join(headers) + "\r\n")
elif path == "/api/v1/version":
    print(json.dumps({"version": state.get("api_version")}))
elif path.startswith("/assets/"):
    sys.stdout.write(state["bundle"])
elif path in state.get("not_spa_routes", []):
    print("<!doctype html><html><body>404</body></html>")
else:
    print('<!doctype html><html><head><script type="module" src="/assets/index-abc.js"></script></head>'
          '<body><div id="root"></div></body></html>')
'''


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def code() -> str:
    return "\n".join(line for line in installer().splitlines() if not line.lstrip().startswith("#"))


def published_as(name: str, version: str) -> bytes:
    """A file as an earlier release pinned it: the working tree is at 0.12.1-working, the 0.12.0 release
    pinned 0.12.0-working."""
    data = (ROOT / name).read_bytes()
    if name == "frontend/package.json":
        return data.replace(b'"version": "0.12.1-working"', f'"version": "{version}"'.encode())
    if name == "compose.backend.yaml":
        return data.replace(b"image: aegis-nexus-frontend:0.12.1-working", f"image: aegis-nexus-frontend:{version}".encode())
    return data


def published_0_12_0(name: str) -> bytes:
    return published_as(name, "0.12.0-working")


# --------------------------------------------------------------------- static


def test_installer_parses_is_executable_and_targets_0_12_1_on_api_0_16_2() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0
    assert os.access(INSTALLER, os.X_OK)
    if shutil.which("git") and (ROOT / ".git").exists():
        mode = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "install_frontend_0_12_1.sh"], capture_output=True, text=True, check=False).stdout
        if mode:
            assert mode.startswith("100755"), mode
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert 'EXPECTED_API_VERSION="0.16.2-working"' in text
    assert f'EXPECTED_API_IMAGE="{API_IMAGE}"' in text
    assert f'BASELINE_FRONTEND_IMAGE="{OLD_FRONTEND}"' in text
    assert f'EXPECTED_FRONTEND_IMAGE="{NEW_FRONTEND}"' in text
    assert f'CONTRACT_FILE="{CONTRACT}"' in text and 'EXPECTED_CONTRACT_VERSION="0.23.0-working"' in text
    assert ("REQUIRED_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 "
            "0009 0010 0011 0012 0013 0014)") in text
    assert INSTALLED_BASELINE[:7] in text  # the baseline named in the header comment: the 0.12.0 release commit
    assert """grep '"version": "0.12.1-working"' >/dev/null""" in text
    assert "--preflight) PREFLIGHT=1" in text and "--dry-run) DRY_RUN=1" in text
    for check in ('[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]]', '[[ "$(id -u)" == "0" ]]',
                  "flock -n 9", "MIN_FREE_KB=$((5 * 1024 * 1024))",
                  "for tool in git docker curl sha256sum awk flock python3 cmp df; do"):
        assert check in text, check


def test_installer_verifies_itself_the_release_line_tree_compose_contract_and_the_baseline() -> None:
    text = installer()
    assert 'git show "${RELEASE}:install_frontend_0_12_1.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' in text
    assert '[[ "$HEAD_COMMIT" == "$BASELINE" ]]' in text
    assert "BASELINE_BRANCHES=(origin/main)" in text
    assert "git diff --quiet --ignore-cr-at-eol HEAD --" in text
    assert '"server HEAD must be detached' in text
    assert 'RELEASE_COMPOSE="$(git show "${RELEASE}:compose.backend.yaml")"' in text
    assert 'CONTRACT_DIGEST="$(git show "${RELEASE}:${CONTRACT_FILE}" | canonical_digest)"' in text
    assert '[[ "$OPENAPI_BEFORE" == "$CONTRACT_DIGEST" ]]' in text
    for f in ("README_RELEASE_FRONTEND_0_12_1.md", "frontend/src/pages/NewSimulationPage.tsx",
              "frontend/src/pages/SimulationRunPage.tsx", "compose.cloud.yaml", *STAGE3_FILES, *STAGE4_FILES, *STAGE5_FILES,
              *STAGE6_FILES, *STAGE7_FILES):
        assert f in text, f


def test_no_grep_q_at_the_end_of_a_pipeline() -> None:
    """Under `set -o pipefail`, `producer | grep -q` fails at random: grep exits on the first match and the
    producer gets SIGPIPE (exit 141). The installer reads the whole input instead (`grep ... >/dev/null`)."""
    text = installer()
    assert "set -Eeuo pipefail" in text
    assert not re.search(r"\|\s*grep\s+-q", text)


def test_versions_and_image_tags() -> None:
    backend = (ROOT / "compose.backend.yaml").read_text(encoding="utf-8")
    assert f"image: {NEW_FRONTEND}" in backend
    assert f"image: {OLD_FRONTEND}".encode() in published_0_12_0("compose.backend.yaml")
    assert f"image: {API_IMAGE}" in backend and "AEGIS_APP_VERSION: 0.16.2-working" in backend
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert package["version"] == lock["version"] == lock["packages"][""]["version"] == "0.12.1-working"
    # The frontend is built against the contract 0.23.0-working although /api/v1/version still says 0.16.2-working.
    assert any(c in package["scripts"]["gen:api"] for c in ("contract/openapi-0.23.0-working.json", "contract/openapi-0.23.0-working.json"))
    assert any(f'"{v}"' in (ROOT / "frontend" / "src" / "api" / "contractVersion.ts").read_text(encoding="utf-8") for v in ("0.23.0-working", "0.23.0-working"))
    assert OPENAPI["info"]["version"] == "0.23.0-working"
    settings = (ROOT / "backend" / "src" / "aegis_nexus" / "settings.py").read_text(encoding="utf-8")
    assert any(f'api_contract_version: ClassVar[str] = "{v}"' in settings for v in ("0.23.0-working", "0.23.0-working")) and 'app_version: str = "0.16.2-working"' in settings


def test_the_installer_decides_by_the_published_contract_not_by_the_version_label() -> None:
    text = installer()
    # inside the API container, so that it works with and without published ports
    assert "api_inside() { docker exec aegis-api python -c" in text
    assert 'OPENAPI_VERSION="$(openapi_version)"' in text and '[[ "$OPENAPI_VERSION" == "$EXPECTED_CONTRACT_VERSION" ]]' in text
    assert "install the backend first (run install_backend_0_23_0.sh, then this installer;" in text
    assert "API_BIND" not in text and "192.168.1.192:8000" not in text


@pytest.mark.parametrize("name", sorted(PUBLISHED))
def test_published_installers_and_readmes_are_unchanged(name: str) -> None:
    commit, digest = PUBLISHED[name]
    data = (ROOT / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest, f"{name} was modified after publication"
    if shutil.which("git") and (ROOT / ".git").exists():
        has = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True, check=False)
        if has.returncode == 0:
            blob = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:{name}"], capture_output=True, check=True).stdout
            assert blob == data, f"{name} differs from {commit[:12]}"


def test_only_the_frontend_is_built_and_recreated_nothing_else_is_written() -> None:
    body = code()
    assert "compose build --pull frontend\n" in body
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in body
    assert body.count("compose build") == 1
    for forbidden in ("build --pull api", "--no-deps api", "-f compose.worker.yaml", "--profile worker", "ALTER ",
                      "CREATE ", "GRANT ", "REVOKE ", "INSERT INTO", "UPDATE ", "DELETE ", "DROP ", "pg_restore",
                      "pg_dump", "psql -q -X", "migrations/", "AEGIS_ML_WORKER_ENABLED=true", "aegis_backup.sh",
                      "ml_prep_job", "docker exec -i", "docker rmi", "image rm", "--push", "git tag", "git push"):
        assert forbidden not in body, forbidden
    assert "env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID" in body
    assert '"the API container was recreated"' in body
    assert '"the postgres container was recreated"' in body
    assert '"published OpenAPI changed' in body
    assert '"the migration registry changed"' in body
    # Every statement sent to the database is a SELECT.
    for line in body.splitlines():
        if "psql_scalar \"" in line:
            assert 'psql_scalar "SELECT ' in line, line


def test_order_and_rollback_touch_only_the_frontend() -> None:
    text = installer()
    position = 0
    for marker in ('section "PRECHECKS"', 'if [[ "$PREFLIGHT" == "1" ]]', 'if [[ "$DRY_RUN" == "1" ]]',
                   'section "BACKUPS"', 'git archive --format=tar.gz', 'chmod 0600 "$SOURCE_BACKUP"',
                   'docker tag "$FRONTEND_BASELINE_IMAGE_ID" "$FRONTEND_ROLLBACK_REF"',
                   'section "CHECKOUT RELEASE"', 'section "BUILD FRONTEND"', 'section "DEPLOY FRONTEND"',
                   'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"'):
        position = text.index(marker, position) + len(marker)
    assert 'FRONTEND_ROLLBACK_REF="aegis-nexus-frontend:rollback-pre-0-12-1-${STAMP}"' in text
    assert "pre_frontend_0_12_1_${STAMP}_${BASELINE:0:12}.tar.gz" in text
    rollback = c1.section(text, "rollback_runtime() {", "\nfail() {")
    assert 'git checkout --quiet --force --detach "$BASELINE"' in rollback
    assert 'docker tag "$FRONTEND_ROLLBACK_REF" "$FRONTEND_BASELINE_IMAGE_REF"' in rollback
    assert "compose up -d --no-build --force-recreate --no-deps frontend" in rollback
    for forbidden in ("psql", "pg_restore", "--no-deps api", "aegis-api", "aegis-postgres", "DROP ", "ALTER ", "worker"):
        assert forbidden not in rollback.replace("and the worker were not changed", ""), forbidden


def test_runtime_checks_cover_checkout_routes_headers_bundle_proxy_hardening_worker_and_db() -> None:
    text = installer()
    runtime = c1.section(text, 'section "RUNTIME CHECKS"', 'section "INSTALLATION COMPLETE"')
    routes = text.split("SPA_ROUTES=(")[1].split(")")[0].split()
    assert routes == ["/", "/workspace", "/workspace/infrastructure", "/workspace/simulations/new", "/workspace/simulations/test-run-id", "/workspace/risks",
                      "/workspace/risks/test-risk-id", "/console", "/console/infrastructure/models", "/console/simulation",
                      "/console/simulation/runs", "/console/risks", "/console/settings", "/infrastructure",
                      "/simulation/compare", "/risks", "/settings"], routes
    for required in ('HEAD is not the release commit', 'HEAD is not detached', 'worktree is not clean after the checkout',
                     '"${SPA_ROUTES[@]}"', '<div id="root"></div>', "HTTP/[0-9.]+ 200", "Content-Security-Policy",
                     "Permissions-Policy", "Cache-Control: no-store", '"${BUNDLE_MARKERS[@]}"', '"${HOTFIX_MARKERS[@]}"',
                     '"${STAGE2_MARKERS[@]}"', '"${STAGE3_MARKERS[@]}"', '"${STAGE4_MARKERS[@]}"', '"${STAGE5_MARKERS[@]}"',
                     '"${STAGE6_MARKERS[@]}"', '"${STAGE7_MARKERS[@]}"', '"${STAGE8_MARKERS[@]}"', '"${STAGE9_MARKERS[@]}"', '"${STAGE10_MARKERS[@]}"', '"${STALE_MARKERS[@]}"', "ReadonlyRootfs", '"the edge container was recreated"', "frontend_base",
                     "no-new-privileges", "CapDrop", "Privileged", "HostConfig.Memory", "aegis_worker must stay NOLOGIN",
                     '"the API container was recreated"', '"the postgres container was recreated"',
                     "the migration registry changed", "discloses the server version",
                     '"$BASELINE_FRONTEND_IMAGE was moved by the installation"'):
        assert required in runtime, required


def test_bundle_markers() -> None:
    text = installer()
    assert ("HOTFIX_MARKERS=('\"available\"' 'Сервер: ' 'ok:\"доступен\"' 'Контракт API backend' "
            "'OpenAPI сборки frontend')") in text
    assert ("STAGE2_MARKERS=('/workspace/simulations/new' '/workspace/simulations/' 'Новый запуск моделирования' 'Краткий вывод'\n"
            "    'Сопоставимый запуск' 'Технические детали')") in text
    assert ("STAGE3_MARKERS=('/workspace/risks' '/workspace/risks/' 'Риски' 'Оценки и меры реагирования' 'Следующее действие'\n"
            "    'До мер' 'После мер' 'Меры реагирования' 'Затронутые активы' 'Технические детали'\n"
            "    'Открыть в Технической консоли' 'Назначить меры реагирования: уровень риска ' 'critical:\"критический\"')") in text
    assert ("STAGE4_MARKERS=('/workspace/infrastructure' 'Цифровая модель и связи' 'Открыть цифровую модель' 'Паспорт актива'\n"
            "    'Загрузить инфраструктуру' 'Название актива недоступно'\n"
            "    'recovering:\"восстанавливается\"' 'degraded:\"работает с ограничениями\"')") in text
    assert "STAGE5_MARKERS=('Потенциально затрагиваемых активов' 'Целевое RTO' 'не рассчитывается')" in text
    assert ("STAGE6_MARKERS=('aegis.lang' 'Қазақша' 'English' 'Язык интерфейса' 'Interface language' 'Интерфейс тілі')") in text
    assert ("STAGE7_MARKERS=('Текст сервера' 'Сервер мәтіні' 'Не удалось войти' 'Кіру мүмкін болмады' 'Обязательное поле' 'Міндетті өріс')") in text
    assert ("STAGE8_MARKERS=('Төлем сервисі' 'Data centre power failure halts most of the environment' "
            "'ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады')") in text
    assert ("STAGE9_MARKERS=('Ущерб по бизнес-сервисам' 'Экономика мер' 'Штраф за нарушение RTO' 'Loss by business service'\n"
            "    'Economics of security controls' 'Бизнес-сервистер бойынша шығын' 'Шаралар экономикасы')") in text
    assert ("STAGE10_MARKERS=('Финансовые последствия' 'Денежная оценка рисков' 'Составляющие ущерба' 'Financial impact'\n"
            "    'Money view of risks' 'Қаржылық салдар' 'Тәуекелдердің ақшалай бағасы'\n"
            "    'Оба запуска — для сравнения' 'Both runs — for comparison' 'Екі іске қосу — салыстыру үшін' 'Запустить оба расчёта'\n"
            "    'Ожидаемый ущерб от сценария' 'Expected damage from the scenario' 'Сценарийден күтілетін залал'\n"
            "    'Критических и высоких: до мер' 'Critical and high: before controls' 'Күрделі және жоғары: шараларға дейін')") in text
    # The 0.9.0 marker «При отказе пострадают » was reworded by the audit of 2026-12-01: it is a stale string now.
    assert "STALE_MARKERS=('Обновите frontend' 'уровень риска высокий.' 'При отказе пострадают ')" in text
    assert "'При отказе пострадают '" not in text.split("STAGE4_MARKERS=")[1].split("STAGE5_MARKERS=")[0]
    # The generic "Открыть в консоли" is used on other screens: its absence is not checked in the bundle.
    assert "'Открыть в консоли'" not in text
    # The markers are real strings of the sources (the Playwright check runs them on the real bundle).
    src = ROOT / "frontend" / "src"
    # Since the RU/EN/KK interface the Russian text lives in the ru dictionaries (frontend/src/i18n/messages);
    # the code calls t('section.key'). The bundle carries the dictionaries, so the markers are checked there.
    ru = "\n".join(p.read_text(encoding="utf-8") for p in sorted((src / "i18n" / "messages").glob("*.ts")))
    routes = (src / "routes.ts").read_text(encoding="utf-8")
    card = (src / "pages" / "WorkspaceRiskPage.tsx").read_text(encoding="utf-8")
    logic = (src / "lib" / "riskCard.ts").read_text(encoding="utf-8")
    assert "workspaceRisks: '/workspace/risks'" in routes and "workspaceRisk: '/workspace/risks/:riskId'" in routes
    assert "t('infra.rpNextAction')" in card and "t('infra.rpOpenInConsole')" in card
    assert "Следующее действие" in ru and "Затронутые активы" in ru and "Открыть в Технической консоли" in ru
    assert "t('infra.rcNextAssign', { band: bandLower(currentBand(risk)) })" in logic
    assert "`Назначить меры реагирования: уровень риска ${band}.`" in ru
    assert "уровень риска высокий." not in logic and "уровень риска высокий." not in ru
    infra = (src / "pages" / "WorkspaceInfrastructurePage.tsx").read_text(encoding="utf-8")
    view = (src / "lib" / "infrastructureView.ts").read_text(encoding="utf-8")
    outcome = (src / "lib" / "runOutcome.ts").read_text(encoding="utf-8")
    labels = (src / "lib" / "labels.ts").read_text(encoding="utf-8")
    fmt = (src / "lib" / "format.ts").read_text(encoding="utf-8")
    assert "workspaceInfrastructure: '/workspace/infrastructure'" in routes
    assert "t('common.navInfraDesc')" in (src / "navigation.ts").read_text(encoding="utf-8")
    assert "navInfraDesc: 'Цифровая модель и связи'" in ru
    assert "t('sim.ovOpenModel')" in (src / "pages" / "OverviewPage.tsx").read_text(encoding="utf-8")
    assert "ovOpenModel: 'Открыть цифровую модель'" in ru
    assert "title={t('infra.pgPassportTitle')}" in infra and "t('infra.pgUploadInfra')" in infra
    assert "pgPassportTitle: 'Паспорт актива'" in ru and "pgUploadInfra: 'Загрузить инфраструктуру'" in ru
    assert "'Название актива недоступно'" in outcome and "roAssetUnavailable: 'Название актива недоступно'" in ru
    assert "t('common.recovering')" in labels and "t('common.degraded')" in labels
    assert "recovering: 'восстанавливается'" in ru and "degraded: 'работает с ограничениями'" in ru
    # 0.10.0: the reworded map text and the minutes formatting; the 0.9.0 text is gone from the sources.
    assert "t('infra.viewImpactSome'" in view and "`Потенциально затрагиваемых активов: ${" in ru
    assert "При отказе пострадают" not in view and "При отказе пострадают" not in ru
    assert "t('shell.notCalculated')" in fmt and "notCalculated: 'не рассчитывается'" in ru
    assert "t('sim.rvColRto')" in (src / "components" / "ResultView.tsx").read_text(encoding="utf-8")
    assert "rvColRto: 'Целевое RTO'" in ru
    # 0.11.0: the language switch. The storage key and the language names are constants of the i18n core,
    # the accessible name of the switch is a key of the shell dictionary, one value per language.
    core = (src / "i18n" / "core.ts").read_text(encoding="utf-8")
    shell = (src / "i18n" / "messages" / "shell.ts").read_text(encoding="utf-8")
    switch = (src / "components" / "LangSwitch.tsx").read_text(encoding="utf-8")
    assert "export const LANG_STORAGE_KEY = 'aegis.lang';" in core
    assert "export const DEFAULT_LANG: Lang = 'ru';" in core
    assert "LANG_NAME: Record<Lang, string> = { ru: 'Русский', en: 'English', kk: 'Қазақша' };" in core
    assert "aria-label={t('shell.language')}" in switch and "LANG_NAME[l]" in switch
    assert "language: 'Язык интерфейса'" in shell and "language: 'Interface language'" in shell
    assert "language: 'Интерфейс тілі'" in shell
    for shell_view in ("Shell.tsx", "LoginPage.tsx"):
        path = src / "components" / shell_view if shell_view == "Shell.tsx" else src / "pages" / shell_view
        assert "<LangSwitch />" in path.read_text(encoding="utf-8"), shell_view
    # 0.11.1: translated server messages. The label of the original server text, a translated title by code
    # and a field error are keys of the dictionaries, one value per language.
    common = (src / "i18n" / "messages" / "common.ts").read_text(encoding="utf-8")
    problems = (src / "i18n" / "messages" / "problems.ts").read_text(encoding="utf-8")
    for label in ("errServerText: 'Текст сервера'", "errServerText: 'Server message'", "errServerText: 'Сервер мәтіні'",
                  "feMissing: 'Обязательное поле'", "feMissing: 'Required field'", "feMissing: 'Міндетті өріс'"):
        assert label in common, label
    for title in ("'auth.invalid_credentials': 'Не удалось войти'", "'auth.invalid_credentials': 'Sign-in failed'",
                  "'auth.invalid_credentials': 'Кіру мүмкін болмады'"):
        assert title in problems, title
    # 0.11.2: demo data in EN/KK. The markers are plain string literals of the demo data dictionary (entry = ru, en, kk).
    demo = (src / "i18n" / "demoData.ts").read_text(encoding="utf-8")
    for entry in ("['Платёжный сервис', 'Payment service', 'Төлем сервисі']",
                  "'Отказ электропитания ЦОД останавливает большую часть контура', 'Data centre power failure halts most of the environment', "
                  "'ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады'"):
        assert entry in demo, entry
    # 0.12.0: FIN-1.0 screens. The markers are plain string literals of the fin dictionary (ru, en, kk).
    fin = (src / "i18n" / "messages" / "fin.ts").read_text(encoding="utf-8")
    for literal in ("servicesTitle: 'Ущерб по бизнес-сервисам'", "econTitle: 'Экономика мер'", "colPenalty: 'Штраф за нарушение RTO'",
                    "servicesTitle: 'Loss by business service'", "econTitle: 'Economics of security controls'",
                    "servicesTitle: 'Бизнес-сервистер бойынша шығын'", "econTitle: 'Шаралар экономикасы'"):
        assert literal in fin, literal
    # 0.12.1: financial data in the Workspace panel. The markers are plain string literals of the same dictionary.
    for literal in ("wsRunFinTitle: 'Финансовые последствия'", "ovMoneyTitle: 'Денежная оценка рисков'", "colBreakdown: 'Составляющие ущерба'",
                    "wsRunFinTitle: 'Financial impact'", "ovMoneyTitle: 'Money view of risks'",
                    "wsRunFinTitle: 'Қаржылық салдар'", "ovMoneyTitle: 'Тәуекелдердің ақшалай бағасы'"):
        assert literal in fin, literal
    spec = (ROOT / "frontend" / "e2e" / "release-bundle.spec.ts").read_text(encoding="utf-8")
    for name in ("install_frontend_0_6_1.sh", "install_frontend_0_7_0.sh", "install_frontend_0_8_0.sh", "install_frontend_0_9_0.sh",
                 "install_frontend_0_11_1.sh", "install_frontend_0_11_2.sh", "install_frontend_0_12_0.sh", "install_frontend_0_12_1.sh"):
        assert name in spec, name
    assert "STAGE6_MARKERS" in spec and "STAGE7_MARKERS" in spec and "STAGE8_MARKERS" in spec and "STAGE9_MARKERS" in spec and "STAGE10_MARKERS" in spec and "missing 0.11.2 marker" in spec and "missing 0.12.0 marker" in spec and "missing 0.12.1 marker" in spec


def bundle_check(bundle: str) -> subprocess.CompletedProcess:
    script = (
        'eval "$(grep -E \'^(BUNDLE|HOTFIX|STALE)_MARKERS=\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE2_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE3_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE4_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE5_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE6_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE7_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE8_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE9_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^STAGE10_MARKERS=(/,/)$/p\' "$1")"\n'
        'eval "$(sed -n \'/^bundle_has() {/,/^}/p\' "$1")"\n'
        'BUNDLE="$2"\n'
        'for m in "${BUNDLE_MARKERS[@]}"; do [[ "$BUNDLE" == *"$m"* ]] || exit 1; done\n'
        'for m in "${HOTFIX_MARKERS[@]}"; do bundle_has "$m" || exit 2; done\n'
        'for m in "${STAGE2_MARKERS[@]}"; do bundle_has "$m" || exit 3; done\n'
        'for m in "${STAGE3_MARKERS[@]}"; do bundle_has "$m" || exit 5; done\n'
        'for m in "${STAGE4_MARKERS[@]}"; do bundle_has "$m" || exit 6; done\n'
        'for m in "${STAGE5_MARKERS[@]}"; do bundle_has "$m" || exit 7; done\n'
        'for m in "${STAGE6_MARKERS[@]}"; do bundle_has "$m" || exit 8; done\n'
        'for m in "${STAGE7_MARKERS[@]}"; do bundle_has "$m" || exit 9; done\n'
        'for m in "${STAGE8_MARKERS[@]}"; do bundle_has "$m" || exit 10; done\n'
        'for m in "${STAGE9_MARKERS[@]}"; do bundle_has "$m" || exit 11; done\n'
        'for m in "${STAGE10_MARKERS[@]}"; do bundle_has "$m" || exit 12; done\n'
        'for m in "${STALE_MARKERS[@]}"; do if bundle_has "$m"; then exit 4; fi; done\n'
    )
    return subprocess.run(["bash", "-c", script, "check", str(INSTALLER), bundle], capture_output=True, env={**os.environ, "LC_ALL": "C"}, check=False)


@pytest.mark.parametrize("bundle,expected", [
    (GOOD_BUNDLE, 0),
    (GOOD_BUNDLE.replace("/console/risks/datasets", "/x"), 1),
    (GOOD_BUNDLE.replace('D="available"', 'D="ok"'), 2),
    (GOOD_BUNDLE.replace("Краткий вывод", "Итог"), 3),
    (OUTDATED_BUNDLE, 7),
    (NO_INFRA_BUNDLE, 6),
    (GOOD_BUNDLE.replace("Потенциально затрагиваемых активов", "Затронуто активов"), 7),
    (GOOD_BUNDLE.replace("Целевое RTO", "RTO"), 7),
    (GOOD_BUNDLE.replace("рассчитывается", "считается"), 7),
    (OLD_IMPACT_BUNDLE, 4),
    (GOOD_BUNDLE.replace("/workspace/infrastructure", "/workspace/infra"), 6),
    (GOOD_BUNDLE.replace("Паспорт актива", "Карточка"), 6),
    (GOOD_BUNDLE.replace("Название актива недоступно", "Неизвестный актив"), 6),
    (GOOD_BUNDLE.replace('recovering:"восстанавливается"', 'recovering:"recovering"'), 6),
    (NO_I18N_BUNDLE, 8),
    (GOOD_BUNDLE.replace('"aegis.lang"', '"aegis.locale"'), 8),
    (GOOD_BUNDLE.replace("English", "Англ"), 8),
    (GOOD_BUNDLE.replace("\\u049a\\u0430\\u0437\\u0430\\u049b\\u0448\\u0430", "Қазақ"), 8),
    (GOOD_BUNDLE.replace("Язык интерфейса", "Язык"), 8),
    (GOOD_BUNDLE.replace("Interface language", "Language"), 8),
    (GOOD_BUNDLE.replace("Интерфейс тілі", "Тіл"), 8),
    (NO_PROBLEMS_BUNDLE, 9),
    (GOOD_BUNDLE.replace("\\u0422\\u0435\\u043a\\u0441\\u0442 сервера", "Сообщение"), 9),
    (GOOD_BUNDLE.replace("Сервер мәтіні", "Мәтін"), 9),
    (GOOD_BUNDLE.replace("Не удалось войти", "Вход не удался"), 9),
    (GOOD_BUNDLE.replace("Кіру мүмкін болмады", "Кіру қатесі"), 9),
    (GOOD_BUNDLE.replace("Обязательное поле", "Нужно поле"), 9),
    (GOOD_BUNDLE.replace("Міндетті өріс", "Өріс керек"), 9),
    (NO_DEMO_BUNDLE, 10),
    (GOOD_BUNDLE.replace("Төлем сервисі", "Төлем"), 10),
    (GOOD_BUNDLE.replace("Data centre power failure halts most of the environment", "Power failure"), 10),
    (GOOD_BUNDLE.replace("ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады", "ДОД электр қоректенуі"), 10),
    (NO_FIN_BUNDLE, 11),
    (GOOD_BUNDLE.replace("Ущерб по бизнес-сервисам", "Ущерб"), 11),
    (GOOD_BUNDLE.replace("Экономика мер", "Меры"), 11),
    (GOOD_BUNDLE.replace("Штраф за нарушение RTO", "Штраф"), 11),
    (GOOD_BUNDLE.replace("Loss by business service", "Loss"), 11),
    (GOOD_BUNDLE.replace("Economics of security controls", "Economics"), 11),
    (GOOD_BUNDLE.replace("Бизнес-сервистер бойынша шығын", "Шығын"), 11),
    (GOOD_BUNDLE.replace("Шаралар экономикасы", "Шаралар"), 11),
    (NO_WSFIN_BUNDLE, 12),
    (GOOD_BUNDLE.replace("Финансовые последствия", "Последствия"), 12),
    (GOOD_BUNDLE.replace("Денежная оценка рисков", "Оценка рисков"), 12),
    (GOOD_BUNDLE.replace("Составляющие ущерба", "Составляющие"), 12),
    (GOOD_BUNDLE.replace("Financial impact", "Impact"), 12),
    (GOOD_BUNDLE.replace("Money view of risks", "Risks"), 12),
    (GOOD_BUNDLE.replace("Қаржылық салдар", "Салдар"), 12),
    (GOOD_BUNDLE.replace("Тәуекелдердің ақшалай бағасы", "Тәуекел бағасы"), 12),
    (GOOD_BUNDLE.replace("Оба запуска — для сравнения", "Оба запуска"), 12),
    (GOOD_BUNDLE.replace("Запустить оба расчёта", "Запустить"), 12),
    (GOOD_BUNDLE.replace("Ожидаемый ущерб от сценария", "Ущерб"), 12),
    (GOOD_BUNDLE.replace("Критических и высоких: до мер", "Критических"), 12),
    (GOOD_BUNDLE.replace("Екі іске қосу — салыстыру үшін", "Екі іске қосу"), 12),
    (BASE_0_6_1 + STAGE2 + STAGE4 + STAGE5 + STAGE6 + STAGE7 + STAGE8 + STAGE9 + STAGE10, 5),
    (GOOD_BUNDLE.replace("/workspace/risks", "/workspace/r"), 5),
    (GOOD_BUNDLE.replace("Затронутые активы", "Активы"), 5),
    (GOOD_BUNDLE.replace("Открыть в Технической консоли", "В консоль"), 5),
    (GOOD_BUNDLE.replace("Следующее действие", "Дальше"), 5),
    (GOOD_BUNDLE.replace("уровень риска ${", "уровень ${"), 5),
    (PRE_FIX_BUNDLE, 4),
    (STALE_BUNDLE, 4),
])
def test_bundle_check_logic(bundle, expected) -> None:
    done = bundle_check(bundle)
    assert done.returncode == expected, done.stderr


def test_release_documentation() -> None:
    readme = README.read_text(encoding="utf-8")
    for required in ("install_frontend_0_12_1.sh --preflight", "install_frontend_0_12_1.sh --dry-run", "nohup setsid",
                     "<RELEASE_SHA>", INSTALLED_BASELINE[:7], "## Rollback", "aegis-nexus-frontend:rollback-pre-0-12-1-",
                     "pre_frontend_0_12_1_", OLD_FRONTEND, NEW_FRONTEND, "0.16.2-working", "0.23.0-working",
                     "/workspace/infrastructure", "Открыть цифровую модель", "Название актива недоступно",
                     "BEFORE this frontend", "install_backend_0_23_0.sh", "install the backend first", "README_RELEASE_BACKEND_0_22_0.md",
                     "aegis.lang", "RU / EN / KK", "Қазақша", "Язык интерфейса", "Interface language", "Интерфейс тілі",
                     "fin.ts", "FIN-1.0", "Төлем сервисі", "Data centre power failure halts most of the environment",
                     "ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады",
                     *("Ущерб по бизнес-сервисам", "Экономика мер", "Штраф за нарушение RTO", "Loss by business service",
                       "Economics of security controls", "Бизнес-сервистер бойынша шығын", "Шаралар экономикасы", "Финансы"),
                     "Финансовые последствия", "Денежная оценка рисков", "Составляющие ущерба", "Financial impact", "Money view of risks",
                     "Қаржылық салдар", "Тәуекелдердің ақшалай бағасы", "demo_financials.json", "fin_demo_parameters.py",
                     "Текст сервера", "Сервер мәтіні", "Не удалось войти", "Кіру мүмкін болмады", "Обязательное поле",
                     "backend/src/aegis_nexus/web", "i18n.js", "native speaker",
                     "docs/i18n.md", "docs/deploy-lan-https.md", "compose.cloud.yaml", "https://aegis.lan", "AEGIS_PUBLIC_HOSTNAME", "docker exec aegis-api",
                     "Потенциально затрагиваемых активов", "Целевое RTO", "не рассчитывается", "При отказе пострадают ",
                     "Manual browser acceptance", "Checks after the installation", "Expected dry-run plan",
                     "/workspace/risks", "/workspace/simulations/new", "уровень риска критический",
                     "уровень риска высокий", "Открыть в Технической консоли", "390", "Project Lead Approval",
                     "no database backup", "OpenAPI digest", "0001–0014", "umask 077", "0600", "sha256"):
        assert required in readme, required
    changelog = (ROOT / "frontend" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## 0.12.1-working" in changelog and "install_frontend_0_12_1.sh" in changelog
    assert (changelog.index("## 0.12.1-working") < changelog.index("## 0.12.0-working") < changelog.index("## 0.11.2-working") < changelog.index("## 0.11.1-working") < changelog.index("## 0.11.0-working")
            < changelog.index("## 0.10.0-working") < changelog.index("## 0.9.0-working") < changelog.index("## 0.8.0-working")
            < changelog.index("## 0.7.0-working"))
    assert "0.23.0-working" in changelog.split("## 0.11.2-working")[0] and "PR #101" in changelog and "PR #102" in changelog
    newest = changelog.split("## 0.12.0-working")[0]
    assert "FIN-1.0" in newest and "PR #15" in newest and "PR #16" in newest and "install_backend_0_23_0.sh" in newest and "`/ui`" in newest
    assert "PR #14" in newest and "demo_financials.json" in newest and "fin_demo_parameters.py" in newest
    previous_fin = changelog.split("## 0.12.0-working")[1].split("## 0.11.2-working")[0]
    assert "FIN-1.0" in previous_fin and "fin.ts" in previous_fin and "install_backend_0_23_0.sh" in previous_fin
    previous = changelog.split("## 0.11.2-working")[1].split("## 0.11.1-working")[0]
    assert "PR #114" in previous and "demoData.ts" in previous
    assert "## Unreleased" not in changelog and "не выпущена" not in changelog.split("## 0.6.1-working")[0]


# --------------------------------------------------------- preflight / dry run


def make_server(tmp_path, *, release_overrides: dict[str, bytes] | None = None, drop: tuple[str, ...] = ()):
    if shutil.which("git") is None or shutil.which("bash") is None or shutil.which("flock") is None:
        pytest.skip("git, bash and flock are required")
    git = c1.git
    repo = tmp_path / "aegis-nexus"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "ci@example.invalid")
    git(repo, "config", "user.name", "CI")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text(".env\nsecrets/\n", encoding="utf-8")
    (repo / "BASELINE").write_text("0.16.2-working / frontend 0.12.0-working\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline frontend 0.12.0")
    baseline = git(repo, "rev-parse", "HEAD")
    for name in RELEASE_FILES:
        if name in drop:
            continue
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((release_overrides or {}).get(name, (ROOT / name).read_bytes()))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "frontend 0.12.1")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", release)
    git(repo, "checkout", "-q", "--detach", baseline)
    (repo / ".env").write_text("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\n", encoding="utf-8")
    script = tmp_path / "install_frontend_0_12_1.sh"
    script.write_bytes(INSTALLER.read_bytes())
    state = {
        "registered": REGISTERED, "api_version": "0.16.2-working", "worker_login": False, "worker_sessions": 0,
        "images": {"aegis-api": API_IMAGE, "aegis-frontend": OLD_FRONTEND}, "baseline_frontend": OLD_FRONTEND,
        "compose_images": [API_IMAGE, NEW_FRONTEND], "bundle": GOOD_BUNDLE, "openapi": OPENAPI,
        "image_ids": {OLD_FRONTEND: RUNNING_ID},
    }
    paths = {"repo": repo, "script": script, "state": tmp_path / "state.json", "log": tmp_path / "calls.jsonl",
             "backups": tmp_path / "backups", "baseline": baseline, "release": release, "tmp": tmp_path}
    paths["state"].write_text(json.dumps(state), encoding="utf-8")
    paths["log"].write_text("", encoding="utf-8")
    return paths


@pytest.fixture
def server(tmp_path):
    return make_server(tmp_path)


def run(server, *args: str, df_free_kb: int | None = None, **state_changes) -> subprocess.CompletedProcess:
    """A run with the docker/curl doubles plus the frontend wrapper in front of them."""
    wrappers = server["tmp"] / "wrappers"
    wrappers.mkdir(exist_ok=True)
    (wrappers / "sleep").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")  # the edge retry must not wait
    (wrappers / "sleep").chmod(0o755)
    for name, body in (("docker", DOCKER_WRAPPER), ("curl", CURL_WRAPPER)):
        (wrappers / name).write_text(body, encoding="utf-8")
        (wrappers / name).chmod(0o755)
    if df_free_kb is not None:
        (wrappers / "df").write_text(
            "#!/bin/sh\nprintf 'Filesystem 1024-blocks Used Available Capacity Mounted\\n"
            f"stub 104857600 100000000 {df_free_kb} 99%% /\\n'\n", encoding="utf-8")
        (wrappers / "df").chmod(0o755)
    state = json.loads(server["state"].read_text(encoding="utf-8"))
    state.update(state_changes)
    server["state"].write_text(json.dumps(state), encoding="utf-8")
    env = {
        "PATH": f"{wrappers}:{c1.STUBS}:{os.environ['PATH']}",
        "HOME": str(server["tmp"]),
        "STUB_STATE": str(server["state"]),
        "STUB_LOG": str(server["log"]),
        "REAL_DOCKER": str(Path(c1.STUBS) / "docker"),
        "REAL_CURL": str(Path(c1.STUBS) / "curl"),
        "AEGIS_PROJECT_DIR": str(server["repo"]),
        "AEGIS_BACKUP_ROOT": str(server["backups"]),
        "AEGIS_INSTALL_LOCK": str(server["tmp"] / "install.lock"),
        "AEGIS_RELEASE_COMMIT": server["release"],
        "AEGIS_BASELINE_COMMIT": server["baseline"],
        # An operator's exported flag must not reach compose (the installer drops it).
        "AEGIS_ML_WORKER_ENABLED": "true",
    }
    return subprocess.run(["bash", str(server["script"]), *args], capture_output=True, text=True, env=env,
                          check=False, timeout=120)


def state_of(server) -> dict:
    return json.loads(server["state"].read_text(encoding="utf-8"))


def assert_tag_kept(server) -> None:
    """The 0.12.0-working tag still names the image that ran before the install."""
    assert state_of(server)["image_ids"][OLD_FRONTEND] == RUNNING_ID


def test_preflight_passes_and_changes_nothing(server) -> None:
    done = run(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "PREFLIGHT PASSED (no changes made)" in out
    assert "running API version: 0.16.2-working" in out
    assert f"running images: {API_IMAGE} (kept) / {OLD_FRONTEND} (replaced)" in out
    assert f"{OLD_FRONTEND} -> {RUNNING_ID} (kept)" in out
    assert "migrations 0001-0014 registered (no migration in this release)" in out
    assert "aegis_worker: NOLOGIN, no sessions" in out
    assert "worker flag in .env: absent (worker stays disabled)" in out
    assert f"(= {CONTRACT}, 0.23.0-working)" in out
    assert f"baseline: {server['baseline']} (detached, clean worktree)" in out
    c1.assert_nothing_changed(server)
    assert_tag_kept(server)


def test_dry_run_prints_the_exact_plan_and_changes_nothing(server) -> None:
    done = run(server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert f"backup: docker tag {RUNNING_ID} aegis-nexus-frontend:rollback-pre-0-12-1-" in out
    assert "pre_frontend_0_12_1_" in out and server["baseline"][:12] in out and "(mode 0600, sha256 printed)" in out
    assert "no database backup (the database is not written by this release; only SELECT statements are sent)" in out
    assert f"checkout: git checkout --force --detach {server['release']}" in out
    assert f"docker compose -f compose.yaml -f compose.backend.yaml build --pull frontend -> {NEW_FRONTEND}" in out
    assert "docker compose -f compose.yaml -f compose.backend.yaml up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)" in out
    assert "/workspace/risks /workspace/risks/test-risk-id" in out and "SPA routes / /workspace /workspace/infrastructure " in out
    assert "0.9.0 markers /workspace/infrastructure Цифровая модель и связи" in out
    assert "0.8.0 markers /workspace/risks /workspace/risks/ Риски" in out
    assert "0.10.0 markers Потенциально затрагиваемых активов Целевое RTO не рассчитывается" in out
    assert "0.11.1 markers Текст сервера Сервер мәтіні Не удалось войти Кіру мүмкін болмады Обязательное поле Міндетті өріс" in out
    assert ("0.12.0 markers Ущерб по бизнес-сервисам Экономика мер Штраф за нарушение RTO Loss by business service "
            "Economics of security controls Бизнес-сервистер бойынша шығын Шаралар экономикасы") in out
    assert ("0.12.1 markers Финансовые последствия Денежная оценка рисков Составляющие ущерба Financial impact Money view of risks Қаржылық салдар Тәуекелдердің ақшалай бағасы Оба запуска — для сравнения Both runs — for comparison Екі іске қосу — салыстыру үшін Запустить оба расчёта Ожидаемый ущерб от сценария Expected damage from the scenario Сценарийден күтілетін залал Критических и высоких: до мер Critical and high: before controls Күрделі және жоғары: шараларға дейін") in out
    assert ("0.11.2 markers Төлем сервисі Data centre power failure halts most of the environment "
            "ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады") in out
    assert "0.11.0 markers aegis.lang Қазақша English Язык интерфейса Interface language Интерфейс тілі" in out
    assert "absent: Обновите frontend уровень риска высокий. При отказе пострадают " in out
    assert "layout: LAN, published frontend port 192.168.1.192:8080" in out
    assert f"keep: {OLD_FRONTEND} is not rebuilt or retagged" in out
    assert f"rollback on failure: baseline checkout, frontend image tag {OLD_FRONTEND}, frontend container; API, postgres and worker untouched" in out
    assert "DRY RUN COMPLETE (no changes made)" in out
    c1.assert_nothing_changed(server)
    assert_tag_kept(server)


def test_rerun_on_0_12_1_passes_the_preflight(server) -> None:
    done = run(server, "--preflight", images={"aegis-api": API_IMAGE, "aegis-frontend": NEW_FRONTEND},
               image_ids={OLD_FRONTEND: MOVED_ID, NEW_FRONTEND: RUNNING_ID})
    assert done.returncode == 0, done.stderr
    assert f"/ {NEW_FRONTEND} (replaced)" in done.stdout
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("changes,message", [
    ({"api_version": "0.16.1-working"}, "frontend 0.12.1 is installed on API 0.16.2-working"),
    ({"images": {"aegis-api": "aegis-nexus-api:0.16.1-working", "aegis-frontend": OLD_FRONTEND}},
     "running API image is aegis-nexus-api:0.16.1-working"),
    ({"images": {"aegis-api": API_IMAGE, "aegis-frontend": "aegis-nexus-frontend:0.7.0-working"}},
     "this upgrade starts from aegis-nexus-frontend:0.12.0-working"),
    ({"image_ids": {OLD_FRONTEND: MOVED_ID}}, f"{OLD_FRONTEND} does not point at the running frontend image"),
    ({"registered": [*c1.REGISTERED, "0012", "0013"]}, "required migration 0014 is not registered"),
    ({"worker_login": True}, "aegis_worker must exist, be NOLOGIN and have no session (found 'true|0')"),
    ({"worker_sessions": 1}, "aegis_worker must exist, be NOLOGIN and have no session (found 'false|1')"),
    ({"worker_container": "exited"}, "container aegis-ml-worker exists"),
    ({"health": {"aegis-frontend": "unhealthy"}}, "aegis-frontend is not healthy"),
    ({"health": {"aegis-api": "unhealthy"}}, "aegis-api is not healthy"),
    ({"health": {"aegis-postgres": "unhealthy"}}, "aegis-postgres is not healthy"),
    ({"openapi": {**OPENAPI, "info": {**OPENAPI["info"], "version": "0.16.1-working"}}},
     "published OpenAPI is 0.16.1-working; frontend 0.12.1 is built against 0.23.0-working"),
    ({"openapi": {**OPENAPI, "paths": {**OPENAPI["paths"], "/api/v1/extra": {}}}},
     f"differs from {CONTRACT} of the release"),
])
def test_refuses_unsafe_runtime_state(server, changes, message) -> None:
    done = run(server, "--preflight", **changes)
    assert done.returncode != 0 and message in done.stderr, done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_the_worker_flag_on(server) -> None:
    (server["repo"] / ".env").write_text("POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_ML_WORKER_ENABLED=true\n", encoding="utf-8")
    done = run(server, "--dry-run")
    assert done.returncode != 0 and "AEGIS_ML_WORKER_ENABLED in .env must be false or absent" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_low_disk_space(server) -> None:
    done = run(server, "--preflight", df_free_kb=4 * 1024 * 1024)
    assert done.returncode != 0 and "less than 5 GiB free" in done.stderr, done.stderr
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("which", ["release", "baseline"])
def test_refuses_short_shas(server, which) -> None:
    done = run(dict(server, **{which: server[which][:12]}), "--preflight")
    assert done.returncode != 0 and "must be a full 40-character commit SHA" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_release_that_is_not_on_main(server) -> None:
    c1.git(server["repo"], "update-ref", "refs/remotes/origin/main", server["baseline"])
    done = run(server, "--dry-run")
    assert done.returncode != 0 and "not merged into origin/main" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_release_that_does_not_descend_from_the_baseline(server) -> None:
    git = c1.git
    git(server["repo"], "checkout", "-q", "--detach", server["release"])
    git(server["repo"], "commit", "-q", "--allow-empty", "-m", "later commit on main")
    later = git(server["repo"], "rev-parse", "HEAD")
    git(server["repo"], "update-ref", "refs/remotes/origin/main", later)
    done = run(dict(server, baseline=later), "--preflight")
    assert done.returncode != 0 and "release commit must be a descendant of the baseline" in done.stderr
    c1.assert_nothing_changed(dict(server, baseline=later))


def test_refuses_a_head_that_differs_from_the_baseline_env(server) -> None:
    done = run(dict(server, baseline=server["release"]), "--preflight")
    assert done.returncode != 0 and "differs from AEGIS_BASELINE_COMMIT" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_head_on_a_branch(server) -> None:
    c1.git(server["repo"], "checkout", "-q", "-B", "local-main", server["baseline"])
    done = run(server, "--preflight")
    assert done.returncode != 0 and "server HEAD must be detached (found branch local-main)" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_a_baseline_off_the_reviewed_line(server) -> None:
    git = c1.git
    git(server["repo"], "checkout", "-q", "--detach", server["baseline"])
    git(server["repo"], "commit", "-q", "--allow-empty", "-m", "local unreviewed commit")
    local = git(server["repo"], "rev-parse", "HEAD")
    git(server["repo"], "commit", "-q", "--allow-empty", "-m", "release on top")
    release = git(server["repo"], "rev-parse", "HEAD")
    git(server["repo"], "checkout", "-q", "--detach", local)
    git(server["repo"], "update-ref", "refs/remotes/origin/main", server["release"])
    done = run(dict(server, baseline=local, release=release), "--preflight")
    assert done.returncode != 0
    assert "not merged into origin/main" in done.stderr or "not on a reviewed line" in done.stderr
    c1.assert_nothing_changed(dict(server, baseline=local))


def test_refuses_a_modified_installer(server) -> None:
    server["script"].write_text(server["script"].read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    done = run(server, "--preflight")
    assert done.returncode != 0 and "differs from install_frontend_0_12_1.sh in the release commit" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_the_0_12_0_installer_as_the_0_12_1_installer(server) -> None:
    server["script"].write_bytes((ROOT / "install_frontend_0_12_0.sh").read_bytes())
    done = run(server, "--preflight")
    assert done.returncode != 0
    c1.assert_nothing_changed(server)


@pytest.mark.parametrize("dirt", ["untracked", "modified", "staged"])
def test_refuses_a_dirty_worktree(server, dirt) -> None:
    repo = server["repo"]
    if dirt == "untracked":
        (repo / "stray.txt").write_text("x", encoding="utf-8")
    else:
        (repo / "BASELINE").write_text("changed\n", encoding="utf-8")
        if dirt == "staged":
            c1.git(repo, "add", "BASELINE")
    done = run(server, "--preflight")
    assert done.returncode != 0 and "Git worktree must be clean" in done.stderr
    assert c1.git(repo, "rev-parse", "HEAD") == server["baseline"] and not server["backups"].exists()


@pytest.mark.parametrize("override,message", [
    ({"frontend/package.json": published_0_12_0("frontend/package.json")},
     "frontend/package.json in the release commit is not 0.12.1-working"),
    ({"compose.backend.yaml": published_0_12_0("compose.backend.yaml")},
     "does not pin aegis-nexus-frontend:0.12.1-working"),
    ({"compose.backend.yaml": (ROOT / "compose.backend.yaml").read_bytes().replace(b"image: aegis-nexus-api:0.16.2-working", b"image: aegis-nexus-api:0.16.3-working")},
     "does not pin aegis-nexus-api:0.16.2-working"),
])
def test_refuses_a_release_with_wrong_versions(tmp_path, override, message) -> None:
    srv = make_server(tmp_path, release_overrides=override)
    done = run(srv, "--preflight")
    assert done.returncode != 0 and message in done.stderr, done.stderr
    c1.assert_nothing_changed(srv)


@pytest.mark.parametrize("missing", [*STAGE7_FILES, *STAGE6_FILES, *STAGE4_FILES, *STAGE3_FILES, "frontend/src/pages/SimulationRunPage.tsx", CONTRACT,
                                     "README_RELEASE_FRONTEND_0_12_1.md"])
def test_refuses_a_release_without_required_files(tmp_path, missing) -> None:
    srv = make_server(tmp_path, drop=(missing,))
    done = run(srv, "--preflight")
    assert done.returncode != 0 and f"release commit lacks {missing}" in done.stderr, done.stderr
    c1.assert_nothing_changed(srv)


# ------------------------------------------------------------ full installs


def docker_calls(server) -> list[list[str]]:
    return [argv for argv in c1.calls(server) if argv and argv[0] != "curl"]


def assert_api_db_worker_untouched(server) -> None:
    for argv in docker_calls(server):
        if argv[0] == "compose":
            assert "compose.worker.yaml" not in argv and "ml-worker" not in argv, argv
            if "ps" not in argv:
                assert "api" not in argv and "postgres" not in argv, argv
            if "build" in argv or "up" in argv:
                assert argv[-1] == "frontend", argv
        if argv[0] == "exec" and argv[1] == "aegis-api":
            # read-only: the API version and the published OpenAPI, read inside the container
            assert argv[2:4] == ["python", "-c"] and "urlopen" in argv[-1] and "POST" not in argv[-1], argv
        elif argv[0] == "exec":
            assert "-i" not in argv, argv
            assert argv[-1].lstrip().upper().startswith("SELECT"), argv[-1]
        if argv[0] == "tag":
            assert argv[2].startswith("aegis-nexus-frontend:"), argv
        assert argv[0] not in {"rm", "rmi", "stop", "kill", "run", "update"}, argv
    assert state_of(server)["images"]["aegis-api"] == API_IMAGE


def tags(server) -> list[list[str]]:
    return [argv for argv in docker_calls(server) if argv[0] == "tag"]


def test_full_install_upgrades_only_the_frontend(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "INSTALLATION COMPLETE" in out
    assert f"frontend: {NEW_FRONTEND} healthy" in out
    assert f"PASS: HEAD {server['release']} (detached, clean)" in out
    assert "PASS: API container, version 0.16.2-working and OpenAPI unchanged; postgres not recreated" in out
    assert f"PASS: {OLD_FRONTEND} not rebuilt or moved ({RUNNING_ID})" in out
    assert "PASS: 17 routes serve index.html with one set of security headers" in out
    assert "the 0.9.0 Workspace Infrastructure screen, the 0.10.0 map text and minutes, the 0.11.0 language switch, the 0.11.1 translated server messages, the 0.11.2 demo data in EN/KK, the 0.12.0 FIN-1.0 financial screens and the 0.12.1 financial data in the Workspace panel; no stale strings" in out
    assert "PASS: container hardening" in out
    assert "PASS: no aegis-ml-worker container, aegis_worker NOLOGIN" in out
    assert "PASS: migration registry unchanged" in out
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["release"]
    archives = list((server["backups"] / "releases").glob("pre_frontend_0_12_1_*.tar.gz"))
    assert len(archives) == 1 and server["baseline"][:12] in archives[0].name
    assert (archives[0].stat().st_mode & 0o777) == 0o600
    assert f"sha256={hashlib.sha256(archives[0].read_bytes()).hexdigest()}" in out
    t = tags(server)
    # the rollback tag points at the image that actually ran before the install; 0.12.0-working is not moved
    assert len(t) == 1 and t[0][1] == RUNNING_ID and t[0][2].startswith("aegis-nexus-frontend:rollback-pre-0-12-1-"), t
    assert all(OLD_FRONTEND not in argv for argv in t)
    assert_tag_kept(server)
    calls = docker_calls(server)
    builds = [argv for argv in calls if argv[0] == "compose" and "build" in argv]
    ups = [argv for argv in calls if argv[0] == "compose" and "up" in argv]
    assert len(builds) == 1 and builds[0][-2:] == ["--pull", "frontend"]
    assert builds[0][:5] == ["compose", "-f", "compose.yaml", "-f", "compose.backend.yaml"]
    assert len(ups) == 1 and ups[0][-5:] == ["-d", "--no-build", "--force-recreate", "--no-deps", "frontend"]
    # every route was requested, the dynamic risk address included
    requested = {argv[-1].split(":8080", 1)[1] for argv in c1.calls(server) if argv[0] == "curl" and ":8080/" in argv[-1]}
    assert {"/workspace/infrastructure", "/workspace/risks", "/workspace/risks/test-risk-id", "/workspace/simulations/test-run-id"} <= requested
    assert_api_db_worker_untouched(server)


def test_only_select_statements_reach_the_database(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    statements = [argv[-1] for argv in docker_calls(server) if argv[0] == "exec" and argv[1] == "aegis-postgres"]
    assert statements and all(sql.lstrip().upper().startswith("SELECT") for sql in statements), statements


def test_rerun_on_0_12_1_installs_again_without_damaging_the_rollback(server) -> None:
    done = run(server, images={"aegis-api": API_IMAGE, "aegis-frontend": NEW_FRONTEND}, baseline_frontend=NEW_FRONTEND,
               image_ids={OLD_FRONTEND: RUNNING_ID, NEW_FRONTEND: RUNNING_ID})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"Frontend:         {NEW_FRONTEND} (was {NEW_FRONTEND})" in done.stdout
    t = tags(server)
    # a fresh, time-stamped rollback tag; no earlier rollback tag and no 0.12.0-working tag is touched
    assert len(t) == 1 and t[0][2].startswith("aegis-nexus-frontend:rollback-pre-0-12-1-")
    assert all(OLD_FRONTEND not in argv for argv in t)
    assert_tag_kept(server)
    assert_api_db_worker_untouched(server)


def assert_rolled_back(server, done, *, deployed: bool = True) -> None:
    assert done.returncode != 0
    assert "Restoring the baseline frontend image tag" in done.stderr
    if deployed:
        assert "Restoring the baseline frontend container" in done.stderr
        assert state_of(server)["images"]["aegis-frontend"] == OLD_FRONTEND
    else:
        assert "Running containers were not replaced." in done.stderr
    assert "The API, the database and the worker were not changed by this installer." in done.stderr
    assert c1.git(server["repo"], "rev-parse", "HEAD") == server["baseline"]
    t = tags(server)
    assert len(t) == 2 and t[1] == ["tag", t[0][2], OLD_FRONTEND], t
    # the restored 0.12.0-working tag names the image that ran before the install
    assert_tag_kept(server)
    assert list((server["backups"] / "releases").glob("pre_frontend_0_12_1_*.tar.gz"))
    assert_api_db_worker_untouched(server)


def test_failed_build_rolls_back(server) -> None:
    done = run(server, build_fails=True)
    assert "simulated build failure" in done.stderr
    assert_rolled_back(server, done, deployed=False)


def test_failed_deploy_rolls_back_to_0_12_0(server) -> None:
    done = run(server, deploy_fails=True)
    assert "simulated deploy failure" in done.stderr
    assert_rolled_back(server, done)


def test_wrong_running_image_rolls_back(server) -> None:
    done = run(server, deployed_image="aegis-nexus-frontend:unexpected")
    assert f"aegis-frontend does not run {NEW_FRONTEND}" in done.stderr
    assert_rolled_back(server, done)


def test_a_build_that_moves_the_0_12_0_tag_rolls_back_and_restores_it(server) -> None:
    done = run(server, build_moves_baseline_tag=True)
    assert f"the build moved {OLD_FRONTEND}" in done.stderr
    assert_rolled_back(server, done, deployed=False)


@pytest.mark.parametrize("bundle,message", [
    (OUTDATED_BUNDLE, "frontend bundle lacks Потенциально затрагиваемых активов (not the 0.10.0 client)"),
    (NO_I18N_BUNDLE, "frontend bundle lacks aegis.lang (not the 0.11.0 RU/EN/KK client)"),
    (NO_PROBLEMS_BUNDLE, "frontend bundle lacks Текст сервера (not the 0.11.1 client with translated server messages)"),
    (GOOD_BUNDLE.replace("Сервер мәтіні", "Мәтін"), "frontend bundle lacks Сервер мәтіні (not the 0.11.1 client with translated server messages)"),
    (GOOD_BUNDLE.replace("Не удалось войти", "Вход не удался"), "frontend bundle lacks Не удалось войти (not the 0.11.1 client with translated server messages)"),
    (GOOD_BUNDLE.replace("Міндетті өріс", "Өріс керек"), "frontend bundle lacks Міндетті өріс (not the 0.11.1 client with translated server messages)"),
    (NO_DEMO_BUNDLE, "frontend bundle lacks Төлем сервисі (not the 0.11.2 client with translated demo data)"),
    (GOOD_BUNDLE.replace("Data centre power failure halts most of the environment", "Power failure"), "frontend bundle lacks Data centre power failure halts most of the environment (not the 0.11.2 client with translated demo data)"),
    (GOOD_BUNDLE.replace("ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады", "ДОД электр қоректенуі"), "frontend bundle lacks ДОД электр қоректенуінің істен шығуы контурдың көп бөлігін тоқтатады (not the 0.11.2 client with translated demo data)"),
    (NO_FIN_BUNDLE, "frontend bundle lacks Ущерб по бизнес-сервисам (not the 0.12.0 client with the FIN-1.0 financial screens)"),
    (NO_WSFIN_BUNDLE, "frontend bundle lacks Финансовые последствия (not the 0.12.1 client with financial data in the Workspace panel)"),
    (GOOD_BUNDLE.replace("Денежная оценка рисков", "Оценка рисков"), "frontend bundle lacks Денежная оценка рисков (not the 0.12.1 client with financial data in the Workspace panel)"),
    (GOOD_BUNDLE.replace("Money view of risks", "Risks"), "frontend bundle lacks Money view of risks (not the 0.12.1 client with financial data in the Workspace panel)"),
    (GOOD_BUNDLE.replace("Тәуекелдердің ақшалай бағасы", "Тәуекел бағасы"), "frontend bundle lacks Тәуекелдердің ақшалай бағасы (not the 0.12.1 client with financial data in the Workspace panel)"),
    (GOOD_BUNDLE.replace("Шаралар экономикасы", "Шаралар"), "frontend bundle lacks Шаралар экономикасы (not the 0.12.0 client with the FIN-1.0 financial screens)"),
    (GOOD_BUNDLE.replace("Economics of security controls", "Economics"), "frontend bundle lacks Economics of security controls (not the 0.12.0 client with the FIN-1.0 financial screens)"),
    (GOOD_BUNDLE.replace("English", "Англ"), "frontend bundle lacks English (not the 0.11.0 RU/EN/KK client)"),
    (GOOD_BUNDLE.replace("Interface language", "Language"), "frontend bundle lacks Interface language (not the 0.11.0 RU/EN/KK client)"),
    (GOOD_BUNDLE.replace("Интерфейс тілі", "Тіл"), "frontend bundle lacks Интерфейс тілі (not the 0.11.0 RU/EN/KK client)"),
    (NO_INFRA_BUNDLE, "frontend bundle lacks /workspace/infrastructure (not the 0.9.0 Workspace Infrastructure client)"),
    (GOOD_BUNDLE.replace("Целевое RTO", "RTO"), "frontend bundle lacks Целевое RTO (not the 0.10.0 client)"),
    (GOOD_BUNDLE.replace("рассчитывается", "считается"), "frontend bundle lacks не рассчитывается (not the 0.10.0 client)"),
    (OLD_IMPACT_BUNDLE, "frontend bundle still contains the stale string При отказе пострадают "),
    (GOOD_BUNDLE.replace("Название актива недоступно", "Неизвестный актив"), "frontend bundle lacks Название актива недоступно (not the 0.9.0 Workspace Infrastructure client)"),
    (BASE_0_6_1 + STAGE2 + STAGE4 + STAGE5 + STAGE6 + STAGE7 + STAGE8,"frontend bundle lacks /workspace/risks (not the 0.8.0 Workspace Stage 3 client)"),
    (GOOD_BUNDLE.replace("Затронутые активы", "Активы"), "frontend bundle lacks Затронутые активы (not the 0.8.0 Workspace Stage 3 client)"),
    (GOOD_BUNDLE.replace("Открыть в Технической консоли", "В консоль"), "frontend bundle lacks Открыть в Технической консоли"),
    (PRE_FIX_BUNDLE, "frontend bundle still contains the stale string уровень риска высокий."),
    (STALE_BUNDLE, "frontend bundle still contains the stale string Обновите frontend"),
    (GOOD_BUNDLE.replace("Краткий вывод", "Итог"), "frontend bundle lacks Краткий вывод (not the 0.7.0 Workspace Stage 2 client)"),
    (GOOD_BUNDLE.replace("OpenAPI сборки frontend", "OpenAPI"), "frontend bundle lacks OpenAPI сборки frontend (not the 0.6.1 client)"),
])
def test_bundle_problems_roll_back(server, bundle, message) -> None:
    done = run(server, bundle=bundle)
    assert message in done.stderr, done.stderr
    assert_rolled_back(server, done)


@pytest.mark.parametrize("changes,message", [
    ({"missing_routes": ["/workspace/risks/test-risk-id"]}, "frontend route /workspace/risks/test-risk-id does not answer 200"),
    ({"missing_routes": ["/workspace/infrastructure"]}, "frontend route /workspace/infrastructure does not answer 200"),
    ({"not_spa_routes": ["/workspace/risks"]}, "frontend route /workspace/risks does not serve index.html"),
    ({"duplicate_header_routes": ["/workspace/risks"]}, "frontend route /workspace/risks: X-Frame-Options missing or duplicated"),
    ({"server_header": "Server: nginx/1.27.3"}, "frontend discloses the server version"),
    ({"after_deploy": {"container_ids": {"aegis-api": "aegis-api-new-id"}}}, "the API container was recreated"),
    ({"after_deploy": {"container_ids": {"aegis-postgres": "aegis-postgres-new-id"}}}, "the postgres container was recreated"),
    ({"after_deploy": {"api_version": "0.16.3-working"}}, "API version changed"),
    ({"after_deploy": {"openapi": {**OPENAPI, "paths": {}}}}, "published OpenAPI changed"),
    ({"after_deploy": {"registered": [*REGISTERED, "0015"]}}, "the migration registry changed"),
    ({"after_deploy": {"worker_container": "running"}}, "a aegis-ml-worker container exists"),
])
def test_runtime_check_failures_roll_back(server, changes, message) -> None:
    done = run(server, **changes)
    assert message in done.stderr, done.stderr
    assert_rolled_back(server, done)


# ----------------------------------------- contract 0.23.0 and the HTTPS edge layout


def test_refuses_an_api_that_still_serves_the_old_contract(server) -> None:
    # The version label is the same (0.16.2-working) before and after the backend rollout: only the contract tells.
    old = json.loads(json.dumps(OPENAPI))
    old["info"]["version"] = "0.16.0-working"
    done = run(server, "--preflight", openapi=old, api_version="0.16.2-working")
    assert done.returncode != 0
    assert "published OpenAPI is 0.16.0-working; frontend 0.12.1 is built against 0.23.0-working" in done.stderr
    assert "install the backend first (run install_backend_0_23_0.sh, then this installer" in done.stderr
    c1.assert_nothing_changed(server)


def test_refuses_an_api_with_the_right_contract_version_but_another_document(server) -> None:
    other = json.loads(json.dumps(OPENAPI))
    other["paths"].pop(next(iter(other["paths"])))
    done = run(server, "--preflight", openapi=other)
    assert done.returncode != 0 and f"differs from {CONTRACT} of the release" in done.stderr
    c1.assert_nothing_changed(server)


def test_the_api_is_read_inside_its_container_and_never_through_a_port(server) -> None:
    done = run(server, "--preflight")
    assert done.returncode == 0, done.stdout + done.stderr
    execs = [argv for argv in docker_calls(server) if argv[:3] == ["exec", "aegis-api", "python"]]
    assert execs and any("openapi.json" in argv[-1] for argv in execs) and any("v1/version" in argv[-1] for argv in execs)
    assert not [argv for argv in c1.calls(server) if argv[0] == "curl"], "preflight must not need a published port"


EDGE_ENV = ("POSTGRES_DB=aegis_nexus\nPOSTGRES_USER=aegis_db_owner\nAEGIS_PUBLIC_HOSTNAME=aegis.lan\n"
            "AEGIS_EDGE_MODE=https\nAEGIS_EDGE_BIND_IPV4=192.168.1.192\nAEGIS_EDGE_HSTS_MAX_AGE=0\n")


@pytest.fixture
def edge_server(tmp_path):
    srv = make_server(tmp_path)
    (srv["repo"] / ".env").write_text(EDGE_ENV, encoding="utf-8")
    state = state_of(srv)
    state["edge"] = True
    srv["state"].write_text(json.dumps(state), encoding="utf-8")
    return srv


def test_edge_layout_is_detected_and_the_overlay_joins_every_compose_call(edge_server) -> None:
    done = run(edge_server, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "layout: HTTPS edge (aegis-edge, https://aegis.lan, compose.cloud.yaml overlay)" in done.stdout
    assert "docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml build --pull frontend" in done.stdout
    assert "-f compose.cloud.yaml up -d --no-build --force-recreate --no-deps frontend" in done.stdout
    c1.assert_nothing_changed(edge_server)


def test_edge_full_install_checks_the_frontend_by_its_container_address_and_the_site_through_the_edge(edge_server) -> None:
    done = run(edge_server)
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert "frontend checked at http://172.18.0.5:8080" in out
    assert "PASS: https://aegis.lan/ serves the new index.html, API 0.16.2-working through the edge; edge container not recreated" in out
    assert "Next: open https://aegis.lan/ and run the manual checks" in out
    curls = [argv for argv in c1.calls(edge_server) if argv[0] == "curl"]
    assert not [c for c in curls if "192.168.1.192:8080" in c[-1]], "no published frontend port exists on the edge stand"
    https = [c for c in curls if c[-1].startswith("https://")]
    assert https and all("--resolve" in c and "aegis.lan:443:192.168.1.192" in c for c in https)
    assert {c[-1] for c in https} == {"https://aegis.lan/", "https://aegis.lan/api/v1/version"}
    compose_calls = [argv for argv in docker_calls(edge_server) if argv[0] == "compose" and ("build" in argv or "up" in argv)]
    assert len(compose_calls) == 2 and all(argv[1:7] == ["-f", "compose.yaml", "-f", "compose.backend.yaml", "-f", "compose.cloud.yaml"] for argv in compose_calls)
    # the edge is never recreated, stopped or tagged
    assert not [argv for argv in docker_calls(edge_server) if "aegis-edge" in argv and argv[0] != "inspect" and argv[0] != "ps"]
    assert_api_db_worker_untouched(edge_server)


def test_edge_failed_deploy_rolls_back_with_the_overlay(edge_server) -> None:
    done = run(edge_server, deploy_fails=True)
    assert "simulated deploy failure" in done.stderr
    assert_rolled_back(edge_server, done)
    ups = [argv for argv in docker_calls(edge_server) if argv[0] == "compose" and "up" in argv]
    assert len(ups) == 2 and all("compose.cloud.yaml" in argv for argv in ups), ups


@pytest.mark.parametrize("changes,message", [
    ({"edge_old_index": True}, "https://aegis.lan/ does not serve the new index.html"),
    ({"edge_down": True}, "https://aegis.lan/ does not serve the new index.html"),
    ({"edge_api_version": "0.15.1-working"}, "API through the edge reports 0.15.1-working"),
    ({"after_deploy": {"container_ids": {"aegis-edge": "aegis-edge-new-id"}}}, "the edge container was recreated"),
])
def test_edge_check_failures_roll_back(edge_server, changes, message) -> None:
    done = run(edge_server, **changes)
    assert message in done.stderr, done.stderr
    assert_rolled_back(edge_server, done)


def test_edge_must_be_healthy_before_the_install(edge_server) -> None:
    done = run(edge_server, "--preflight", health={"aegis-edge": "unhealthy"})
    assert done.returncode != 0 and "aegis-edge is not healthy" in done.stderr
    c1.assert_nothing_changed(edge_server)


@pytest.mark.parametrize("env,message", [
    ("POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_EDGE_MODE=https\n", "AEGIS_PUBLIC_HOSTNAME is not set in .env"),
    ("POSTGRES_DB=a\nPOSTGRES_USER=b\nAEGIS_PUBLIC_HOSTNAME=aegis.lan\nAEGIS_EDGE_MODE=bootstrap\n", "AEGIS_EDGE_MODE in .env is not https"),
])
def test_edge_needs_its_env(edge_server, env, message) -> None:
    (edge_server["repo"] / ".env").write_text(env, encoding="utf-8")
    done = run(edge_server, "--preflight")
    assert done.returncode != 0 and message in done.stderr
    c1.assert_nothing_changed(edge_server)


def test_lan_layout_never_touches_the_edge(server) -> None:
    done = run(server)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "layout: LAN, published frontend port 192.168.1.192:8080" in done.stdout
    assert not [c for c in c1.calls(server) if c[0] == "curl" and c[-1].startswith("https://")]
    assert not [argv for argv in docker_calls(server) if argv[0] == "compose" and "compose.cloud.yaml" in argv]
