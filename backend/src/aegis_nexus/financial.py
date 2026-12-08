"""FIN-1.0: чистые функции финансового модуля (перевод результатов моделирования в тенге).

Без БД и FastAPI. Источник истины — docs/fin/FIN-1.0.md. Везде Decimal, без float.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

FIN_METHOD_VERSION = "FIN-1.0"
CURRENCY = "KZT"

LIKELIHOOD_FREQUENCY_SCALE: dict[int, Decimal] = {
    1: Decimal("0.1"),
    2: Decimal("0.3"),
    3: Decimal("1"),
    4: Decimal("3"),
    5: Decimal("10"),
}

# Коды пометок (§6).
NOTE_DATA_LOSS_NOT_CALCULATED = "data_loss_not_calculated"
NOTE_DETERMINISTIC_CONDITIONAL = "deterministic_conditional"
NOTE_SERVICE_WITHOUT_PARAMETERS = "service_without_parameters"
NOTE_PARTIAL_PARAMETERS = "partial_parameters"
NOTE_UNRECOVERED_TO_HORIZON = "unrecovered_to_horizon"
NOTE_NO_PARAMETERS_IN_MODEL = "no_parameters_in_model"
NOTE_SYNTHETIC_PARAMETERS = "synthetic_parameters"
NOTE_FREQUENCY_FROM_LIKELIHOOD_SCALE = "frequency_from_likelihood_scale"
NOTE_RESIDUAL_USES_INHERENT_LOSS = "residual_uses_inherent_loss"
NOTE_NO_ASSESSMENT = "no_assessment"
NOTE_NO_SOURCE_RUN = "no_source_run"
NOTE_SOURCE_RUN_WITHOUT_FINANCIAL = "source_run_without_financial"
NOTE_FREQUENCY_ASSUMED_ONE_PER_YEAR = "frequency_assumed_one_per_year"
NOTE_CONTROL_COSTS_NOT_SET = "control_costs_not_set"
NOTE_PARTIAL_CONTROL_COSTS = "partial_control_costs"
NOTE_NOT_PAYING_BACK = "not_paying_back"

_PARAM_FIELDS = (
    "revenue_loss_per_hour_kzt",
    "incident_fixed_cost_kzt",
    "rto_breach_penalty_kzt",
)
_ZERO = Decimal("0")
_ONE = Decimal("1")
_SIXTY = Decimal("60")
_CENT = Decimal("0.01")
_HOURS_Q = Decimal("0.0001")
_SHARE_Q = Decimal("0.000001")
_ROSI_Q = Decimal("0.0001")


# ---------------------------------------------------------------- helpers


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _round(value: Decimal, quantum: Decimal = _CENT) -> Decimal:
    return value.quantize(quantum, rounding=ROUND_HALF_UP)


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(_round(value), "f")


def _plain(value: Decimal | None) -> str | None:
    """Десятичная строка без экспоненты и хвостовых нулей."""
    if value is None:
        return None
    return format(value.normalize(), "f")


def _quantile(values: list[Decimal], fraction: Decimal) -> Decimal:
    """Копия monte_carlo._quantile (линейная интерполяция); monte_carlo.py не меняем."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * Decimal(len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - Decimal(lower)
    return ordered[lower] * (Decimal("1") - weight) + ordered[upper] * weight


def _param(params: dict | None, key: str) -> Decimal | None:
    return _dec(params.get(key)) if params else None


def _params_lookup(params_by_service_id: dict, service_id: Any) -> dict | None:
    if service_id in params_by_service_id:
        return params_by_service_id[service_id]
    return params_by_service_id.get(str(service_id))


# ---------------------------------------------------------------- §2


def service_event_loss(
    service_result: dict,
    params: dict | None,
    *,
    max_steps: int,
    step_duration_minutes: Decimal,
) -> dict:
    """Ущерб по одному сервису за одно событие (§2). Значения не округляются."""
    step_minutes = _dec(step_duration_minutes) or _ZERO
    first_impact = service_result.get("first_impact_step")
    recovery = service_result.get("simulated_recovery_minutes")
    affected = first_impact is not None

    unrecovered = False
    if not affected:
        downtime_minutes = _ZERO
    elif recovery is not None:
        downtime_minutes = _dec(recovery)
    else:
        downtime_minutes = Decimal(max_steps + 1 - int(first_impact)) * step_minutes
        unrecovered = True
    downtime_hours = downtime_minutes / _SIXTY

    rto_target = service_result.get("rto_target_minutes")
    rto_breached = None if rto_target is None else downtime_minutes > _dec(rto_target)

    rate = _param(params, "revenue_loss_per_hour_kzt")
    fixed = _param(params, "incident_fixed_cost_kzt")
    penalty = _param(params, "rto_breach_penalty_kzt")
    missing = [
        name
        for name, value in (
            ("revenue_loss_per_hour_kzt", rate),
            ("incident_fixed_cost_kzt", fixed),
            ("rto_breach_penalty_kzt", penalty),
        )
        if value is None
    ]

    base = {
        "service_id": service_result.get("service_id"),
        "affected": affected,
        "downtime_minutes": downtime_minutes,
        "downtime_hours": downtime_hours,
        "unrecovered_to_horizon": unrecovered,
        "rto_target_minutes": rto_target,
        "rto_breached": rto_breached,
        "missing_parameters": missing,
        "data_loss": "not_calculated",
    }
    if len(missing) == len(_PARAM_FIELDS):
        return {
            **base,
            "status": "no_parameters",
            "revenue_loss_kzt": None,
            "rto_breach_penalty_kzt": None,
            "incident_fixed_cost_kzt": None,
            "loss_kzt": None,
        }

    revenue = None if rate is None else downtime_hours * rate
    penalty_amount = None if penalty is None else (penalty if rto_breached else _ZERO)
    fixed_amount = None if fixed is None else (fixed if affected else _ZERO)
    loss = sum(
        (part for part in (revenue, penalty_amount, fixed_amount) if part is not None), _ZERO
    )
    return {
        **base,
        "status": "calculated",
        "revenue_loss_kzt": revenue,
        "rto_breach_penalty_kzt": penalty_amount,
        "incident_fixed_cost_kzt": fixed_amount,
        "loss_kzt": loss,
    }


# ---------------------------------------------------------------- §3


def _snapshot_service(service_id: Any, row: dict | None) -> dict:
    row = row or {}
    is_synthetic = row.get("is_synthetic")
    return {
        "service_id": str(service_id),
        "revenue_loss_per_hour_kzt": _money(_dec(row.get("revenue_loss_per_hour_kzt"))),
        "data_loss_cost_per_hour_kzt": _money(_dec(row.get("data_loss_cost_per_hour_kzt"))),
        "incident_fixed_cost_kzt": _money(_dec(row.get("incident_fixed_cost_kzt"))),
        "rto_breach_penalty_kzt": _money(_dec(row.get("rto_breach_penalty_kzt"))),
        "is_synthetic": None if is_synthetic is None else bool(is_synthetic),
        "row_version": row.get("row_version"),
    }


def _snapshot_control_set(control_set_params: dict | None) -> dict | None:
    if not control_set_params:
        return None
    set_id = control_set_params.get("control_set_id")
    is_synthetic = control_set_params.get("is_synthetic")
    return {
        "control_set_id": None if set_id is None else str(set_id),
        "implementation_cost_kzt": _money(_dec(control_set_params.get("implementation_cost_kzt"))),
        "annual_maintenance_kzt": _money(_dec(control_set_params.get("annual_maintenance_kzt"))),
        "is_synthetic": None if is_synthetic is None else bool(is_synthetic),
        "row_version": control_set_params.get("row_version"),
    }


def _build_snapshot(
    service_ids: list[Any], params_by_service_id: dict, control_set_params: dict | None
) -> tuple[dict, bool, bool]:
    services = [
        _snapshot_service(sid, _params_lookup(params_by_service_id, sid)) for sid in service_ids
    ]
    control_set = _snapshot_control_set(control_set_params)
    any_row = any(_params_lookup(params_by_service_id, sid) for sid in service_ids)
    synthetic = any(s["is_synthetic"] for s in services) or bool(
        control_set and control_set["is_synthetic"]
    )
    return {"services": services, "control_set": control_set}, any_row, synthetic


def _common_notes(
    statuses: list[str], missing: list[list[str]], any_row: bool, synthetic: bool
) -> set[str]:
    notes = {NOTE_DATA_LOSS_NOT_CALCULATED}
    if any(status == "no_parameters" for status in statuses):
        notes.add(NOTE_SERVICE_WITHOUT_PARAMETERS)
    if any(
        status == "calculated" and absent
        for status, absent in zip(statuses, missing, strict=True)
    ):
        notes.add(NOTE_PARTIAL_PARAMETERS)
    if not any_row:
        notes.add(NOTE_NO_PARAMETERS_IN_MODEL)
    if synthetic:
        notes.add(NOTE_SYNTHETIC_PARAMETERS)
    return notes


def build_deterministic_financial(
    service_results: list[dict],
    params_by_service_id: dict,
    control_set_params: dict | None,
    *,
    max_steps: int,
    step_duration_minutes: Decimal,
) -> dict:
    """Блок `financial` для детерминированной прогонки (§3)."""
    service_ids = [item["service_id"] for item in service_results]
    snapshot, any_row, synthetic = _build_snapshot(
        service_ids, params_by_service_id, control_set_params
    )
    rows: list[dict] = []
    total = _ZERO
    calculated = 0
    without = 0
    complete = bool(service_results)
    statuses: list[str] = []
    missing_lists: list[list[str]] = []
    unrecovered_any = False
    for item in service_results:
        loss = service_event_loss(
            item,
            _params_lookup(params_by_service_id, item["service_id"]),
            max_steps=max_steps,
            step_duration_minutes=step_duration_minutes,
        )
        statuses.append(loss["status"])
        missing_lists.append(loss["missing_parameters"])
        unrecovered_any = unrecovered_any or loss["unrecovered_to_horizon"]
        if loss["status"] == "calculated":
            calculated += 1
            total += _round(loss["loss_kzt"])
            if loss["missing_parameters"]:
                complete = False
        else:
            without += 1
            complete = False
        rows.append(
            {
                "service_id": str(loss["service_id"]),
                "status": loss["status"],
                "affected": loss["affected"],
                "downtime_minutes": _plain(loss["downtime_minutes"]),
                "downtime_hours": format(_round(loss["downtime_hours"], _HOURS_Q), "f"),
                "unrecovered_to_horizon": loss["unrecovered_to_horizon"],
                "rto_target_minutes": loss["rto_target_minutes"],
                "rto_breached": loss["rto_breached"],
                "revenue_loss_kzt": _money(loss["revenue_loss_kzt"]),
                "rto_breach_penalty_kzt": _money(loss["rto_breach_penalty_kzt"]),
                "incident_fixed_cost_kzt": _money(loss["incident_fixed_cost_kzt"]),
                "loss_kzt": _money(loss["loss_kzt"]),
                "missing_parameters": list(loss["missing_parameters"]),
                "data_loss": "not_calculated",
                "monte_carlo": None,
            }
        )
    notes = _common_notes(statuses, missing_lists, any_row, synthetic)
    notes.add(NOTE_DETERMINISTIC_CONDITIONAL)
    if unrecovered_any:
        notes.add(NOTE_UNRECOVERED_TO_HORIZON)
    return {
        "method_version": FIN_METHOD_VERSION,
        "currency": CURRENCY,
        "mode": "deterministic",
        "is_synthetic": synthetic,
        "params_snapshot": snapshot,
        "services": rows,
        "total": {
            "loss_kzt": _money(total) if calculated else None,
            "mean_kzt": None,
            "p50_kzt": None,
            "p90_kzt": None,
            "p95_kzt": None,
            "services_calculated": calculated,
            "services_without_parameters": without,
            "complete": complete,
        },
        "notes": sorted(notes),
    }


# ---------------------------------------------------------------- §3.1


def _aggregates(values: list[Decimal]) -> dict[str, Decimal] | None:
    if not values:
        return None
    return {
        "mean_kzt": sum(values, _ZERO) / Decimal(len(values)),
        "p50_kzt": _quantile(values, Decimal("0.50")),
        "p90_kzt": _quantile(values, Decimal("0.90")),
        "p95_kzt": _quantile(values, Decimal("0.95")),
    }


class MonteCarloFinancialAccumulator:
    """Накопитель ущерба по итерациям Монте-Карло: хранит только неокруглённые суммы."""

    def __init__(
        self,
        params_by_service_id: dict,
        *,
        max_steps: int,
        step_duration_minutes: Decimal,
    ) -> None:
        self._params = params_by_service_id
        self._max_steps = max_steps
        self._step = step_duration_minutes
        self._iterations = 0
        self._service_losses: dict[str, list[Decimal]] = {}
        self._totals: list[Decimal | None] = []
        self._counters: dict[str, dict[str, int]] = {}
        self._status: dict[str, tuple[str, list[str]]] = {}
        self._rto_target: dict[str, Any] = {}
        self._unrecovered_any = False

    def add_iteration(self, service_results: list[dict]) -> None:
        self._iterations += 1
        iteration_total = _ZERO
        any_calculated = False
        for item in service_results:
            key = str(item["service_id"])
            loss = service_event_loss(
                item,
                _params_lookup(self._params, item["service_id"]),
                max_steps=self._max_steps,
                step_duration_minutes=self._step,
            )
            counters = self._counters.setdefault(
                key, {"affected": 0, "unrecovered": 0, "rto_breach": 0}
            )
            counters["affected"] += int(loss["affected"])
            counters["unrecovered"] += int(loss["unrecovered_to_horizon"])
            counters["rto_breach"] += int(loss["rto_breached"] is True)
            self._unrecovered_any = self._unrecovered_any or loss["unrecovered_to_horizon"]
            self._status[key] = (loss["status"], loss["missing_parameters"])
            self._rto_target.setdefault(key, loss["rto_target_minutes"])
            bucket = self._service_losses.setdefault(key, [])
            if loss["status"] == "calculated":
                bucket.append(loss["loss_kzt"])
                iteration_total += loss["loss_kzt"]
                any_calculated = True
        self._totals.append(iteration_total if any_calculated else None)

    def _fallback_status(self, service_id: Any) -> tuple[str, list[str]]:
        """Сервис не встречался в итерациях: статус только по параметрам."""
        params = _params_lookup(self._params, service_id)
        missing = [name for name in _PARAM_FIELDS if _param(params, name) is None]
        status = "no_parameters" if len(missing) == len(_PARAM_FIELDS) else "calculated"
        return status, missing

    def build(self, service_ids_in_order: list[Any], control_set_params: dict | None) -> dict:
        count = Decimal(self._iterations) if self._iterations else None
        snapshot, any_row, synthetic = _build_snapshot(
            list(service_ids_in_order), self._params, control_set_params
        )
        rows: list[dict] = []
        statuses: list[str] = []
        missing_lists: list[list[str]] = []
        calculated = 0
        without = 0
        complete = bool(service_ids_in_order)

        def share(value: int) -> str | None:
            if count is None:
                return None
            return format(_round(Decimal(value) / count, _SHARE_Q), "f")

        for sid in service_ids_in_order:
            key = str(sid)
            status, missing = self._status.get(key) or self._fallback_status(sid)
            statuses.append(status)
            missing_lists.append(missing)
            counters = self._counters.get(key, {"affected": 0, "unrecovered": 0, "rto_breach": 0})
            agg = (
                _aggregates(self._service_losses.get(key, [])) if status == "calculated" else None
            )
            if status == "calculated":
                calculated += 1
                if missing:
                    complete = False
            else:
                without += 1
                complete = False
            rows.append(
                {
                    "service_id": key,
                    "status": status,
                    "affected": None,
                    "downtime_minutes": None,
                    "downtime_hours": None,
                    "unrecovered_to_horizon": None,
                    "rto_target_minutes": self._rto_target.get(key),
                    "rto_breached": None,
                    "revenue_loss_kzt": None,
                    "rto_breach_penalty_kzt": None,
                    "incident_fixed_cost_kzt": None,
                    "loss_kzt": _money(agg["mean_kzt"]) if agg else None,
                    "missing_parameters": list(missing),
                    "data_loss": "not_calculated",
                    "monte_carlo": {
                        "mean_kzt": _money(agg["mean_kzt"]) if agg else None,
                        "p50_kzt": _money(agg["p50_kzt"]) if agg else None,
                        "p90_kzt": _money(agg["p90_kzt"]) if agg else None,
                        "p95_kzt": _money(agg["p95_kzt"]) if agg else None,
                        "affected_share": share(counters["affected"]),
                        "unrecovered_share": share(counters["unrecovered"]),
                        "rto_breach_share": share(counters["rto_breach"]),
                    },
                }
            )
        totals = [value for value in self._totals if value is not None]
        total_agg = _aggregates(totals) if totals and len(totals) == len(self._totals) else None
        notes = _common_notes(statuses, missing_lists, any_row, synthetic)
        if self._unrecovered_any:
            notes.add(NOTE_UNRECOVERED_TO_HORIZON)
        return {
            "method_version": FIN_METHOD_VERSION,
            "currency": CURRENCY,
            "mode": "monte_carlo",
            "is_synthetic": synthetic,
            "params_snapshot": snapshot,
            "services": rows,
            "total": {
                "loss_kzt": _money(total_agg["mean_kzt"]) if total_agg else None,
                "mean_kzt": _money(total_agg["mean_kzt"]) if total_agg else None,
                "p50_kzt": _money(total_agg["p50_kzt"]) if total_agg else None,
                "p90_kzt": _money(total_agg["p90_kzt"]) if total_agg else None,
                "p95_kzt": _money(total_agg["p95_kzt"]) if total_agg else None,
                "services_calculated": calculated,
                "services_without_parameters": without,
                "complete": complete,
            },
            "notes": sorted(notes),
        }


# ---------------------------------------------------------------- §4


def effective_frequency(explicit: Any, likelihood: Any) -> tuple[Decimal | None, str | None]:
    """Частота в год: явная ("assessment") или по шкале вероятности ("likelihood_scale")."""
    value = _dec(explicit)
    if value is not None:
        return value, "assessment"
    if likelihood is not None and int(likelihood) in LIKELIHOOD_FREQUENCY_SCALE:
        return LIKELIHOOD_FREQUENCY_SCALE[int(likelihood)], "likelihood_scale"
    return None, None


def risk_ale(
    *,
    single_loss_kzt: Decimal | str | None,
    assessment: dict | None,
    source: str | None = None,
) -> dict:
    """Блок RiskFinancial (§4). `source`: no_source_run | source_run_without_financial | None.

    assessment: dict с ключами annual_frequency, likelihood, residual_annual_frequency,
    residual_likelihood (значения могут быть None).
    """
    loss = _dec(single_loss_kzt)
    notes: set[str] = set()
    if source in (NOTE_NO_SOURCE_RUN, NOTE_SOURCE_RUN_WITHOUT_FINANCIAL):
        notes.add(source)
    if assessment is None:
        notes.add(NOTE_NO_ASSESSMENT)
    if loss is None and not notes:
        notes.add(NOTE_SOURCE_RUN_WITHOUT_FINANCIAL)

    result: dict[str, Any] = {
        "method_version": FIN_METHOD_VERSION,
        "currency": CURRENCY,
        "single_loss_kzt": None,
        "annual_frequency": None,
        "annual_frequency_source": None,
        "ale_kzt": None,
        "residual_annual_frequency": None,
        "residual_annual_frequency_source": None,
        "residual_ale_kzt": None,
        "ale_reduction_kzt": None,
        "notes": sorted(notes),
    }
    if notes or assessment is None or loss is None:
        return result

    frequency, source_kind = effective_frequency(
        assessment.get("annual_frequency"), assessment.get("likelihood")
    )
    residual, residual_source = effective_frequency(
        assessment.get("residual_annual_frequency"), assessment.get("residual_likelihood")
    )
    ale = None if frequency is None else frequency * loss
    residual_ale = None if residual is None else residual * loss
    result.update(
        {
            "single_loss_kzt": _money(loss),
            "annual_frequency": _plain(frequency),
            "annual_frequency_source": source_kind,
            "ale_kzt": _money(ale),
            "residual_annual_frequency": _plain(residual),
            "residual_annual_frequency_source": residual_source,
            "residual_ale_kzt": _money(residual_ale),
        }
    )
    if ale is not None and residual_ale is not None:
        result["ale_reduction_kzt"] = _money(ale - residual_ale)
    if residual_ale is not None:
        notes.add(NOTE_RESIDUAL_USES_INHERENT_LOSS)
    if "likelihood_scale" in (source_kind, residual_source):
        notes.add(NOTE_FREQUENCY_FROM_LIKELIHOOD_SCALE)
    result["notes"] = sorted(notes)
    return result


# ---------------------------------------------------------------- §5


def comparison_financial(
    *,
    baseline_financial: dict | None,
    treated_financial: dict | None,
    annual_frequency: Decimal | None,
    frequency_source: str,
    risk_id: str | None,
) -> dict | None:
    """Блок `financial` сравнения «без мер / с мерами» (§5)."""
    if not baseline_financial or not treated_financial:
        return None
    baseline = _dec((baseline_financial.get("total") or {}).get("loss_kzt"))
    treated = _dec((treated_financial.get("total") or {}).get("loss_kzt"))
    if baseline is None or treated is None:
        return None

    notes: set[str] = set()
    frequency = _dec(annual_frequency)
    source = frequency_source
    if frequency is None:
        frequency = _ONE
        source = "assumed_one_per_year"
    if source == "assumed_one_per_year":
        notes.add(NOTE_FREQUENCY_ASSUMED_ONE_PER_YEAR)

    control_set = (treated_financial.get("params_snapshot") or {}).get("control_set") or {}
    implementation = _dec(control_set.get("implementation_cost_kzt"))
    maintenance = _dec(control_set.get("annual_maintenance_kzt"))

    delta_ale = frequency * (baseline - treated)
    cost_parts = [value for value in (implementation, maintenance) if value is not None]
    cost = sum(cost_parts, _ZERO) if cost_parts else None
    costs_set = cost is not None and cost != 0
    if not costs_set:
        notes.add(NOTE_CONTROL_COSTS_NOT_SET)
    elif len(cost_parts) == 1:
        notes.add(NOTE_PARTIAL_CONTROL_COSTS)

    rosi = rosi_percent = payback = pays_back = None
    if costs_set:
        rosi = _round((delta_ale - cost) / cost, _ROSI_Q)
        rosi_percent = _round((delta_ale - cost) / cost * Decimal("100"))
        net = delta_ale - (maintenance or _ZERO)
        if net > 0:
            pays_back = True
            payback = None if implementation is None else _round(implementation / net)
        else:
            pays_back = False
            notes.add(NOTE_NOT_PAYING_BACK)

    return {
        "method_version": FIN_METHOD_VERSION,
        "currency": CURRENCY,
        "annual_frequency": _plain(frequency),
        "annual_frequency_source": source,
        "risk_id": None if risk_id is None else str(risk_id),
        "baseline_loss_kzt": _money(baseline),
        "treated_loss_kzt": _money(treated),
        "loss_reduction_kzt": _money(baseline - treated),
        "baseline_ale_kzt": _money(frequency * baseline),
        "treated_ale_kzt": _money(frequency * treated),
        "ale_reduction_kzt": _money(delta_ale),
        "implementation_cost_kzt": _money(implementation),
        "annual_maintenance_kzt": _money(maintenance),
        "first_year_cost_kzt": _money(cost),
        "rosi": None if rosi is None else format(rosi, "f"),
        "rosi_percent": None if rosi_percent is None else format(rosi_percent, "f"),
        "payback_years": None if payback is None else format(payback, "f"),
        "pays_back": pays_back,
        "notes": sorted(notes),
    }
