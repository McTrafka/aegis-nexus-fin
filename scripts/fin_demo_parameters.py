#!/usr/bin/env python3
"""Идемпотентная загрузка демо-параметров FIN-1.0 (синтетические суммы в тенге) на стенд.

Пароль берётся ТОЛЬКО из переменной окружения AEGIS_PASSWORD (не из аргументов).
Только urllib стандартной библиотеки. Код возврата 0 = успех, иначе ошибка.

  AEGIS_PASSWORD=... python scripts/fin_demo_parameters.py --base-url https://stand --username admin --dry-run
"""

from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import ssl
import sys
import urllib.error
import urllib.request

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "examples" / "fin" / "demo_financials.json"
SERVICE_FIELDS = ("revenue_loss_per_hour_kzt", "data_loss_cost_per_hour_kzt",
                  "incident_fixed_cost_kzt", "rto_breach_penalty_kzt")
CONTROL_SET_FIELDS = ("implementation_cost_kzt", "annual_maintenance_kzt")
PAGE = 200
UNCHANGED = "без изменений"


class DemoError(Exception):
    pass


class Client:
    def __init__(self, base_url: str, ca_file: str | None = None):
        self.base = base_url.rstrip("/")
        self.cookie = ""
        self.csrf = ""
        self.context = ssl.create_default_context(cafile=ca_file) if ca_file else None

    def call(self, method: str, path: str, body=None):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.cookie:
            headers["Cookie"] = self.cookie
            if method != "GET":
                headers["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=60, context=self.context) as response:
                status, hdrs, raw = response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            status, hdrs, raw = exc.code, exc.headers, exc.read()
        except urllib.error.URLError as exc:
            raise DemoError(f"нет связи со стендом: {exc.reason}") from exc
        return status, hdrs, (json.loads(raw.decode()) if raw else None)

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

    def get(self, path: str):
        status, _, body = self.call("GET", path)
        if status != 200:
            raise DemoError(f"GET {path.split('?')[0]}: HTTP {status}")
        return body

    def put(self, path: str, body: dict):
        status, _, payload = self.call("PUT", path, body)
        if status == 409:
            raise DemoError("конфликт версий (409): параметры изменены параллельно, повторите запуск")
        if status != 200:
            raise DemoError(f"PUT {path}: HTTP {status}")
        return payload

    def get_all(self, path: str) -> list[dict]:
        items: list[dict] = []
        offset = 0
        while True:
            page = self.get(f"{path}?limit={PAGE}&offset={offset}")
            items.extend(page["items"])
            offset += PAGE
            if offset >= page["total"] or not page["items"]:
                return items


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


def pick_latest(items: list[dict], name: str, what: str) -> dict:
    candidates = [i for i in items if i["name"] == name and i.get("status") != "archived"]
    if not candidates:
        raise DemoError(f"{what} «{name}» не найден (или в архиве)")
    chosen = max(candidates, key=lambda i: i["version_no"])
    note = f", найдено версий: {len(candidates)}, выбрана наибольшая" if len(candidates) > 1 else ""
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


def run(client: Client, data: dict, dry_run: bool) -> int:
    model = pick_latest(client.get_all("/api/v1/models"), data["model_name"], "Модель")
    model_id = model["id"]
    page = client.get(f"/api/v1/models/{model_id}/business-services/financials")
    by_name = {s["name"]: s for s in page["items"]}
    missing = [s["name"] for s in data["services"] if s["name"] not in by_name]
    if missing:
        raise DemoError("сервисы не найдены: " + "; ".join(f"«{n}»" for n in missing)
                        + ". Доступные: " + "; ".join(f"«{n}»" for n in sorted(by_name)))
    sets = [c for c in client.get_all("/api/v1/control-sets") if c["model_id"] == model_id]
    control_set = pick_latest(sets, data["control_set_name"], "Набор мер")

    # Сначала читаем и проверяем всё, потом пишем.
    plan = [plan_item(s["name"], f"/api/v1/models/{model_id}/business-services/"
                      f"{by_name[s['name']]['service_id']}/financials", by_name[s["name"]], s, SERVICE_FIELDS)
            for s in data["services"]]
    cs_path = f"/api/v1/control-sets/{control_set['id']}/financials"
    plan.append(plan_item(data["control_set_name"], cs_path, client.get(cs_path), data["control_set"],
                          CONTROL_SET_FIELDS))

    created = updated = unchanged = 0
    for label, action, path, body in plan:
        if action == UNCHANGED:
            unchanged += 1
        else:
            if not dry_run:
                client.put(path, body)
            created += action == "создать"
            updated += action == "обновить"
        print(f"  {label}: {action}" + (" (dry-run, запись не выполнена)" if dry_run and action != UNCHANGED else ""))
    prefix = "План (dry-run)" if dry_run else "Итог"
    print(f"{prefix}: создано {created}, обновлено {updated}, без изменений {unchanged}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Идемпотентная загрузка демо-параметров FIN-1.0 (синтетика). "
                                                 "Пароль — только из переменной окружения AEGIS_PASSWORD.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dry-run", action="store_true", help="только прочитать и напечатать план")
    parser.add_argument("--ca-file", default=None, help="файл CA для https со своим центром сертификации")
    args = parser.parse_args(argv)
    try:
        password = os.environ.get("AEGIS_PASSWORD")
        if not password:
            raise DemoError("задайте пароль в переменной окружения AEGIS_PASSWORD")
        try:
            data = json.loads(Path(args.data).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DemoError(f"не удалось прочитать {args.data}: {exc}") from exc
        client = Client(args.base_url, args.ca_file)
        client.login(args.username, password)
        return run(client, data, args.dry_run)
    except DemoError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError) as exc:
        print(f"ОШИБКА: неожиданный формат данных/ответа: {exc!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
