from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus import financial as fin_calc
from aegis_nexus.comparison import compare_results
from aegis_nexus.database import get_engine
from aegis_nexus.financials import (
    ComparisonDocument,
    FrequencyInput,
    check_frequency_range,
    comparison_selector_check,
)
from aegis_nexus.export_service import comparison_csv_export, content_sha256, json_export
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException


router = APIRouter(tags=["Comparisons"])

ComparisonCreator = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.COMPARISON_CREATE)),
]
ComparisonExporter = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RESULT_EXPORT)),
]


class ComparisonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_run_id: UUID
    treated_run_id: UUID
    annual_frequency: FrequencyInput | None = Field(
        default=None,
        description=(
            "Since 0.23.0-working: events per year for the ALE/ROSI estimate (0..1000, up to 4 fraction digits); "
            "mutually exclusive with risk_id; when neither is given 1 event per year is assumed"
        ),
    )
    risk_id: UUID | None = Field(
        default=None,
        description=(
            "Since 0.23.0-working: take the event frequency from the latest assessment of this risk "
            "(404 comparison.risk_not_found outside the organization, 409 comparison.risk_not_assessed "
            "without an assessment); mutually exclusive with annual_frequency"
        ),
    )

    @field_validator("annual_frequency")
    @classmethod
    def frequency_in_range(cls, value: str | None) -> str | None:
        return check_frequency_range(value)

    @model_validator(mode="after")
    def one_frequency_source(self) -> "ComparisonCreate":
        comparison_selector_check(self.annual_frequency, self.risk_id)
        return self


def _comparison_run(connection, run_id: UUID, organization_id: UUID):
    return connection.execute(
        text(
            """
            SELECT sr.id, sr.model_id, sr.scenario_version_id,
                   sr.parameter_set_version_id, sr.control_set_id,
                   sr.master_seed, sr.iteration_count,
                   sr.status::text AS status, result.result_document
            FROM simulation_run sr
            LEFT JOIN simulation_result result ON result.run_id = sr.id
            WHERE sr.id = :id AND sr.organization_id = :organization_id
            """
        ),
        {"id": run_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _resolve_frequency(
    connection, payload: ComparisonCreate, organization_id: UUID
) -> tuple[Decimal | None, str]:
    """FIN-1.0 section 5: event frequency from the request, from the risk or the default of one per year."""
    if payload.annual_frequency is not None:
        return Decimal(payload.annual_frequency), "request"
    if payload.risk_id is None:
        return None, "assumed_one_per_year"
    risk = connection.execute(
        text(
            "SELECT id FROM risk_register_entry "
            "WHERE id = :id AND organization_id = :organization_id"
        ),
        {"id": payload.risk_id, "organization_id": organization_id},
    ).first()
    if risk is None:
        raise ProblemException(
            status=404,
            code="comparison.risk_not_found",
            title="Risk not found",
            detail="The risk must exist in the current organization",
        )
    assessment = connection.execute(
        text(
            """
            SELECT annual_frequency, likelihood FROM risk_assessment
            WHERE risk_id = :risk_id ORDER BY assessed_at DESC, id DESC LIMIT 1
            """
        ),
        {"risk_id": payload.risk_id},
    ).mappings().one_or_none()
    if assessment is None:
        raise ProblemException(
            status=409,
            code="comparison.risk_not_assessed",
            title="Risk not assessed",
            detail="The risk has no assessment to take the event frequency from",
        )
    frequency, kind = fin_calc.effective_frequency(
        assessment["annual_frequency"], assessment["likelihood"]
    )
    if frequency is None:  # likelihood is a required 1..5 value, so this is not expected
        return None, "assumed_one_per_year"
    return frequency, "risk_assessment" if kind == "assessment" else "risk_likelihood_scale"


def _build_comparison(
    connection,
    payload: ComparisonCreate,
    organization_id: UUID,
) -> tuple[dict[str, Any], Any, Any]:
    if payload.baseline_run_id == payload.treated_run_id:
        raise ProblemException(
            status=422,
            code="comparison.distinct_runs_required",
            title="Distinct runs required",
            detail="Baseline and treated run IDs must be different",
        )
    baseline = _comparison_run(connection, payload.baseline_run_id, organization_id)
    treated = _comparison_run(connection, payload.treated_run_id, organization_id)
    if baseline is None or treated is None:
        raise ProblemException(
            status=404,
            code="comparison.run_not_found",
            title="Simulation run not found",
            detail="Both comparison runs must exist in the current organization",
        )
    if baseline["status"] != "completed" or treated["status"] != "completed":
        raise ProblemException(
            status=409,
            code="comparison.result_not_ready",
            title="Completed results required",
            detail="Both comparison runs must be completed",
        )
    identity_fields = (
        "model_id",
        "scenario_version_id",
        "parameter_set_version_id",
        "master_seed",
        "iteration_count",
    )
    if any(baseline[field] != treated[field] for field in identity_fields):
        raise ProblemException(
            status=409,
            code="comparison.inputs_not_paired",
            title="Paired inputs required",
            detail="Runs must use the same model, scenario, parameters, seed and iterations",
        )
    if baseline["control_set_id"] is not None or treated["control_set_id"] is None:
        raise ProblemException(
            status=409,
            code="comparison.control_pair_required",
            title="Baseline and treated pair required",
            detail="Baseline must have no control set and treated must have a control set",
        )
    frequency, frequency_source = _resolve_frequency(connection, payload, organization_id)
    baseline_document = dict(baseline["result_document"])
    treated_document = dict(treated["result_document"])
    financial = fin_calc.comparison_financial(
        baseline_financial=baseline_document.get("financial"),
        treated_financial=treated_document.get("financial"),
        annual_frequency=frequency,
        frequency_source=frequency_source,
        risk_id=None if payload.risk_id is None else str(payload.risk_id),
    )
    document = compare_results(
        baseline_run_id=str(baseline["id"]),
        treated_run_id=str(treated["id"]),
        baseline=baseline_document,
        treated=treated_document,
        financial=financial,
    )
    return document, baseline, treated


def _jsonable(value: Any) -> Any:
    """Decimal -> text, the way the JSON reply has always carried them, so the typed document validates."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


@router.post("/simulation-comparisons", response_model=ComparisonDocument)
def create_comparison(
    payload: ComparisonCreate,
    request: Request,
    user: ComparisonCreator,
) -> ComparisonDocument:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        document, baseline, treated = _build_comparison(
            connection, payload, user.organization_id
        )
        append_audit(
            connection,
            user=user,
            action="simulation_comparisons.create",
            object_type="simulation_comparison",
            object_id=treated["id"],
            result="success",
            correlation_id=request.state.correlation_id,
            details={
                "baseline_run_id": str(baseline["id"]),
                "treated_run_id": str(treated["id"]),
                "control_set_id": str(treated["control_set_id"]),
            },
        )
    return ComparisonDocument.model_validate(_jsonable(document))


@router.post("/simulation-comparisons/export")
def export_comparison(
    payload: ComparisonCreate,
    request: Request,
    user: ComparisonExporter,
    export_format: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
) -> Response:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        document, baseline, treated = _build_comparison(
            connection, payload, user.organization_id
        )
        if export_format == "json":
            content = json_export(document)
            media_type = "application/json"
        else:
            content = comparison_csv_export(document)
            media_type = "text/csv; charset=utf-8"
        digest = content_sha256(content)
        append_audit(
            connection,
            user=user,
            action="simulation_comparisons.export",
            object_type="simulation_comparison",
            object_id=treated["id"],
            result="success",
            correlation_id=request.state.correlation_id,
            details={
                "baseline_run_id": str(baseline["id"]),
                "treated_run_id": str(treated["id"]),
                "format": export_format,
                "content_sha256": digest,
            },
        )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="aegis-comparison-{treated["id"]}.{export_format}"'
            ),
            "X-Content-SHA256": digest,
        },
    )
