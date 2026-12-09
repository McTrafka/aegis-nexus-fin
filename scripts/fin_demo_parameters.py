#!/usr/bin/env python3
"""Идемпотентная подготовка демо-стенда FIN-1.0 через API (только синтетические данные).

Шаги (каждый повторный запуск ничего не меняет, если данные уже на месте):
  1. финансовые параметры пяти сервисов демо-модели и стоимость наборов мер (examples/fin/demo_financials.json);
  2. свежие запуски по главному демо-сценарию: детерминированный без мер и с мерами (одни параметры и seed —
     пара для сравнения «без мер / с мерами», ROSI) и Монте-Карло без мер (по умолчанию 1000 итераций);
  3. демо-риски (DEMO-R01…), чьи запуски сделаны до FIN-1.0, перепривязываются (PATCH source_run_id,
     контракт 0.23.0) к повторному запуску с теми же входами — так у них появляется ALE. Оценки рисков
     не меняются.
  4. (необязательно, раздел risk_story файла данных) история рисков: владелец демо-пользователь (PATCH owner_user_id
     с If-Match) и оценка риска (POST /risks/{id}/assessments, годовые частоты берутся из последней оценки —
     ALE не меняется). Оценки — append-only: если последняя оценка уже с нужными значениями, запись пропускается.
     Там же необязательно: исправленное описание риска (PATCH description с If-Match, если текст отличается) и
     владелец («self») со сроком (ISO-дата) у открытых действий по реагированию (PATCH /risk-actions/{id};
     API не отдаёт ETag действия отдельным GET, поэтому If-Match: *, как при публикации в demo_seed.py).

Идемпотентность запусков: Idempotency-Key = хеш входов запуска и отпечатка финансовых параметров. Тот же
ключ возвращает тот же запуск (сервер хранит ключ в запуске), изменение параметров даёт новый запуск.

Учётные данные — только из окружения (AEGIS_USERNAME, AEGIS_PASSWORD) или из файла --credentials-file
(строки KEY=VALUE или export KEY=VALUE, права не шире 0600; значения из файла перекрывают окружение). В репозитории секретов нет. Только urllib стандартной библиотеки.

  export AEGIS_USERNAME=... AEGIS_PASSWORD=...
  python scripts/fin_demo_parameters.py --base-url https://fin.aegis.lan --ca-file ca.pem --dry-run
  python scripts/fin_demo_parameters.py --base-url https://fin.aegis.lan --ca-file ca.pem
"""

from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time
from typing import Any
import urllib.error
import urllib.request

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "examples" / "fin" / "demo_financials.json"
SERVICE_FIELDS = ("revenue_loss_per_hour_kzt", "data_loss_cost_per_hour_kzt",
                  "incident_fixed_cost_kzt", "rto_breach_penalty_kzt")
CONTROL_SET_FIELDS = ("implementation_cost_kzt", "annual_maintenance_kzt")
PAGE = 200
UNCHANGED = "без изменений"
TERMINAL = {"completed", "failed", "cancelled"}
KEY_PREFIX = "aegis-fin-demo-v1-"


class DemoError(Exception):
    pass


class TransientError(DemoError):
    """Сбой связи или HTTP 5xx: чтение можно повторить."""


class Client:
    def __init__(self, base_url: str, ca_file: str | None = None, insecure_http: bool = False):
        if not base_url.startswith("https://") and not (insecure_http and base_url.startswith("http://")):
            raise DemoError("--base-url должен начинаться с https:// (учётные данные нельзя передавать по http)")
        self.base = base_url.rstrip("/")
        self.cookie = ""
        self.csrf = ""
        self.context = None
        if ca_file:
            if not Path(ca_file).is_file():
                raise DemoError(f"файл CA не найден: {ca_file}")
            try:
                self.context = ssl.create_default_context(cafile=ca_file)
            except (ssl.SSLError, OSError) as exc:
                raise DemoError(f"файл CA не читается: {ca_file}: {exc}") from exc

    def call(self, method: str, path: str, body=None, headers: dict[str, str] | None = None):
        sent = {"Accept": "application/json", **(headers or {})}
        data = None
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
                    status, hdrs, raw = response.status, response.headers, response.read()
            except urllib.error.HTTPError as exc:
                status, hdrs, raw = exc.code, exc.headers, exc.read()
        except urllib.error.URLError as exc:
            raise TransientError(f"нет связи со стендом: {exc.reason}") from exc
        except (TimeoutError, ssl.SSLError, OSError) as exc:
            raise TransientError(f"нет связи со стендом: {exc}") from exc
        try:
            payload = json.loads(raw.decode()) if raw else None
        except ValueError:
            payload = None
        return status, hdrs, payload

    def login(self, username: str, password: str) -> None:
        status, hdrs, _ = self.call("POST", "/api/v1/auth/login", {"username": username, "password": password})
        if status != 204:
            raise DemoError(f"вход не выполнен (HTTP {status})")
        cookies = SimpleCookie()
        for header in hdrs.get_all("Set-Cookie") or []:
            cookies.load(header)
        if "aegis_session" not in cookies or "aegis_csrf" not in cookies:
            raise DemoError("в ответе нет cookie сессии/CSRF")
        self.cookie = "; ".join(f"{k}={m.value}" for k, m in cookies.items())
        self.csrf = cookies["aegis_csrf"].value

    def get(self, path: str, *, with_headers: bool = False):
        status, hdrs, body = self.call("GET", path)
        if status != 200:
            error = TransientError if status >= 500 else DemoError
            raise error(f"GET {path.split('?')[0]}: HTTP {status}{_problem(body)}")
        return (body, hdrs) if with_headers else body

    def send(self, method: str, path: str, body: dict, *, ok=(200,), headers=None):
        status, _, payload = self.call(method, path, body, headers)
        if status == 409 and method == "PUT":
            raise DemoError("конфликт версий (409): параметры изменены параллельно, повторите запуск")
        if status in (409, 412) and method == "PATCH":
            raise DemoError(f"риск изменён параллельно (HTTP {status}), повторите запуск")
        if status not in ok:
            raise DemoError(f"{method} {path}: HTTP {status}{_problem(payload)}")
        return payload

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


def money(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise DemoError(f"некорректная сумма: {value!r}") from exc


def same(current: dict, desired: dict, fields) -> bool:
    return (current.get("row_version") is not None
            and bool(current.get("is_synthetic")) == bool(desired.get("is_synthetic", True))
            and all(money(current.get(f)) == money(desired.get(f)) for f in fields))


def pick(items: list[dict], name: str, what: str, *, prefer_published: bool = True) -> dict:
    candidates = [i for i in items if i["name"] == name and i.get("status") != "archived"]
    if not candidates:
        raise DemoError(f"{what} «{name}» не найден (или в архиве)")
    published = [i for i in candidates if i.get("status") == "published"]
    pool = published if prefer_published and published else candidates
    chosen = max(pool, key=lambda i: i["version_no"])
    note = f", версий: {len(candidates)}" if len(candidates) > 1 else ""
    print(f"{what} «{name}»: версия {chosen['version_no']} ({chosen['status']}){note}")
    return chosen


def plan_item(label: str, path: str, current: dict, desired: dict, fields) -> tuple[str, str, str, dict]:
    if same(current, desired, fields):
        return label, UNCHANGED, path, {}
    action = "создать" if current["row_version"] is None else "обновить"
    body = {f: desired.get(f) for f in fields}
    body["is_synthetic"] = bool(desired.get("is_synthetic", True))
    body["expected_row_version"] = current["row_version"]
    return label, action, path, body


def control_sets_of(data: dict) -> list[dict]:
    """Наборы мер из файла: список control_sets [{name, …}] или старый формат control_set_name + control_set."""
    if data.get("control_sets"):
        return list(data["control_sets"])
    return [{"name": data["control_set_name"], **data["control_set"]}]


def fingerprint(data: dict) -> str:
    """Отпечаток желаемых финансовых параметров: другой набор сумм — другие ключи запусков."""
    relevant = {
        "services": [{"name": s["name"], **{f: str(money(s.get(f))) for f in SERVICE_FIELDS},
                      "is_synthetic": bool(s.get("is_synthetic", True))} for s in data["services"]],
        "control_sets": [{"name": c["name"], **{f: str(money(c.get(f))) for f in CONTROL_SET_FIELDS},
                          "is_synthetic": bool(c.get("is_synthetic", True))} for c in control_sets_of(data)],
    }
    return sha256(json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def run_key(body: dict, params_fingerprint: str, suffix: str) -> str:
    document = {"run": body, "params": params_fingerprint, "suffix": suffix}
    return KEY_PREFIX + sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:48]


# ---------------------------------------------------------------------------------------- step 1


def step_parameters(client: Client, data: dict, model_id: str, dry_run: bool) -> dict[str, dict]:
    page = client.get(f"/api/v1/models/{model_id}/business-services/financials")
    by_name = {s["name"]: s for s in page["items"]}
    missing = [s["name"] for s in data["services"] if s["name"] not in by_name]
    if missing:
        raise DemoError("сервисы не найдены: " + "; ".join(f"«{n}»" for n in missing)
                        + ". Доступные: " + "; ".join(f"«{n}»" for n in sorted(by_name)))
    sets_of_model = [c for c in client.get_all("/api/v1/control-sets") if c["model_id"] == model_id]
    chosen_sets = {c["name"]: pick(sets_of_model, c["name"], "Набор мер") for c in control_sets_of(data)}

    plan = [plan_item(s["name"], f"/api/v1/models/{model_id}/business-services/"
                      f"{by_name[s['name']]['service_id']}/financials", by_name[s["name"]], s, SERVICE_FIELDS)
            for s in data["services"]]
    for desired in control_sets_of(data):
        path = f"/api/v1/control-sets/{chosen_sets[desired['name']]['id']}/financials"
        plan.append(plan_item(f"набор мер «{desired['name']}»", path, client.get(path), desired, CONTROL_SET_FIELDS))

    created = updated = unchanged = 0
    print("Шаг 1. Финансовые параметры")
    for label, action, path, body in plan:
        if action == UNCHANGED:
            unchanged += 1
        else:
            if not dry_run:
                client.send("PUT", path, body)
            created += action == "создать"
            updated += action == "обновить"
        print(f"  {label}: {action}" + (" (dry-run, запись не выполнена)" if dry_run and action != UNCHANGED else ""))
    prefix = "План (dry-run)" if dry_run else "Итог"
    print(f"{prefix}: создано {created}, обновлено {updated}, без изменений {unchanged}")
    return chosen_sets


# ---------------------------------------------------------------------------------------- runs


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
            time.sleep(poll)
            continue
        if run["status"] in TERMINAL:
            if run["status"] != "completed":
                raise DemoError(f"запуск «{label}» завершился со статусом {run['status']} "
                                "(повторите с другим --run-key-suffix после устранения причины)")
            return run
        if time.monotonic() > deadline:
            raise DemoError(f"запуск «{label}» не завершился за {int(timeout)} с (статус {run['status']})")
        time.sleep(poll)


def launch(client: Client, body: dict, label: str, ctx: dict) -> str | None:
    """Запуск с идемпотентным ключом; в dry-run только печать. Возвращает id завершённого запуска."""
    key = run_key(body, ctx["fingerprint"], ctx["suffix"])
    if ctx["dry_run"]:
        print(f"  {label}: будет запущен или переиспользован (идемпотентный ключ)")
        return None
    accepted = client.send("POST", "/api/v1/simulation-runs", body, ok=(200, 201, 202),
                           headers={"Idempotency-Key": key})
    run = wait_run(client, accepted["run_id"], label, ctx["timeout"], ctx["poll"])
    result = client.get(f"/api/v1/simulation-runs/{run['id']}/result")
    total = ((result.get("financial") or {}).get("total") or {}).get("loss_kzt")
    shown = "нет данных" if total is None else f"{money(total):,.0f} ₸".replace(",", " ")
    print(f"  {label}: готов, ущерб за событие {shown}")
    ctx.setdefault("totals", {})[run["id"]] = total
    return run["id"]


def latest_published(items: list[dict], *, model_id: str, mode: str, name: str | None, what: str) -> dict:
    pool = [i for i in items if i["model_id"] == model_id and i.get("mode") == mode and i.get("status") == "published"]
    if name is not None:
        pool = [i for i in pool if i["name"] == name]
    if not pool:
        raise DemoError(f"{what} ({mode}) не найден среди опубликованных" + (f": «{name}»" if name else ""))
    chosen = max(pool, key=lambda i: (i["version_no"], i.get("created_at", "")))
    print(f"{what}: «{chosen['name']}», версия {chosen['version_no']}")
    return chosen


def positive_int(cfg: dict, key: str, default: int) -> int:
    value = cfg.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DemoError(f"demo_runs.{key} должно быть целым числом больше 0, получено {value!r}")
    return value


def monte_carlo_iterations(requested: int | None, limit: Any) -> int:
    """Итерации Монте-Карло: не больше предела опубликованного набора (иначе сервер ответит 422
    simulation.iteration_limit_exceeded уже после записи параметров и детерминированных запусков).
    null в файле данных — ровно предел набора."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise DemoError("у набора параметров Монте-Карло не указан предел итераций (monte_carlo_iterations)")
    if requested is None:
        return limit
    if requested > limit:
        raise DemoError(f"demo_runs.monte_carlo_iterations = {requested} больше предела набора параметров "
                        f"Монте-Карло ({limit}); укажите не больше {limit} или null (= предел набора)")
    return requested


def preflight(client: Client, data: dict, model_id: str, risks: list[dict], skip_monte_carlo: bool = False) -> dict:
    """Все проверки шага 2 до первой записи: сценарий, наборы параметров, seed, итерации, набор мер."""
    cfg = data.get("demo_runs") or {}
    seed = positive_int(cfg, "master_seed", 20261211)
    iterations = None if cfg.get("monte_carlo_iterations") is None else positive_int(cfg, "monte_carlo_iterations", 0)
    names = [c["name"] for c in control_sets_of(data)]
    set_name = cfg.get("control_set_name") or names[0]
    if set_name not in names:
        raise DemoError(f"demo_runs.control_set_name «{set_name}» не найден среди control_sets файла: "
                        + "; ".join(f"«{n}»" for n in names))
    if cfg.get("scenario_name"):
        scenarios = [s for s in client.get_all("/api/v1/scenarios")
                     if s["model_id"] == model_id and s.get("status") == "published"]
        scenario = pick([{**s, "id": s["version_id"]} for s in scenarios], cfg["scenario_name"], "Сценарий")
        scenario_version_id = scenario["version_id"]
    else:
        with_runs = [r for r in risks if r.get("source_run")]
        if not with_runs:
            raise DemoError("укажите demo_runs.scenario_name: у демо-рисков нет запусков, сценарий не определить")
        scenario_version_id = with_runs[0]["source_run"]["scenario_version_id"]
        print(f"Сценарий: как у запуска риска {with_runs[0]['code']}")
    main_risk_code = cfg.get("main_risk_code")
    if main_risk_code is not None:
        main = next((r for r in risks if r["code"] == main_risk_code), None)
        if main is None:
            raise DemoError(f"demo_runs.main_risk_code «{main_risk_code}» нет среди risk_codes")
        if (main.get("source_run") or {}).get("scenario_version_id") != scenario_version_id:
            raise DemoError(f"риск {main_risk_code} относится к другому сценарию, чем главный демо-сценарий: "
                            "его ALE нельзя считать по запуску главного сценария")
    parameter_sets = client.get_all("/api/v1/parameter-sets")
    deterministic = latest_published(parameter_sets, model_id=model_id, mode="deterministic",
                                     name=cfg.get("deterministic_parameter_set_name"), what="Параметры (детерм.)")
    monte_carlo_id = None
    if skip_monte_carlo:
        print("Монте-Карло: пропущен (--skip-monte-carlo)")
    else:
        monte_carlo = latest_published(parameter_sets, model_id=model_id, mode="monte_carlo",
                                       name=cfg.get("monte_carlo_parameter_set_name"),
                                       what="Параметры (Монте-Карло)")
        monte_carlo_id = monte_carlo["id"]
        iterations = monte_carlo_iterations(iterations, monte_carlo.get("monte_carlo_iterations"))
    return {"scenario_version_id": scenario_version_id, "deterministic_id": deterministic["id"],
            "monte_carlo_id": monte_carlo_id, "seed": seed, "iterations": iterations,
            "control_set_name": set_name, "main_risk_code": main_risk_code}


def step_runs(client: Client, plan: dict, sets: dict[str, dict], ctx: dict):
    print("Шаг 2. Демо-запуски по главному сценарию")
    treated_set = sets[plan["control_set_name"]]
    base = {"scenario_version_id": plan["scenario_version_id"], "master_seed": plan["seed"], "include_trace": True}
    det = {**base, "parameter_set_version_id": plan["deterministic_id"]}
    iterations = plan["iterations"]
    runs = {
        "baseline": launch(client, {**det, "control_set_id": None}, "детерминированный, без мер", ctx),
        "treated": launch(client, {**det, "control_set_id": treated_set["id"]},
                          f"детерминированный, с мерами «{treated_set['name']}»", ctx),
    }
    totals = ctx.get("totals", {})
    if runs["baseline"] and totals.get(runs["baseline"]) is not None             and totals.get(runs["baseline"]) == totals.get(runs["treated"]):
        print("  Заметка: в детерминированном режиме меры набора не изменили ущерб. Так бывает, когда меры снижают "
              "вероятность отказа: детерминированный расчёт её не учитывает, Монте-Карло учитывает. "
              "Экономику мер смотрите по паре запусков Монте-Карло.")
    if plan["monte_carlo_id"] is not None:
        mc = {**base, "parameter_set_version_id": plan["monte_carlo_id"], "iterations": iterations}
        runs["monte_carlo"] = launch(client, {**mc, "control_set_id": None},
                                     f"Монте-Карло, {iterations} итераций, без мер", ctx)
        runs["monte_carlo_treated"] = launch(client, {**mc, "control_set_id": treated_set["id"]},
                                             f"Монте-Карло, {iterations} итераций, с мерами «{treated_set['name']}»",
                                             ctx)
    return runs


# ---------------------------------------------------------------------------------------- step 3


def load_risks(client: Client, data: dict) -> list[dict]:
    codes = list(data.get("risk_codes") or [])
    if not codes:
        return []
    by_code = {r["code"]: r for r in client.get_all("/api/v1/risks")}
    missing = [c for c in codes if c not in by_code]
    if missing:
        raise DemoError("риски не найдены: " + ", ".join(missing))
    risks = []
    for code in codes:
        risk = by_code[code]
        source = client.get(f"/api/v1/simulation-runs/{risk['source_run_id']}") if risk.get("source_run_id") else None
        risks.append({**risk, "source_run": source})
    return risks


def step_risks(client: Client, risks: list[dict], ctx: dict, runs: dict | None = None,
               main_risk_code: str | None = None) -> tuple[int, int]:
    """Повтор исходного запуска каждого риска; главный риск (demo_runs.main_risk_code) — к запуску
    Монте-Карло без мер главного сценария (или детерминированному без мер), чтобы ALE риска и ALE «без мер»
    в сравнении считались по одному и тому же запуску."""
    print("Шаг 3. Демо-риски: перепривязка к запуску с финансовой оценкой")
    relinked = unchanged = 0
    runs = runs or {}
    for risk in risks:
        source = risk["source_run"]
        if risk["code"] == main_risk_code:
            what = "Монте-Карло без мер" if "monte_carlo" in runs else "детерминированный без мер"
            if ctx["dry_run"]:
                print(f"  {risk['code']}: будет привязан к запуску главного сценария ({what})")
                continue
            run_id = runs.get("monte_carlo") or runs.get("baseline")
            if run_id is None:
                raise DemoError(f"нет запуска без мер главного сценария для риска {risk['code']}")
            if relink(client, risk, run_id):
                relinked += 1
            else:
                unchanged += 1
            continue
        if source is None:
            print(f"  {risk['code']}: нет запуска-источника — пропущен (ALE не рассчитать)")
            continue
        body = {"scenario_version_id": source["scenario_version_id"],
                "parameter_set_version_id": source["parameter_set_version_id"],
                "control_set_id": source.get("control_set_id"), "master_seed": int(source["master_seed"]),
                "include_trace": True}
        if source.get("mode") == "monte_carlo" and source.get("iteration_count"):
            body["iterations"] = int(source["iteration_count"])
        run_id = launch(client, body, f"{risk['code']}: повтор запуска с теми же входами", ctx)
        if ctx["dry_run"]:
            continue
        if relink(client, risk, run_id):
            relinked += 1
        else:
            unchanged += 1
    return relinked, unchanged


def patch_risk(client: Client, risk_id: str, body: dict) -> None:
    """PATCH риска с If-Match по свежему ETag."""
    _, headers = client.get(f"/api/v1/risks/{risk_id}", with_headers=True)
    etag = headers.get("ETag")
    if not etag:
        raise DemoError("сервер не вернул ETag риска")
    client.send("PATCH", f"/api/v1/risks/{risk_id}", body, headers={"If-Match": etag})


def patch_owner(client: Client, risk_id: str, user_id: str) -> None:
    patch_risk(client, risk_id, {"owner_user_id": user_id})


def relink(client: Client, risk: dict, run_id: str) -> bool:
    """PATCH source_run_id с If-Match; False — риск уже ссылается на этот запуск."""
    if run_id == risk["source_run_id"]:
        print(f"  {risk['code']}: {UNCHANGED}")
        return False
    patch_risk(client, risk["id"], {"source_run_id": run_id})
    updated = client.get(f"/api/v1/risks/{risk['id']}")
    ale = (updated.get("financial") or {}).get("ale_kzt")
    shown = "нет данных" if ale is None else f"{money(ale):,.0f} ₸".replace(",", " ")
    print(f"  {risk['code']}: перепривязан, ALE {shown}")
    return True


def print_comparison(client: Client, runs: dict, risks: list[dict], relinked: int,
                     main_risk_code: str | None = None) -> None:
    """POST /simulation-comparisons пишет запись аудита, поэтому вызываем его только после перепривязки рисков
    (она случается, когда появились новые запуски); при полностью идемпотентном прогоне сравнение пропускается."""
    if runs.get("monte_carlo") and runs.get("monte_carlo_treated"):
        pair, what = (runs["monte_carlo"], runs["monte_carlo_treated"]), "Монте-Карло — по среднему ущербу"
    elif runs.get("baseline") and runs.get("treated"):
        pair, what = (runs["baseline"], runs["treated"]), "детерминированные запуски"
    else:
        return
    if risks and not relinked:
        print("Сравнение «без мер / с мерами»: пропущено (новых запусков и перепривязок нет)")
        return
    body: dict[str, Any] = {"baseline_run_id": pair[0], "treated_run_id": pair[1]}
    ordered = sorted(risks, key=lambda r: r["code"] != main_risk_code)  # главный риск — первым
    assessed = next((r for r in ordered if r.get("latest_inherent_score") is not None), None)
    if assessed is not None:
        body["risk_id"] = assessed["id"]
    reply = client.send("POST", "/api/v1/simulation-comparisons", body)
    fin = reply.get("financial") or {}
    if not fin:
        print("Сравнение «без мер / с мерами»: нет финансовых данных")
        return
    rosi = fin.get("rosi_percent")
    payback = fin.get("payback_years")
    print(f"Сравнение «без мер / с мерами» ({what}):"
          f" снижение ALE {money(fin.get('ale_reduction_kzt')) or 0:,.0f} ₸".replace(",", " ")
          + (f", ROSI {rosi} %" if rosi is not None else ", ROSI не рассчитан")
          + (f", окупаемость {payback} лет" if payback is not None else
             (", не окупается" if fin.get("pays_back") is False else "")))


# ---------------------------------------------------------------------------------------- step 4

ASSESSMENT_FIELDS = ("likelihood", "impact", "residual_likelihood", "residual_impact")
STORY_OWNER = "self"
STORY_FIELDS = {"owner", "assessment", "description", "action"}
ACTION_FIELDS = {"owner", "due_date"}
OPEN_ACTION_STATUSES = ("planned", "in_progress")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
DESCRIPTION_MAX = 5000  # RiskUpdate.description


def validate_story(data: dict) -> dict[str, dict]:
    """risk_story из файла данных: коды только из risk_codes, владелец «self», оценки 1..5, остаточный риск не выше исходного."""
    story = data.get("risk_story") or {}
    if not isinstance(story, dict):
        raise DemoError("risk_story должен быть объектом {код риска: {owner, description, action, assessment}}")
    story = {k: v for k, v in story.items() if not k.startswith("_")}  # _note и подобные комментарии
    codes = set(data.get("risk_codes") or [])
    unknown = sorted(c for c in story if c not in codes)
    if unknown:
        raise DemoError("risk_story: коды нет в risk_codes: " + ", ".join(unknown))
    for code, entry in story.items():
        if not isinstance(entry, dict) or not set(entry) <= STORY_FIELDS:
            raise DemoError(f"risk_story.{code}: допустимы только поля {', '.join(sorted(STORY_FIELDS))}")
        if entry.get("owner") not in (None, STORY_OWNER):
            raise DemoError(f"risk_story.{code}.owner: допустимо только «{STORY_OWNER}» (демо-пользователь)")
        description = entry.get("description")
        if description is not None and (not isinstance(description, str) or not description.strip()
                                        or len(description) > DESCRIPTION_MAX):
            raise DemoError(f"risk_story.{code}.description: непустая строка не длиннее {DESCRIPTION_MAX} символов")
        action = entry.get("action")
        if action is not None:
            if not isinstance(action, dict) or not action or not set(action) <= ACTION_FIELDS:
                raise DemoError(f"risk_story.{code}.action: объект с полями {', '.join(sorted(ACTION_FIELDS))}")
            if action.get("owner") not in (None, STORY_OWNER):
                raise DemoError(f"risk_story.{code}.action.owner: допустимо только «{STORY_OWNER}» (демо-пользователь)")
            due = action.get("due_date")
            if due is not None:
                try:
                    if not isinstance(due, str) or not ISO_DATE.fullmatch(due):
                        raise ValueError(due)
                    date.fromisoformat(due)
                except ValueError as exc:
                    raise DemoError(f"risk_story.{code}.action.due_date: нужна дата ГГГГ-ММ-ДД, получено {due!r}") from exc
        assessment = entry.get("assessment")
        if assessment is None:
            continue
        if not isinstance(assessment, dict) or not set(assessment) <= {*ASSESSMENT_FIELDS, "rationale"}:
            raise DemoError(f"risk_story.{code}.assessment: допустимы поля {', '.join(ASSESSMENT_FIELDS)}, rationale")
        for field in ("likelihood", "impact"):
            if field not in assessment:
                raise DemoError(f"risk_story.{code}.assessment.{field} обязателен")
        for field in ASSESSMENT_FIELDS:
            value = assessment.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5):
                raise DemoError(f"risk_story.{code}.assessment.{field} должно быть целым 1..5, получено {value!r}")
        if (assessment.get("residual_likelihood") is None) != (assessment.get("residual_impact") is None):
            raise DemoError(f"risk_story.{code}.assessment: остаточные вероятность и ущерб задаются вместе")
        if assessment.get("residual_likelihood") is not None and \
                assessment["residual_likelihood"] * assessment["residual_impact"] > assessment["likelihood"] * assessment["impact"]:
            raise DemoError(f"risk_story.{code}.assessment: остаточный риск не может быть выше исходного")
    return story


def assessment_matches(latest: dict | None, desired: dict) -> bool:
    if latest is None:
        return False
    if any(latest.get(f) != desired.get(f) for f in ASSESSMENT_FIELDS):
        return False
    return desired.get("rationale") is None or latest.get("rationale") == desired["rationale"]


def patch_action(client: Client, action_id: str, body: dict) -> None:
    """PATCH /risk-actions/{id}. Отдельного GET с ETag у действия нет (ETag — хеш строки в БД), поэтому If-Match: *."""
    client.send("PATCH", f"/api/v1/risk-actions/{action_id}", body, headers={"If-Match": "*"})


def story_actions(client: Client, risk: dict, entry: dict, me: dict, dry_run: bool) -> tuple[int, int]:
    """Владелец и срок открытых действий риска. Возвращает (записей, без изменений)."""
    wanted = entry["action"]
    label = risk["code"]
    actions = [a for a in client.get(f"/api/v1/risks/{risk['id']}/actions")["items"]
               if a.get("status") in OPEN_ACTION_STATUSES]
    if not actions:
        print(f"  {label}: открытых действий нет — владелец и срок не заданы")
        return 0, 0
    written = unchanged = 0
    for action in actions:
        body = {}
        if wanted.get("owner") == STORY_OWNER and action.get("owner_user_id") != me["id"]:
            body["owner_user_id"] = me["id"]
        if wanted.get("due_date") is not None and action.get("due_date") != wanted["due_date"]:
            body["due_date"] = wanted["due_date"]
        if not body:
            print(f"  {label}: действие, владелец и срок {UNCHANGED}")
            unchanged += 1
            continue
        shown = ", ".join(([f"владелец {me['username']}"] if "owner_user_id" in body else [])
                          + ([f"срок {body['due_date']}"] if "due_date" in body else []))
        if dry_run:
            print(f"  {label}: у действия будет задано: {shown} (dry-run, запись не выполнена)")
            continue
        patch_action(client, action["id"], body)
        print(f"  {label}: у действия задано: {shown}")
        written += 1
    return written, unchanged


def step_story(client: Client, risks: list[dict], story: dict[str, dict], dry_run: bool) -> tuple[int, int]:
    """Владелец, описание, действия и оценка демо-рисков по risk_story. Возвращает (записей, без изменений)."""
    if not story:
        return 0, 0
    print("Шаг 4. История рисков: владельцы, описания, действия и оценки")
    me = client.get("/api/v1/auth/me")
    written = unchanged = 0
    for risk in risks:
        entry = story.get(risk["code"])
        if not entry:
            continue
        label = risk["code"]
        if entry.get("owner") == STORY_OWNER:
            current = client.get(f"/api/v1/risks/{risk['id']}")
            if current.get("owner_user_id") == me["id"]:
                print(f"  {label}: владелец {UNCHANGED}")
                unchanged += 1
            elif dry_run:
                print(f"  {label}: будет назначен владелец — демо-пользователь {me['username']} (dry-run, запись не выполнена)")
            else:
                patch_owner(client, risk["id"], me["id"])
                print(f"  {label}: назначен владелец — {me['username']}")
                written += 1
        text = entry.get("description")
        if text is not None:
            current = client.get(f"/api/v1/risks/{risk['id']}")
            if current.get("description") == text:
                print(f"  {label}: описание {UNCHANGED}")
                unchanged += 1
            elif dry_run:
                print(f"  {label}: будет исправлено описание (dry-run, запись не выполнена)")
            else:
                patch_risk(client, risk["id"], {"description": text})
                print(f"  {label}: описание исправлено")
                written += 1
        if entry.get("action") is not None:
            w, u = story_actions(client, risk, entry, me, dry_run)
            written, unchanged = written + w, unchanged + u
        desired = entry.get("assessment")
        if desired is None:
            continue
        history = client.get(f"/api/v1/risks/{risk['id']}/assessments")["items"]  # новые первыми
        latest = history[0] if history else None
        if assessment_matches(latest, desired):
            print(f"  {label}: оценка {UNCHANGED}")
            unchanged += 1
            continue
        body = {f: desired.get(f) for f in ASSESSMENT_FIELDS}
        body["rationale"] = desired.get("rationale")
        # годовые частоты сохраняются как в последней оценке: ALE риска не меняется
        body["annual_frequency"] = latest.get("annual_frequency") if latest else None
        body["residual_annual_frequency"] = (latest.get("residual_annual_frequency")
                                             if latest and desired.get("residual_likelihood") is not None else None)
        shown = (f"{desired['likelihood']}×{desired['impact']}={desired['likelihood'] * desired['impact']}"
                 + (f" → {desired['residual_likelihood']}×{desired['residual_impact']}="
                    f"{desired['residual_likelihood'] * desired['residual_impact']}"
                    if desired.get("residual_likelihood") is not None else ""))
        if dry_run:
            print(f"  {label}: будет добавлена оценка {shown} (dry-run, запись не выполнена)")
            continue
        created = client.send("POST", f"/api/v1/risks/{risk['id']}/assessments", body, ok=(200, 201))
        print(f"  {label}: добавлена оценка {shown}: {created.get('inherent_band')} → {created.get('residual_band')}")
        written += 1
    return written, unchanged


# ---------------------------------------------------------------------------------------- main


def choose_model(client: Client, data: dict, risks: list[dict]) -> dict:
    models = client.get_all("/api/v1/models")
    risk_models = {r.get("model_id") for r in risks if r.get("model_id")}
    if len(risk_models) > 1:
        raise DemoError("демо-риски ссылаются на разные версии модели — укажите один набор risk_codes")
    if risk_models:
        model_id = risk_models.pop()
        model = next((m for m in models if m["id"] == model_id), None)
        if model is None or model["name"] != data["model_name"]:
            raise DemoError("модель демо-рисков не совпадает с model_name из файла данных")
        print(f"Модель «{model['name']}»: версия {model['version_no']} ({model['status']}) — как у демо-рисков")
        return model
    return pick(models, data["model_name"], "Модель")


def run(client: Client, data: dict, dry_run: bool, *, only_parameters: bool = False, timeout: float = 1800,
        poll: float = 3, suffix: str = "", skip_monte_carlo: bool = False) -> int:
    story = {} if only_parameters else validate_story(data)
    risks = [] if only_parameters else load_risks(client, data)
    model = choose_model(client, data, risks)
    if model.get("status") == "archived":
        raise DemoError("модель в архиве: финансовые параметры не записать")
    plan = None if only_parameters else preflight(client, data, model["id"], risks, skip_monte_carlo)
    sets = step_parameters(client, data, model["id"], dry_run)
    if plan is None:
        return 0
    ctx = {"dry_run": dry_run, "fingerprint": fingerprint(data), "suffix": suffix, "timeout": timeout, "poll": poll}
    runs = step_runs(client, plan, sets, ctx)
    relinked, unchanged = step_risks(client, risks, ctx, runs, plan["main_risk_code"])
    if dry_run:
        step_story(client, risks, story, True)
        print("План (dry-run): запуски и перепривязка рисков не выполнялись")
        return 0
    print(f"Итог по рискам: перепривязано {relinked}, без изменений {unchanged}")
    step_story(client, risks, story, False)
    print_comparison(client, runs, risks, relinked, plan["main_risk_code"])
    return 0


def read_credentials(path: str | None) -> tuple[str | None, str | None]:
    username, password = os.environ.get("AEGIS_USERNAME"), os.environ.get("AEGIS_PASSWORD")
    if path:
        file = Path(path)
        try:
            mode = file.stat().st_mode
        except OSError as exc:
            raise DemoError(f"файл учётных данных недоступен: {exc}") from exc
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise DemoError(f"файл учётных данных {path} доступен группе/другим: выполните chmod 600")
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
    parser = argparse.ArgumentParser(description="Идемпотентная подготовка демо-стенда FIN-1.0 (синтетика). "
                                                 "Учётные данные — AEGIS_USERNAME/AEGIS_PASSWORD или --credentials-file.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", default=None, help="по умолчанию AEGIS_USERNAME или admin")
    parser.add_argument("--credentials-file", default=None, help="файл KEY=VALUE с AEGIS_USERNAME/AEGIS_PASSWORD (0600)")
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dry-run", action="store_true", help="только прочитать и напечатать план")
    parser.add_argument("--only-parameters", action="store_true", help="только шаг 1 (финансовые параметры)")
    parser.add_argument("--ca-file", default=None, help="файл CA для https со своим центром сертификации")
    parser.add_argument("--run-timeout", type=float, default=1800, help="ожидание одного запуска, секунд")
    parser.add_argument("--insecure-http", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-monte-carlo", action="store_true",
                        help="не запускать Монте-Карло (для медленных ВМ)")
    parser.add_argument("--poll-interval", type=float, default=3, help=argparse.SUPPRESS)
    parser.add_argument("--run-key-suffix", default="", help="изменить ключи запусков (после неудачного запуска)")
    args = parser.parse_args(argv)
    try:
        username, password = read_credentials(args.credentials_file)
        username = args.username or username or "admin"
        if not password:
            raise DemoError("задайте пароль в AEGIS_PASSWORD или в --credentials-file")
        try:
            data = json.loads(Path(args.data).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DemoError(f"не удалось прочитать {args.data}: {exc}") from exc
        client = Client(args.base_url, args.ca_file, args.insecure_http)
        client.login(username, password)
        return run(client, data, args.dry_run, only_parameters=args.only_parameters, timeout=args.run_timeout,
                   poll=args.poll_interval, suffix=args.run_key_suffix,
                   skip_monte_carlo=args.skip_monte_carlo)
    except DemoError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError) as exc:
        print(f"ОШИБКА: неожиданный формат данных/ответа: {exc!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
