"""examples/ml/synthetic_incidents.csv и scripts/gen_ml_demo_dataset.py.

Набор для демонстрации экспериментального обучения (docs/fin/ML_DEMO.md): синтетический, детерминированный,
проходит ту же проверку и профилирование, что сервер применяет к загрузке, и пригоден для подготовки и обучения
существующим алгоритмом (ridge-closed-form-1). Без БД и сети: вызываются сами функции сервера и воркера.
"""

from __future__ import annotations

from collections import Counter
import importlib.util
from pathlib import Path
import random
import re
import sys
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "gen_ml_demo_dataset.py"
DATASET = ROOT / "examples" / "ml" / "synthetic_incidents.csv"
SRC = ROOT / "backend" / "src"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not DATASET.is_file(),
                                reason="repository checkout only (scripts/ and examples/ are not in the API image)")

if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.append(str(SRC))  # настоящий код сервера и воркера; в установленном окружении уже доступен

TARGET = "incident_next_30d"
GROUP = "asset_group"


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_ml_demo_dataset", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = load_generator()


# ----------------------------------------------------------------------------- generator: determinism


def test_generator_is_deterministic():
    assert gen.build() == gen.build()
    assert gen.build(seed=1, groups=12) == gen.build(seed=1, groups=12)


def test_other_seed_gives_other_data():
    assert gen.build(seed=gen.SEED + 1, groups=24) != gen.build(seed=gen.SEED, groups=24)


def test_committed_file_is_exactly_the_generator_output():
    assert DATASET.read_bytes() == gen.build(), "перегенерируйте: python scripts/gen_ml_demo_dataset.py"


def test_check_mode_reports_a_difference(tmp_path, capsys):
    copy = tmp_path / "copy.csv"
    copy.write_bytes(DATASET.read_bytes())
    assert gen.main(["--output", str(copy), "--check"]) == 0
    copy.write_bytes(DATASET.read_bytes() + b"x")
    assert gen.main(["--output", str(copy), "--check"]) == 1
    capsys.readouterr()


def test_file_format_is_plain_utf8_lf_without_bom_or_quotes():
    raw = DATASET.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw and b'"' not in raw and raw.endswith(b"\n")
    raw.decode("utf-8")


# ---------------------------------------------------------------------------------- shape and content


def records() -> list[dict[str, str]]:
    lines = DATASET.read_text(encoding="utf-8").splitlines()
    header = lines[0].split(",")
    return [dict(zip(header, line.split(","), strict=True)) for line in lines[1:]]


def test_shape_and_columns():
    rows = records()
    assert len(rows) == 2400
    assert tuple(rows[0]) == gen.COLUMNS and len(gen.COLUMNS) == 14
    groups = Counter(row[GROUP] for row in rows)
    assert len(groups) == 240 and set(groups.values()) == {10}
    assert 40_000 < DATASET.stat().st_size < 1_000_000


def test_label_is_binary_and_not_degenerate():
    rows = records()
    labels = Counter(row[TARGET] for row in rows)
    assert set(labels) == {"0", "1"}
    assert 0.10 <= labels["1"] / len(rows) <= 0.40


def test_cells_are_synthetic_and_carry_no_personal_or_secret_looking_data():
    from aegis_nexus.external_dataset_detectors import column_name_codes, value_codes

    rows = records()
    for column in gen.COLUMNS:
        assert column_name_codes(column) == [], column
    assert all(re.fullmatch(r"GRP-\d{3}", row[GROUP]) for row in rows)
    for column in gen.COLUMNS:
        for cell in {row[column] for row in rows}:
            assert list(value_codes(cell)) == [], (column, cell)
    assert not any("@" in cell or "http" in cell for row in rows for cell in row.values())


def test_values_stay_in_the_ranges_implied_by_column_names():
    for row in records():
        assert 0 <= float(row["cpu_load_pct"]) <= 100 and 0 <= float(row["memory_load_pct"]) <= 100
        assert 0 <= float(row["disk_free_ratio"]) <= 1 and 0 <= float(row["error_rate"]) <= 1
        assert float(row["latency_p95_ms"]) >= 0 and int(row["hours_since_backup"]) >= 0
        assert row["edr_agent_installed"] in {"true", "false"}


# ------------------------------------------------ the validation and profiling the server applies


def test_upload_content_check_accepts_the_file():
    from aegis_nexus.external_dataset_storage import _validate_content
    from aegis_nexus.settings import Settings

    max_bytes = Settings.model_fields["ml_dataset_max_bytes"].default
    assert DATASET.stat().st_size < max_bytes
    _validate_content(DATASET, "csv", max_bytes)  # raises AssetUploadError otherwise


def test_csv_reader_and_profiler_pass_without_blocking_findings():
    from aegis_nexus.external_dataset_profiling import profile_quarantined_file
    from aegis_nexus.settings import Settings

    outcome = profile_quarantined_file(
        DATASET, "csv",
        max_rows=Settings.model_fields["ml_profile_max_rows"].default,
        distinct_budget=Settings.model_fields["ml_profile_distinct_budget"].default,
        fingerprint_key=b"k" * 32,
        target_column=TARGET,
    )
    assert outcome.status == "profiled", outcome.failure_code
    assert outcome.summary["row_count"] == 2400 and outcome.summary["column_count"] == 14
    assert outcome.summary["duplicate_row_count"] == 0 and outcome.summary["missing_cell_count"] == 0
    # ни одной находки: нечего разбирать вручную, ни одна колонка не получает класс чувствительности
    assert [(f.code, f.severity) for f in outcome.findings] == []
    assert {c.sensitivity for c in outcome.columns} == {"none"}
    types = {c.normalized_name: c.inferred_type for c in outcome.columns}
    assert types[TARGET] == "integer" and types["edr_agent_installed"] == "boolean"
    assert types["cpu_load_pct"] == "number" and types["env_zone"] == "string"
    assert outcome.summary["row_count"] <= Settings.model_fields["ml_worker_max_rows"].default


def test_row_count_is_within_the_worker_limit():
    from aegis_nexus.settings import Settings

    assert 2400 <= Settings.model_fields["ml_worker_max_rows"].default


# ----------------------------- preparation and experimental training with the real worker functions

NUMERIC = {"kind": "numeric", "missing": "median", "scale": "zscore", "outliers": "none"}
CATEGORICAL = {"kind": "categorical", "missing": "category", "max_categories": 20, "min_frequency": 5}
BOOLEAN = {"kind": "boolean", "missing": "category"}
NUMERIC_COLUMNS = ("cpu_load_pct", "memory_load_pct", "disk_free_ratio", "days_since_patch", "open_critical_vulns",
                   "failed_logins_24h", "error_rate", "latency_p95_ms", "hours_since_backup")


def mapping_document() -> dict:
    """Mapping, который интерфейс предлагает по профилю (suggestMapping): группа, цель, остальное — признаки."""
    columns: list[dict] = [{"column": GROUP, "role": "group"}]
    columns += [{"column": c, "role": "feature", "feature_type": "categorical", "transform": CATEGORICAL}
                for c in ("env_zone", "asset_class")]
    columns += [{"column": c, "role": "feature", "feature_type": "numeric", "transform": NUMERIC}
                for c in NUMERIC_COLUMNS]
    columns.append({"column": "edr_agent_installed", "role": "feature", "feature_type": "boolean", "transform": BOOLEAN})
    columns.append({"column": TARGET, "role": "target"})
    return {
        "feature_schema_version": "ext-fs-1",
        "target": {"column": TARGET, "kind": "binary", "positive_label": "1"},
        "split": {"strategy": "group", "fractions_percent": {"train": 70, "validation": 15, "test": 15},
                  "embargo_seconds": 0, "min_rows": {"train": 30, "validation": 10, "test": 10},
                  "min_positive": {"train": 5, "validation": 2, "test": 2}, "dedup": "none"},
        "columns": columns,
    }


def test_mapping_covers_every_profiled_column_and_is_supported_by_the_worker():
    from aegis_nexus.ml_prepare.pipeline import unsupported_reason

    document = mapping_document()
    assert unsupported_reason(document) is None
    assert {c["column"] for c in document["columns"]} == set(gen.COLUMNS)  # policy: mapping.column_missing otherwise


@pytest.mark.parametrize("key", [b"a" * 32, b"b" * 32, b"c" * 32])
def test_worker_prepares_and_trains_on_the_dataset(key):
    from aegis_nexus.ml_prepare.load import load_columns
    from aegis_nexus.ml_prepare.pipeline import PinnedChecksums, PrepJobInput, _spec
    from aegis_nexus.ml_prepare.preprocess import design_matrix, fit_parameters
    from aegis_nexus.ml_prepare.split import assign_groups, check_split
    from aegis_nexus.ml_prepare.train import _metrics, _predict, fit_ridge

    document = mapping_document()
    zeros = "0" * 64
    pinned = PinnedChecksums(zeros, zeros, zeros, zeros)
    job = PrepJobInput(
        job_id=UUID(int=1), organization_id=UUID(int=2), mapping_id=UUID(int=3), mapping_status="approved",
        blockers=(), row_count=2400, asset_format="csv", path=DATASET, profile_columns=gen.COLUMNS,
        mapping_document=document, pinned=pinned, current=pinned, config_checksum=zeros,
    )
    spec, minimums, train, validation = _spec(job)
    data, rows = load_columns(DATASET, "csv", spec, max_rows=50_000)
    assert rows == 2400
    outcome = assign_groups(data.group, key=key, organization_id=job.organization_id, mapping_id=job.mapping_id,
                            train=train, validation=validation)
    check_split(outcome, minimums)  # min_rows 30/10/10: split.min_rows would be raised otherwise
    assert outcome.overlap == 0 and outcome.rows == (1680, 360, 360) and outcome.groups == (168, 36, 36)

    parameters, summary = fit_parameters(data, outcome.part, spec.features)
    matrix = design_matrix(data, outcome.part, spec.features, parameters)
    target = [1.0 if value == 1.0 else 0.0 for value in data.target]
    order = [i for i, part in enumerate(outcome.part) if part == 0]
    random.Random(20261129).shuffle(order)
    weights = fit_ridge(matrix, target, alpha=1.0, order=order)
    for name, index in (("validation", 1), ("test", 2)):
        members = [i for i, part in enumerate(outcome.part) if part == index]
        metrics = _metrics("binary", [_predict(weights, matrix[i]) for i in members], [target[i] for i in members])
        assert metrics["positives"] >= 2 and metrics["rows"] == 360, name  # min_positive 5/2/2 is met with margin
        assert float(metrics["auc"]) > 0.6, (name, metrics)  # the invented dependency is learnable
    assert summary.design_width > len(NUMERIC_COLUMNS)


def test_column_names_are_stable():
    # защита от случайной смены состава колонок: docs/fin/ML_DEMO.md и examples/ml/README.md называют их по именам
    assert list(gen.COLUMNS) == [
        "asset_group", "env_zone", "asset_class", "cpu_load_pct", "memory_load_pct", "disk_free_ratio",
        "days_since_patch", "open_critical_vulns", "failed_logins_24h", "error_rate", "latency_p95_ms",
        "hours_since_backup", "edr_agent_installed", "incident_next_30d",
    ]
