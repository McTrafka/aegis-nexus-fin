#!/usr/bin/env python3
"""Загрузка синтетического ML-набора в карантин стенда и запуск его проверки и профилирования через API.

Подготовительный шаг для демонстрации (docs/fin/ML_DEMO.md): файл examples/ml/synthetic_incidents.csv
  1. загружается в карантин (POST /api/v1/ml/external-datasets/uploads); если такой файл (тот же SHA-256)
     уже загружен — скрипт находит его и ничего не создаёт;
  2. ставится задача проверки и профилирования (POST .../uploads/{asset_id}/validation-jobs; повтор
     возвращает ту же задачу), скрипт ждёт её завершения и печатает итог профиля.

Скрипт ОСТАНАВЛИВАЕТСЯ до provenance, одобрений и права experimental_ml: это решения людей (provenance
заполняет ответственный, право experimental_ml выдаёт оператор БД одной учётной записи; два независимых
администратора нужны только в пути двухадминного одобрения). Скрипт их не выполняет и не обходит.

Учётные данные — только из окружения (AEGIS_USERNAME, AEGIS_PASSWORD) или --credentials-file (KEY=VALUE, 0600),
как у scripts/demo_seed.py; роль — Analyst или Admin (загрузка и проверка наборов). Только urllib стандартной библиотеки.

  export AEGIS_USERNAME=... AEGIS_PASSWORD=...
  python scripts/ml_demo_seed.py --base-url https://fin.aegis.lan --ca-file ca.pem --dry-run
  python scripts/ml_demo_seed.py --base-url https://fin.aegis.lan --ca-file ca.pem
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import secrets
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = ROOT / "examples" / "ml" / "synthetic_incidents.csv"
DATASETS = "/api/v1/ml/external-datasets"
DATASET_NAME = "Synthetic incidents (demo)"
TARGET_COLUMN = "incident_next_30d"
PAGE = 200

_spec = importlib.util.spec_from_file_location("demo_seed", ROOT / "scripts" / "demo_seed.py")
demo_seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo_seed)  # тот же клиент (cookie + CSRF), чтение учётных данных и ошибки
SeedError = demo_seed.SeedError


def multipart_csv(name: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----AegisNexus" + secrets.token_hex(12)
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            "Content-Type: text/csv\r\n\r\n").encode()
    return head + content + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def find_asset(client, sha256: str) -> dict | None:
    offset = 0
    while True:
        page = client.get(f"{DATASETS}/uploads?limit={PAGE}&offset={offset}")
        for item in page["items"]:
            if item.get("sha256") == sha256:
                return item
        offset += PAGE
        if offset >= page.get("total", 0):
            return None


def upload(client, path: Path, content: bytes, dry_run: bool) -> dict | None:
    from hashlib import sha256

    existing = find_asset(client, sha256(content).hexdigest())
    if existing:
        print(f"  загрузка: уже есть в карантине ({existing['original_filename']}, {existing['status']}) — без изменений")
        return existing
    if dry_run:
        print(f"  загрузка: будет выполнено: {path.name}, {len(content)} байт (dry-run, запись не выполнена)")
        return None
    raw, content_type = multipart_csv(path.name, content)
    status, _, body = client.call("POST", f"{DATASETS}/uploads", None, {"Content-Type": content_type}, raw)
    if status == 409:  # тот же SHA-256 загрузил кто-то между поиском и загрузкой
        found = find_asset(client, sha256(content).hexdigest())
        if found:
            print("  загрузка: уже есть в карантине — без изменений")
            return found
    if status != 201:
        raise SeedError(f"POST {DATASETS}/uploads: HTTP {status}{demo_seed._problem(body)}")
    print(f"  загрузка: файл {body['original_filename']} загружен в карантин ({body['byte_size']} байт)")
    return body


def wait_job(client, job_id: str, timeout: float, poll: float) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        job = client.get(f"{DATASETS}/validation-jobs/{job_id}")
        if job["status"] in {"completed", "error"}:
            return job
        if time.monotonic() > deadline:
            raise SeedError(f"проверка не завершилась за {timeout:.0f} с (задача {job_id})")
        time.sleep(poll)


def run(client, dataset: Path, dry_run: bool, *, timeout: float = 300, poll: float = 2) -> int:
    content = dataset.read_bytes()
    asset = upload(client, dataset, content, dry_run)
    if asset is None:
        print("План (dry-run): загрузка и проверка; provenance, одобрения и право experimental_ml — не выполняются.")
        return 0
    if dry_run:
        print("  проверка: будет запрошена (повтор вернёт существующую задачу) (dry-run, запись не выполнена)")
        return 0
    job, _ = client.send("POST", f"{DATASETS}/uploads/{asset['id']}/validation-jobs",
                         {"dataset_name": DATASET_NAME, "target_column": TARGET_COLUMN}, ok=(200, 202), full=True)
    job = wait_job(client, job["id"], timeout, poll)
    if job["status"] != "completed" or job.get("outcome") not in {"profiled", "review_required"}:
        raise SeedError(f"проверка завершилась неуспешно: {job['status']}/{job.get('outcome')} "
                        f"код {job.get('failure_code')}")
    version = client.get(f"{DATASETS}/versions/{job['dataset_version_id']}")
    open_findings = [f for f in version["findings"] if f["status"] == "open"]
    blocking = [f for f in open_findings if f["severity"] in {"warning", "critical"}]
    print(f"  проверка: {version['status']}, строк {version['row_count']}, колонок {version['column_count']}, "
          f"находок {len(version['findings'])} (блокирующих {len(blocking)}), цель {version['target_column']}")
    print(f"Страница набора: /console/risks/datasets?asset={asset['id']}&version={version['id']}")
    print("Дальше вручную (docs/fin/ML_DEMO.md): provenance с целью «Обучение моделей», право experimental_ml "
          "у одной учётной записи (оператор БД), mapping, подготовка, обучение. Одобрения — не этим скриптом.")
    return 1 if blocking else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Загрузка синтетического ML-набора и его проверка (без одобрений). "
                                                 "Учётные данные — AEGIS_USERNAME/AEGIS_PASSWORD или --credentials-file.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", default=None, help="по умолчанию AEGIS_USERNAME или admin")
    parser.add_argument("--credentials-file", default=None, help="файл KEY=VALUE с AEGIS_USERNAME/AEGIS_PASSWORD (0600)")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--dry-run", action="store_true", help="только прочитать и напечатать план")
    parser.add_argument("--ca-file", default=None, help="файл CA для https со своим центром сертификации")
    parser.add_argument("--timeout", type=float, default=300, help="ожидание проверки, секунд")
    parser.add_argument("--insecure-http", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--poll-interval", type=float, default=2, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        username, password = demo_seed.read_credentials(args.credentials_file)
        username = args.username or username or "admin"
        if not password:
            raise SeedError("задайте пароль в AEGIS_PASSWORD или в --credentials-file")
        dataset = Path(args.dataset)
        if not dataset.is_file():
            raise SeedError(f"файл набора не найден: {dataset} (python scripts/gen_ml_demo_dataset.py)")
        client = demo_seed.Client(args.base_url, args.ca_file, args.insecure_http)
        client.login(username, password)
        return run(client, dataset, args.dry_run, timeout=args.timeout, poll=args.poll_interval)
    except demo_seed.TransientError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    except SeedError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError) as exc:
        print(f"ОШИБКА: неожиданный формат ответа: {exc!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
