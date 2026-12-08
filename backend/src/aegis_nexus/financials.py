"""FIN-1.0 financial module, contract 0.23.0-working: shared schemas and helpers (docs/fin/FIN-1.0.md).

Phase A (contract and parameter storage). The calculation itself (damage, ALE, ROSI) is phase B; until then the
``financial`` blocks of results, risks and comparisons are ``null``, but their schemas are fully described here.

Amounts are decimal strings: ``^[0-9]{1,15}(\\.[0-9]{1,2})?$`` on input, always two decimals on output; ``null``
means "not set" and is never turned into 0.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

FINANCIAL_METHOD_VERSION = "FIN-1.0"
CURRENCY = "KZT"

MONEY_INPUT_PATTERN = r"^[0-9]{1,15}(\.[0-9]{1,2})?$"
MONEY_OUTPUT_PATTERN = r"^[0-9]{1,15}\.[0-9]{2}$"
DERIVED_MONEY_PATTERN = r"^-?[0-9]+\.[0-9]{2}$"
FREQUENCY_PATTERN = r"^[0-9]{1,4}(\.[0-9]{1,4})?$"

MoneyInput = Annotated[
    str,
    Field(pattern=MONEY_INPUT_PATTERN, description="Amount in tenge as a decimal string, up to 15 integer and 2 fraction digits"),
]
MoneyText = Annotated[
    str,
    Field(pattern=MONEY_OUTPUT_PATTERN, description="Amount in tenge as a decimal string with 2 fraction digits"),
]
DerivedMoneyText = Annotated[
    str,
    Field(pattern=DERIVED_MONEY_PATTERN, description="Calculated amount in tenge, decimal string with 2 fraction digits (may be negative)"),
]
FrequencyInput = Annotated[
    str,
    Field(pattern=FREQUENCY_PATTERN, description="Events per year, decimal string in [0, 1000] with up to 4 fraction digits"),
]
FrequencyText = Annotated[
    str,
    Field(pattern=FREQUENCY_PATTERN, description="Events per year as a decimal string without trailing zeros"),
]
ShareText = Annotated[str, Field(pattern=r"^[0-9]+(\.[0-9]+)?$", description="Share in [0, 1], decimal string with 6 fraction digits")]
RatioText = Annotated[str, Field(pattern=r"^-?[0-9]+(\.[0-9]+)?$", description="Decimal number as text")]

AnnualFrequencySource = Literal["assessment", "likelihood_scale"]
ComparisonFrequencySource = Literal["request", "risk_assessment", "risk_likelihood_scale", "assumed_one_per_year"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpenModel(BaseModel):
    """Documents a stored JSON document: named fields are described, any other field passes through."""

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------------------------------------ helpers

def format_money(value: Decimal | None) -> str | None:
    """numeric(18,2) -> '1234.50'; NULL stays None (never 0)."""
    if value is None:
        return None
    return f"{value:.2f}"


def format_frequency(value: Decimal | None) -> str | None:
    """numeric(12,4) -> '3', '0.25', '1000' (no trailing zeros)."""
    if value is None:
        return None
    return format(value.normalize(), "f")


def check_frequency_range(value: str | None) -> str | None:
    """The pattern fixes the shape; the range 0..1000 is checked here."""
    if value is not None and Decimal(value) > Decimal(1000):
        raise ValueError("annual frequency must be between 0 and 1000")
    return value


def comparison_selector_check(annual_frequency: str | None, risk_id: UUID | None) -> None:
    """annual_frequency and risk_id are alternatives: both at once is a request error (422)."""
    if annual_frequency is not None and risk_id is not None:
        raise ValueError("annual_frequency and risk_id are mutually exclusive")


# ------------------------------------------------------------------------------------------------ parameters (A-D)

class BusinessServiceFinancialsRead(StrictModel):
    """Financial parameters of one business service (0.23.0). A service without a row has all amounts null."""

    service_id: UUID
    external_key: str
    name: str
    rto_target_minutes: int | None
    currency: Literal["KZT"]
    revenue_loss_per_hour_kzt: MoneyText | None
    data_loss_cost_per_hour_kzt: MoneyText | None
    incident_fixed_cost_kzt: MoneyText | None
    rto_breach_penalty_kzt: MoneyText | None
    is_synthetic: bool
    row_version: int | None = Field(description="null while the service has no financial parameters row")
    updated_by: UUID | None
    updated_at: datetime | None


class BusinessServiceFinancialsPage(StrictModel):
    items: list[BusinessServiceFinancialsRead]
    total: int


class BusinessServiceFinancialsWrite(StrictModel):
    revenue_loss_per_hour_kzt: MoneyInput | None = None
    data_loss_cost_per_hour_kzt: MoneyInput | None = None
    incident_fixed_cost_kzt: MoneyInput | None = None
    rto_breach_penalty_kzt: MoneyInput | None = None
    is_synthetic: bool = False
    expected_row_version: int | None = Field(
        default=None,
        ge=1,
        description="null creates the row (409 if it already exists); a number must equal the current row_version (409 otherwise)",
    )


class ControlSetFinancialsRead(StrictModel):
    """Financial parameters of a control set (0.23.0). A set without a row has both amounts null."""

    control_set_id: UUID
    model_id: UUID
    currency: Literal["KZT"]
    implementation_cost_kzt: MoneyText | None
    annual_maintenance_kzt: MoneyText | None
    is_synthetic: bool
    row_version: int | None = Field(description="null while the control set has no financial parameters row")
    updated_by: UUID | None
    updated_at: datetime | None


class ControlSetFinancialsWrite(StrictModel):
    implementation_cost_kzt: MoneyInput | None = None
    annual_maintenance_kzt: MoneyInput | None = None
    is_synthetic: bool = False
    expected_row_version: int | None = Field(
        default=None,
        ge=1,
        description="null creates the row (409 if it already exists); a number must equal the current row_version (409 otherwise)",
    )


# ------------------------------------------------------------------------------------------------ risks (E, F)

class RiskFinancial(OpenModel):
    """ALE of a risk (FIN-1.0 section 4). Calculated when the risk is read, not stored. Since 0.23.0-working."""

    method_version: str
    currency: Literal["KZT"]
    single_loss_kzt: DerivedMoneyText | None = Field(default=None, description="Loss per event of the source run (SLE)")
    annual_frequency: FrequencyText | None = None
    annual_frequency_source: AnnualFrequencySource | None = None
    ale_kzt: DerivedMoneyText | None = None
    residual_annual_frequency: FrequencyText | None = None
    residual_annual_frequency_source: AnnualFrequencySource | None = None
    residual_ale_kzt: DerivedMoneyText | None = None
    ale_reduction_kzt: DerivedMoneyText | None = None
    notes: list[str] = Field(default_factory=list, description="Note codes of FIN-1.0 section 6")


# ------------------------------------------------------------------------------------------------ result (G)

class FinancialServiceParams(OpenModel):
    service_id: str
    revenue_loss_per_hour_kzt: MoneyText | None = None
    data_loss_cost_per_hour_kzt: MoneyText | None = None
    incident_fixed_cost_kzt: MoneyText | None = None
    rto_breach_penalty_kzt: MoneyText | None = None
    is_synthetic: bool | None = Field(default=None, description="null when the service had no parameters row")
    row_version: int | None = None


class FinancialControlSetParams(OpenModel):
    control_set_id: str
    implementation_cost_kzt: MoneyText | None = None
    annual_maintenance_kzt: MoneyText | None = None
    is_synthetic: bool | None = Field(default=None, description="null when the control set had no parameters row")
    row_version: int | None = None


class FinancialParamsSnapshot(OpenModel):
    """Parameters copied into the result at launch: the result stays immutable with its parameters."""

    services: list[FinancialServiceParams]
    control_set: FinancialControlSetParams | None = Field(
        default=None, description="null for a run without a control set or when the set has no parameters row"
    )


class FinancialServiceMonteCarlo(OpenModel):
    mean_kzt: DerivedMoneyText | None = None
    p50_kzt: DerivedMoneyText | None = None
    p90_kzt: DerivedMoneyText | None = None
    p95_kzt: DerivedMoneyText | None = None
    affected_share: ShareText | None = None
    unrecovered_share: ShareText | None = None
    rto_breach_share: ShareText | None = None


class FinancialServiceResult(OpenModel):
    service_id: str
    status: Literal["calculated", "no_parameters"]
    affected: bool | None = None
    downtime_minutes: RatioText | None = Field(default=None, description="null in Monte Carlo mode")
    downtime_hours: RatioText | None = Field(default=None, description="4 fraction digits; null in Monte Carlo mode")
    unrecovered_to_horizon: bool | None = None
    rto_target_minutes: int | None = None
    rto_breached: bool | None = None
    revenue_loss_kzt: DerivedMoneyText | None = None
    rto_breach_penalty_kzt: DerivedMoneyText | None = None
    incident_fixed_cost_kzt: DerivedMoneyText | None = None
    loss_kzt: DerivedMoneyText | None = Field(default=None, description="In Monte Carlo mode equals monte_carlo.mean_kzt")
    missing_parameters: list[str] = Field(default_factory=list)
    data_loss: Literal["not_calculated"] = "not_calculated"
    monte_carlo: FinancialServiceMonteCarlo | None = None


class FinancialTotal(OpenModel):
    loss_kzt: DerivedMoneyText | None = None
    mean_kzt: DerivedMoneyText | None = None
    p50_kzt: DerivedMoneyText | None = None
    p90_kzt: DerivedMoneyText | None = None
    p95_kzt: DerivedMoneyText | None = None
    services_calculated: int
    services_without_parameters: int
    complete: bool


class SimulationFinancial(OpenModel):
    """Financial block of a result document (FIN-1.0 section 3). Since 0.23.0-working."""

    method_version: str
    currency: Literal["KZT"]
    mode: Literal["deterministic", "monte_carlo"]
    is_synthetic: bool
    params_snapshot: FinancialParamsSnapshot
    services: list[FinancialServiceResult]
    total: FinancialTotal
    notes: list[str] = Field(default_factory=list, description="Note codes of FIN-1.0 section 6")


# ------------------------------------------------------------------------------------------------ comparison (H)

class ComparisonFinancial(OpenModel):
    """ALE reduction, ROSI and payback of a baseline/treated comparison (FIN-1.0 section 5). Since 0.23.0-working."""

    method_version: str
    currency: Literal["KZT"]
    annual_frequency: FrequencyText
    annual_frequency_source: ComparisonFrequencySource
    risk_id: UUID | None = None
    baseline_loss_kzt: DerivedMoneyText | None = None
    treated_loss_kzt: DerivedMoneyText | None = None
    loss_reduction_kzt: DerivedMoneyText | None = None
    baseline_ale_kzt: DerivedMoneyText | None = None
    treated_ale_kzt: DerivedMoneyText | None = None
    ale_reduction_kzt: DerivedMoneyText | None = None
    implementation_cost_kzt: DerivedMoneyText | None = None
    annual_maintenance_kzt: DerivedMoneyText | None = None
    first_year_cost_kzt: DerivedMoneyText | None = None
    rosi: RatioText | None = Field(default=None, description="4 fraction digits; null when the control costs are not set")
    rosi_percent: RatioText | None = Field(default=None, description="2 fraction digits")
    payback_years: RatioText | None = Field(default=None, description="2 fraction digits; null when the measures do not pay back")
    pays_back: bool | None = Field(
        default=None, description="false: the ALE reduction does not cover the maintenance; null when the control costs are not set"
    )
    notes: list[str] = Field(default_factory=list, description="Note codes of FIN-1.0 section 6")


class ComparisonImpactScore(OpenModel):
    baseline: str
    treated: str
    absolute_reduction: str
    relative_reduction_percent: str
    improved: bool


class ComparisonServiceDelta(OpenModel):
    service_id: str
    availability_change: str
    impact_reduction: str


class ComparisonComponentDelta(OpenModel):
    component_id: str
    failure_frequency_reduction: str


class ComparisonDocument(OpenModel):
    """POST /simulation-comparisons: the paired comparison document (PAIRED-SEED-1.0) plus the financial block."""

    schema_version: str
    method_version: str
    paired: bool
    synthetic_only: bool
    baseline_run_id: str
    treated_run_id: str
    control_set: dict[str, Any] | None = None
    impact_score: ComparisonImpactScore
    quantile_reduction: dict[str, str]
    service_deltas: list[ComparisonServiceDelta]
    component_deltas: list[ComparisonComponentDelta]
    assumptions: list[str]
    financial: ComparisonFinancial | None = Field(
        default=None,
        description="Since 0.23.0-working; null when a run has no financial block or the loss is not calculated",
    )
