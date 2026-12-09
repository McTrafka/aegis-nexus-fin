#!/usr/bin/env python3
"""Идемпотентное наполнение чистого стенда AEGIS NEXUS синтетическим демо через публичный API.

Воспроизводит то демо, которое показывает стенд aegis-fin (данные — examples/demo/demo_seed.json), чтобы
после него заработал scripts/fin_demo_parameters.py. Шаги (каждый ищет объект по имени/коду; повторный запуск
ничего не создаёт и не пишет):
  1. модель «Демо-контур…» (AEGIS-DEMO-INFRA-1.0): импорт JSON (POST /imports → validate → commit),
     затем validate → submit → publish;
  2. сценарии (создание версии и публикация);
  3. наборы параметров (создание и публикация);
  4. меры защиты и набор мер (создание и публикация);
  5. риски DEMO-R01…R04: исходный запуск Монте-Карло без мер, риск, начальная оценка, одно действие по ответу.

Все шаги выполняет один пользователь с ролью Admin (в контракте 0.23.0 публикация не требует второго
пользователя: правила «четырёх глаз» нет). Только синтетические данные, секретов в репозитории нет.

Учётные данные — только из окружения (AEGIS_USERNAME, AEGIS_PASSWORD) или из файла --credentials-file
(строки KEY=VALUE или export KEY=VALUE, права не шире 0600; значения из файла перекрывают окружение).
Только urllib стандартной библиотеки.

  export AEGIS_USERNAME=... AEGIS_PASSWORD=...
  python scripts/demo_seed.py --base-url https://fin.aegis.lan --ca-file ca.pem --dry-run
  python scripts/demo_seed.py --base-url https://fin.aegis.lan --ca-file ca.pem
  python scripts/fin_demo_parameters.py --base-url https://fin.aegis.lan --ca-file ca.pem   # затем FIN-1.0
"""

from __future__ import annotations

import argparse
from hashlib import sha256
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import secrets
import ssl
import stat
import sys
import time
from typing import Any
import urllib.error
import urllib.request

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "examples" / "demo" / "demo_seed.json"
PAGE = 200
TERMINAL = {"completed", "failed", "cancelled"}
KEY_PREFIX = "aegis-demo-seed-v1-"
UNCHANGED = "без изменений"
IMPORT_NAME = "demo_infrastructure.json"


class SeedError(Exception):
    pass


class TransientError(SeedError):
    """Сбой связи или HTTP 5xx: чтение можно повторить."""


class Client:
    def __init__(self, base_url: str, ca_file: str | None = None, insecure_http: bool = False):
        if not base_url.startswith("https://") and not (insecure_http and base_url.startswith("http://")):
            raise SeedError("--base-url должен начинаться с https:// (учётные данные нельзя передавать по http)")
        self.base = base_url.rstrip("/")
        self.cookie = ""
        self.csrf = ""
        self.context = None
        if ca_file:
            if not Path(ca_file).is_file():
                raise SeedError(f"файл CA не найден: {ca_file}")
            try:
                self.context = ssl.create_default_context(cafile=ca_file)
            except (ssl.SSLError, OSError) as exc:
                raise SeedError(f"файл CA не читается: {ca_file}: {exc}") from exc

    def call(self, method: str, path: str, body=None, headers: dict[str, str] | None = None, raw: bytes | None = None):
        sent = {"Accept": "application/json", **(headers or {})}
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        if self.cookie:
            sent["Cookie"] = self.cookie
            if method != "GET":
                sent["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(self.base + path, data=data, headers=sent, method=method)
        try:
            try:
                with urllib.request.urlopen(request, timeout=60, context=self.context) as response:
                    status, hdrs, content = response.status, response.headers, response.read()
            except urllib.error.HTTPError as exc:
                status, hdrs, content = exc.code, exc.headers, exc.read()
        except urllib.error.URLError as exc:
            raise TransientError(f"нет связи со стендом: {exc.reason}") from exc
        except (TimeoutError, ssl.SSLError, OSError) as exc:
            raise TransientError(f"нет связи со стендом: {exc}") from exc
        try:
            payload = json.loads(content.decode()) if content else None
        except ValueError:
            payload = None
        return status, hdrs, payload

    def login(self, username: str, password: str) -> None:
        status, hdrs, _ = self.call("POST", "/api/v1/auth/login", {"username": username, "password": password})
        if status != 204:
            raise SeedError(f"вход не выполнен (HTTP {status})")
        cookies = SimpleCookie()
        for header in hdrs.get_all("Set-Cookie") or []:
            cookies.load(header)
        if "aegis_session" not in cookies or "aegis_csrf" not in cookies:
            raise SeedError("в ответе нет cookie сессии/CSRF")
        self.cookie = "; ".join(f"{k}={m.value}" for k, m in cookies.items())
        self.csrf = cookies["aegis_csrf"].value

    def get(self, path: str):
        status, _, body = self.call("GET", path)
        if status != 200:
            error = TransientError if status >= 500 else SeedError
            raise error(f"GET {path.split('?')[0]}: HTTP {status}{_problem(body)}")
        return body

    def send(self, method: str, path: str, body: dict | None, *, ok=(200, 201), headers=None, raw=None,
             full: bool = False):
        status, hdrs, payload = self.call(method, path, body, headers, raw)
        if status not in ok:
            raise SeedError(f"{method} {path}: HTTP {status}{_problem(payload)}")
        return (payload, hdrs) if full else payload

    def get_all(self, path: str) -> list[dict]:
        items: list[dict] = []
        offset = 0
        joiner = "&" if "?" in path else "?"
        while True:
            page = self.get(f"{path}{joiner}limit={PAGE}&offset={offset}")
            items.extend(page["items"])
            offset += PAGE
            if offset >= page["total"] or not page["items"]:
                return items


def _problem(body) -> str:
    if isinstance(body, dict) and body.get("code"):
        return f" ({body['code']}: {body.get('detail', '')})"
    return ""


def etag_of(headers) -> str:
    """ETag из ответа; нет — «*» (сервер принимает его в If-Match)."""
    return (headers.get("ETag") if headers is not None else None) or "*"


def multipart_file(name: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----AegisNexus" + secrets.token_hex(12)
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
            "Content-Type: application/json\r\n\r\n").encode()
    return head + content + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


class Tally:
    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self.created = 0
        self.unchanged = 0

    def make(self, label: str, what: str = "создан") -> bool:
        """Учесть объект, которого нет. True — запись нужно выполнить."""
        self.created += 1
        print(f"  {label}: " + (f"будет выполнено: {what} (dry-run, запись не выполнена)" if self.dry_run else what))
        return not self.dry_run

    def keep(self, label: str, note: str = UNCHANGED) -> None:
        self.unchanged += 1
        print(f"  {label}: {note}")


def pick(items: list[dict], name: str, **match) -> dict | None:
    """Опубликованная (иначе черновая) последняя версия объекта по имени; архивные не берём."""
    candidates = [i for i in items if i.get("name") == name and i.get("status") != "archived"
                  and all(i.get(k) == v for k, v in match.items())]
    published = [i for i in candidates if i.get("status") == "published"]
    pool = published or candidates
    return max(pool, key=lambda i: i.get("version_no", 0)) if pool else None


# ---------------------------------------------------------------------------------------- data


def validate_data(data: dict) -> None:
    """Ссылки файла данных друг на друга — до первой записи."""
    try:
        infra = data["infrastructure"]
        components = {c["external_key"] for c in infra["components"]}
        controls = {c["key"] for c in data["protective_controls"]}
        scenarios = {s["name"] for s in data["scenarios"]}
        param_sets = {p["name"] for p in data["parameter_sets"]}
        problems = []
        for scenario in data["scenarios"]:
            problems += [f"сценарий «{scenario['name']}»: нет компонента {s['component']}"
                         for s in scenario["seeds"] if s["component"] not in components]
        for control_set in data["control_sets"]:
            for effect in control_set["effects"]:
                if effect["component"] not in components:
                    problems.append(f"набор мер «{control_set['name']}»: нет компонента {effect['component']}")
                if effect["control"] not in controls:
                    problems.append(f"набор мер «{control_set['name']}»: нет меры {effect['control']}")
        for risk in data["risks"]:
            if risk["scenario"] not in scenarios:
                problems.append(f"риск {risk['code']}: нет сценария «{risk['scenario']}»")
            problems += [f"риск {risk['code']}: нет компонента {a}" for a in risk["assets"] if a not in components]
        if data["demo_runs"]["monte_carlo_parameter_set_name"] not in param_sets:
            problems.append("demo_runs.monte_carlo_parameter_set_name: нет такого набора параметров")
    except (KeyError, TypeError) as exc:
        raise SeedError(f"неожиданный формат файла данных: {exc!r}") from exc
    if problems:
        raise SeedError("файл данных: " + "; ".join(problems))


# ---------------------------------------------------------------------------------------- step 1


def step_model(client: Client, data: dict, tally: Tally) -> dict | None:
    """Модель: импорт и публикация. None — в dry-run модели ещё нет."""
    infra = data["infrastructure"]
    name = infra["model"]["name"]
    print("Шаг 1. Модель инфраструктуры")
    model = pick(client.get_all("/api/v1/models"), name)
    label = f"модель «{name}»"
    if model is None:
        if not tally.make(label, "импортирована и опубликована"):
            return None
        model = import_model(client, infra)
        publish_model(client, model)
        return {**model, "status": "published"}
    if model["status"] == "published":
        tally.keep(label, f"{UNCHANGED} (версия {model['version_no']}, опубликована)")
        return model
    if not tally.make(label, f"опубликована (была в статусе {model['status']})"):
        return model
    publish_model(client, model)
    return {**model, "status": "published"}


def import_model(client: Client, infra: dict) -> dict:
    content = json.dumps(infra, ensure_ascii=False).encode()
    raw, content_type = multipart_file(IMPORT_NAME, content)
    uploaded = client.send("POST", "/api/v1/imports", None, ok=(201,), raw=raw,
                           headers={"Content-Type": content_type})
    import_id = uploaded["import_id"]
    checked = client.send("POST", f"/api/v1/imports/{import_id}/validate", None, ok=(200, 202))
    if checked.get("validation_status") != "valid":
        raise SeedError(f"импорт не прошёл проверку: проблем {checked.get('issue_count')} "
                        f"(отчёт: GET /api/v1/imports/{import_id}/preview)")
    committed = client.send("POST", f"/api/v1/imports/{import_id}/commit", None, ok=(200, 201))
    return {"id": committed["model_id"], "status": committed.get("model_status", "draft"), "version_no": 1}


def publish_model(client: Client, model: dict) -> None:
    model_id = model["id"]
    status = model["status"]
    path = f"/api/v1/models/{model_id}"
    etag = "*"
    if status == "draft":
        report, headers = client.send("POST", f"{path}/validate", {}, full=True)
        if (report or {}).get("status") != "valid":
            raise SeedError("модель не прошла проверку перед публикацией: " + json.dumps(report, ensure_ascii=False))
        _, headers = client.send("POST", f"{path}/submit", {}, headers={"If-Match": etag_of(headers)}, full=True)
        etag = etag_of(headers)
    elif status != "validating":
        raise SeedError(f"модель в статусе {status}: опубликовать нельзя")
    client.send("POST", f"{path}/publish", {}, headers={"If-Match": etag})


# ---------------------------------------------------------------------------------------- step 2-4


def step_scenarios(client: Client, data: dict, model_id: str | None, components: dict[str, str],
                   tally: Tally) -> dict[str, dict]:
    print("Шаг 2. Сценарии")
    existing = [s for s in client.get_all("/api/v1/scenarios") if model_id and s["model_id"] == model_id]
    result: dict[str, dict] = {}
    for scenario in data["scenarios"]:
        label = f"сценарий «{scenario['name']}»"
        found = pick(existing, scenario["name"])
        if found is not None and found["status"] == "published":
            tally.keep(label)
            result[scenario["name"]] = found
            continue
        if not tally.make(label, "создан и опубликован" if found is None else "опубликован"):
            continue
        version = found
        etag = "*"
        if version is None:
            body = {"name": scenario["name"], "description": scenario.get("description"), "model_id": model_id,
                    "seeds": [{"component_id": components[s["component"]], "initial_state": s["initial_state"],
                               "start_step": s.get("start_step", 0),
                               "initial_failure_probability": s.get("initial_failure_probability")}
                              for s in scenario["seeds"]]}
            version, headers = client.send("POST", "/api/v1/scenarios", body, ok=(201,), full=True)
            etag = etag_of(headers)
        client.send("POST", f"/api/v1/scenarios/{version['scenario_id']}/versions/{version['version_id']}/publish",
                    {}, headers={"If-Match": etag})
        result[scenario["name"]] = {**version, "status": "published"}
    return result


def step_parameter_sets(client: Client, data: dict, model_id: str | None, tally: Tally) -> dict[str, dict]:
    print("Шаг 3. Наборы параметров")
    existing = [p for p in client.get_all("/api/v1/parameter-sets") if model_id and p["model_id"] == model_id]
    result: dict[str, dict] = {}
    for item in data["parameter_sets"]:
        label = f"набор параметров «{item['name']}»"
        found = pick(existing, item["name"])
        if found is not None and found["status"] == "published":
            tally.keep(label)
            result[item["name"]] = found
            continue
        if not tally.make(label, "создан и опубликован" if found is None else "опубликован"):
            continue
        created, etag = found, "*"
        if created is None:
            body = {"model_id": model_id, "name": item["name"], "mode": item["mode"], "max_steps": item["max_steps"],
                    "step_duration_minutes": item["step_duration_minutes"]}
            if item.get("monte_carlo_iterations") is not None:
                body["monte_carlo_iterations"] = item["monte_carlo_iterations"]
            created, headers = client.send("POST", "/api/v1/parameter-sets", body, ok=(201,), full=True)
            etag = etag_of(headers)
        client.send("POST", f"/api/v1/parameter-sets/{created['id']}/publish", {}, headers={"If-Match": etag})
        result[item["name"]] = {**created, "status": "published"}
    return result


def step_controls(client: Client, data: dict, model_id: str | None, components: dict[str, str],
                  tally: Tally) -> None:
    print("Шаг 4. Меры защиты и набор мер")
    published: dict[str, dict] = {}
    existing = client.get_all("/api/v1/protective-controls")
    for control in data["protective_controls"]:
        label = f"мера «{control['name']}»"
        found = pick(existing, control["name"])
        if found is not None and found["status"] == "published":
            tally.keep(label)
            published[control["key"]] = found
            continue
        if not tally.make(label, "создана и опубликована" if found is None else "опубликована"):
            continue
        created, etag = found, "*"
        if created is None:
            created, headers = client.send("POST", "/api/v1/protective-controls",
                                           {k: control.get(k) for k in ("name", "control_type", "description")},
                                           ok=(201,), full=True)
            etag = etag_of(headers)
        client.send("POST", f"/api/v1/protective-controls/{created['id']}/publish", {}, headers={"If-Match": etag})
        published[control["key"]] = created
    sets = [s for s in client.get_all("/api/v1/control-sets") if model_id and s["model_id"] == model_id]
    for item in data["control_sets"]:
        label = f"набор мер «{item['name']}»"
        found = pick(sets, item["name"])
        if found is not None and found["status"] == "published":
            tally.keep(label)
            continue
        if not tally.make(label, "создан и опубликован" if found is None else "опубликован"):
            continue
        created, etag = found, "*"
        if created is None:
            body = {"model_id": model_id, "name": item["name"], "effects": [
                {"protective_control_id": published[e["control"]]["id"], "target_type": "component",
                 "target_id": components[e["component"]], "parameter_name": e["parameter_name"],
                 "multiplier": e["multiplier"]} for e in item["effects"]]}
            created, headers = client.send("POST", "/api/v1/control-sets", body, ok=(201,), full=True)
            etag = etag_of(headers)
        client.send("POST", f"/api/v1/control-sets/{created['id']}/publish", {}, headers={"If-Match": etag})


# ---------------------------------------------------------------------------------------- step 5


def run_key(body: dict, suffix: str) -> str:
    document = {"run": body, "suffix": suffix}
    return KEY_PREFIX + sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:48]


def wait_run(client: Client, run_id: str, label: str, timeout: float, poll: float) -> dict:
    deadline = time.monotonic() + timeout
    failures = 0
    while True:
        try:
            run = client.get(f"/api/v1/simulation-runs/{run_id}")
            failures = 0
        except TransientError:
            failures += 1
            if failures > 3:
                raise
            continue
        if run["status"] in TERMINAL:
            if run["status"] != "completed":
                raise SeedError(f"запуск «{label}» завершился со статусом {run['status']} "
                                "(повторите с другим --run-key-suffix после устранения причины)")
            return run
        if time.monotonic() > deadline:
            raise SeedError(f"запуск «{label}» не завершился за {int(timeout)} с (статус {run['status']})")
        time.sleep(poll)


def step_risks(client: Client, data: dict, model_id: str | None, components: dict[str, str],
               scenarios: dict[str, dict], param_sets: dict[str, dict], tally: Tally, *, timeout: float,
               poll: float, suffix: str) -> None:
    print("Шаг 5. Риски: исходный запуск, оценка, действие")
    by_code = {r["code"]: r for r in client.get_all("/api/v1/risks")}
    cfg = data["demo_runs"]
    for item in data["risks"]:
        code = item["code"]
        risk = by_code.get(code)
        need_assessment = risk is None or not risk.get("assessment_count")
        need_action = risk is None or not risk.get("action_count")
        if risk is not None and not (need_assessment or need_action):
            tally.keep(f"риск {code}")
            continue
        what = "создан с оценкой и действием" if risk is None else "дополнен недостающей оценкой/действием"
        if not tally.make(f"риск {code}", what):
            continue
        if risk is None:
            scenario = scenarios[item["scenario"]]
            params = param_sets[cfg["monte_carlo_parameter_set_name"]]
            body = {"scenario_version_id": scenario["version_id"], "parameter_set_version_id": params["id"],
                    "control_set_id": None, "master_seed": cfg["master_seed"],
                    "iterations": params["monte_carlo_iterations"], "include_trace": True}
            accepted = client.send("POST", "/api/v1/simulation-runs", body, ok=(200, 201, 202),
                                   headers={"Idempotency-Key": run_key(body, suffix)})
            wait_run(client, accepted["run_id"], f"{code}: {item['scenario']}", timeout, poll)
            risk = client.send("POST", "/api/v1/risks", {
                "code": code, "title": item["title"], "description": item["description"],
                "category": item["category"], "model_id": model_id, "source_run_id": accepted["run_id"],
                "asset_ids": [components[a] for a in item["assets"]]}, ok=(201,))
        if need_assessment:
            client.send("POST", f"/api/v1/risks/{risk['id']}/assessments", item["assessment"], ok=(201,))
        if need_action:
            client.send("POST", f"/api/v1/risks/{risk['id']}/actions", item["action"], ok=(201,))


# ---------------------------------------------------------------------------------------- main


def run(client: Client, data: dict, dry_run: bool, *, timeout: float = 1800, poll: float = 3,
        suffix: str = "") -> int:
    validate_data(data)
    tally = Tally(dry_run)
    model = step_model(client, data, tally)
    model_id = model["id"] if model else None
    components: dict[str, str] = {}
    if model_id:
        components = {c["external_key"]: c["id"]
                      for c in client.get_all(f"/api/v1/models/{model_id}/components")}
        missing = sorted({c["external_key"] for c in data["infrastructure"]["components"]} - set(components))
        if missing:
            raise SeedError("в модели нет компонентов демо: " + ", ".join(missing)
                            + ". Эта версия модели не из demo_seed.json — архивируйте её и повторите запуск")
    scenarios = step_scenarios(client, data, model_id, components, tally)
    param_sets = step_parameter_sets(client, data, model_id, tally)
    step_controls(client, data, model_id, components, tally)
    step_risks(client, data, model_id, components, scenarios, param_sets, tally, timeout=timeout, poll=poll,
               suffix=suffix)
    prefix = "План (dry-run)" if dry_run else "Итог"
    print(f"{prefix}: создано {tally.created}, без изменений {tally.unchanged}")
    if not dry_run:
        print("Дальше: python scripts/fin_demo_parameters.py (финансовые параметры FIN-1.0)")
    return 0


def read_credentials(path: str | None) -> tuple[str | None, str | None]:
    username, password = os.environ.get("AEGIS_USERNAME"), os.environ.get("AEGIS_PASSWORD")
    if path:
        file = Path(path)
        try:
            mode = file.stat().st_mode
        except OSError as exc:
            raise SeedError(f"файл учётных данных недоступен: {exc}") from exc
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise SeedError(f"файл учётных данных {path} доступен группе/другим: выполните chmod 600")
        for line in file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            key, _, value = line.partition("=")
            key = key.strip()
            if key == "AEGIS_USERNAME" and value:
                username = value.strip().strip("'\"")
            elif key == "AEGIS_PASSWORD" and value:
                password = value.strip().strip("'\"")
    return username, password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Идемпотентное наполнение чистого стенда синтетическим демо (модель, "
                                                 "сценарии, параметры, меры, риски). Учётные данные — "
                                                 "AEGIS_USERNAME/AEGIS_PASSWORD или --credentials-file.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", default=None, help="по умолчанию AEGIS_USERNAME или admin")
    parser.add_argument("--credentials-file", default=None, help="файл KEY=VALUE с AEGIS_USERNAME/AEGIS_PASSWORD (0600)")
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dry-run", action="store_true", help="только прочитать и напечатать план")
    parser.add_argument("--ca-file", default=None, help="файл CA для https со своим центром сертификации")
    parser.add_argument("--run-timeout", type=float, default=1800, help="ожидание одного запуска, секунд")
    parser.add_argument("--insecure-http", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--poll-interval", type=float, default=3, help=argparse.SUPPRESS)
    parser.add_argument("--run-key-suffix", default="", help="изменить ключи запусков (после неудачного запуска)")
    args = parser.parse_args(argv)
    try:
        username, password = read_credentials(args.credentials_file)
        username = args.username or username or "admin"
        if not password:
            raise SeedError("задайте пароль в AEGIS_PASSWORD или в --credentials-file")
        try:
            data = json.loads(Path(args.data).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SeedError(f"не удалось прочитать {args.data}: {exc}") from exc
        client = Client(args.base_url, args.ca_file, args.insecure_http)
        client.login(username, password)
        return run(client, data, args.dry_run, timeout=args.run_timeout, poll=args.poll_interval,
                   suffix=args.run_key_suffix)
    except SeedError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError) as exc:
        print(f"ОШИБКА: неожиданный формат данных/ответа: {exc!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
