#!/usr/bin/env python3
"""Детерминированный генератор СИНТЕТИЧЕСКОГО набора для демонстрации экспериментального обучения.

Пишет examples/ml/synthetic_incidents.csv: 2400 строк (240 синтетических кластеров сервисов по 10
недельных наблюдений), 14 колонок, бинарная цель `incident_next_30d`. Данные вымышлены: никаких реальных
организаций, людей, адресов, учётных записей и значений из реальных систем; кластеры названы GRP-001…GRP-240.
Генератор использует только стандартную библиотеку и фиксированный seed (random.Random), число значений
фиксированной точности пишется явным форматом, поэтому файл побайтно воспроизводим на любой платформе
(переводы строк всегда LF).

Устройство данных (для честного показа жюри): вероятность инцидента растёт с загрузкой, давностью
патча, числом критичных уязвимостей, неудачными входами и ошибками, и падает при установленном EDR-агенте
и свежей резервной копии; у кластера есть собственный «базовый риск». Это придуманная зависимость,
а не реальная статистика: метрики на таком наборе показывают только то, что конвейер работает.

  python scripts/gen_ml_demo_dataset.py                 # записать examples/ml/synthetic_incidents.csv
  python scripts/gen_ml_demo_dataset.py --check         # сверить файл в репозитории с генератором (код выхода 1 при отличии)
  python scripts/gen_ml_demo_dataset.py --output out.csv --seed 7 --groups 60
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import random
import sys

SEED = 20261209
GROUPS = 240
ROWS_PER_GROUP = 10
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "examples" / "ml" / "synthetic_incidents.csv"

COLUMNS = (
    "asset_group",
    "env_zone",
    "asset_class",
    "cpu_load_pct",
    "memory_load_pct",
    "disk_free_ratio",
    "days_since_patch",
    "open_critical_vulns",
    "failed_logins_24h",
    "error_rate",
    "latency_p95_ms",
    "hours_since_backup",
    "edr_agent_installed",
    "incident_next_30d",
)

# (значение, вес, вклад в логит) — вклад зоны/класса в риск придуман для демонстрации.
ZONES = (("internal", 5, 0.0), ("dmz", 3, 0.55), ("edge", 2, 0.85), ("backup-site", 1, -0.35))
CLASSES = (("app-server", 4, 0.0), ("database", 2, 0.30), ("gateway", 2, 0.60),
           ("workstation-fleet", 3, -0.30), ("network-device", 2, 0.20))
CLASS_CPU_SHIFT = {"app-server": 8.0, "database": 12.0, "gateway": 4.0, "workstation-fleet": -12.0,
                   "network-device": -8.0}

INTERCEPT = -3.2


def _clip(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _weighted(rng: random.Random, options: tuple[tuple[str, int, float], ...]) -> tuple[str, float]:
    total = sum(weight for _, weight, _ in options)
    point = rng.random() * total
    for name, weight, effect in options:
        point -= weight
        if point < 0:
            return name, effect
    name, _, effect = options[-1]
    return name, effect


def _sigmoid(value: float) -> float:
    return 1.0 / (1.0 + math.exp(-value))


def generate_rows(seed: int = SEED, groups: int = GROUPS, rows_per_group: int = ROWS_PER_GROUP) -> list[list[str]]:
    """Строки набора как списки готовых текстовых ячеек (порядок колонок — COLUMNS)."""
    if groups < 1 or rows_per_group < 1:
        raise ValueError("groups and rows_per_group must be positive")
    rng = random.Random(seed)
    rows: list[list[str]] = []
    for number in range(1, groups + 1):
        zone, zone_effect = _weighted(rng, ZONES)
        asset_class, class_effect = _weighted(rng, CLASSES)
        base_risk = rng.gauss(0.0, 0.45)  # скрытый «базовый риск» кластера: объясняет, зачем нужен групповой split
        edr_probability = 0.55 if zone == "edge" else 0.9
        for _ in range(rows_per_group):
            cpu = _clip(rng.gauss(52.0 + CLASS_CPU_SHIFT[asset_class], 16.0), 2.0, 99.0)
            memory = _clip(rng.gauss(58.0, 15.0), 5.0, 99.0)
            disk_free = _clip(rng.gauss(0.36, 0.16), 0.02, 0.95)
            days_patch = min(int(rng.expovariate(1.0 / 32.0)), 180)
            vulns = min(int(rng.expovariate(1.0 / 1.4)), 9)
            logins = min(int(rng.expovariate(1.0 / 5.0)), 60)
            errors = _clip(abs(rng.gauss(0.012, 0.012)), 0.0, 0.2)
            latency = int(_clip(math.exp(rng.gauss(4.9, 0.55)), 12.0, 4000.0))
            backup = rng.randint(1, 96)
            edr = rng.random() < edr_probability

            logit = (
                INTERCEPT + zone_effect + class_effect + base_risk
                + 0.021 * (cpu - 52.0) + 0.012 * (memory - 58.0)
                + 0.010 * days_patch + 0.30 * vulns + 0.045 * logins
                + 14.0 * errors + 0.0009 * latency + 0.012 * backup
                - 0.85 * (1.0 if edr else 0.0) - 1.1 * (disk_free - 0.36)
                + rng.gauss(0.0, 0.55)
            )
            incident = rng.random() < _sigmoid(logit)
            rows.append([
                f"GRP-{number:03d}", zone, asset_class,
                f"{cpu:.1f}", f"{memory:.1f}", f"{disk_free:.3f}",
                str(days_patch), str(vulns), str(logins),
                f"{errors:.4f}", str(latency), str(backup),
                "true" if edr else "false", "1" if incident else "0",
            ])
    return rows


def render_csv(rows: list[list[str]]) -> bytes:
    """CSV в UTF-8 без BOM, переводы строк LF, без кавычек (в значениях нет запятых и кавычек)."""
    lines = [",".join(COLUMNS)] + [",".join(row) for row in rows]
    return ("\n".join(lines) + "\n").encode("utf-8")


def build(seed: int = SEED, groups: int = GROUPS, rows_per_group: int = ROWS_PER_GROUP) -> bytes:
    return render_csv(generate_rows(seed, groups, rows_per_group))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Генератор синтетического набора examples/ml/synthetic_incidents.csv")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="куда записать CSV")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--groups", type=int, default=GROUPS, help="число кластеров (по 10 строк)")
    parser.add_argument("--check", action="store_true", help="не писать: сверить существующий файл с генератором")
    args = parser.parse_args(argv)
    content = build(args.seed, args.groups)
    output = Path(args.output)
    if args.check:
        if not output.is_file() or output.read_bytes() != content:
            print(f"ОТЛИЧАЕТСЯ: {output} не совпадает с выводом генератора (seed {args.seed})", file=sys.stderr)
            return 1
        print(f"Совпадает: {output}")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    print(f"Записано: {output} ({len(content)} байт, {args.groups * ROWS_PER_GROUP} строк, seed {args.seed})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
