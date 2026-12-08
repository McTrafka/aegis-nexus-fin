"""Experimental endpoints: local LLM explanation of a simulation result (async job, issue #84).

Part of the published contract since 0.19.0-working (additive: two operations under
/simulation-runs/{run_id}/explanations). Disabled by default. See docs/llm_explain/DESIGN.md:
the model only selects statements from a closed list of templates over server-extracted facts;
the server renders every sentence; asset and service names never reach the model.
"""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.llm_draft_jobs import DraftJob, DraftJobQueue, QueueFull
from aegis_nexus.llm_explain import LlmExplainError, build_facts, explain, local_endpoint
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.routers.simulation import _result_document
from aegis_nexus.settings import get_settings


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/simulation-runs", tags=["Simulation"])

ResultReader = Annotated[AuthenticatedUser, Depends(require_permission(Permission.RESULT_READ))]

# A separate in-memory queue (same single-worker model as the LLM draft).
QUEUE = DraftJobQueue()
_RUN_OF_JOB: dict[UUID, UUID] = {}


class ExplanationJobAccepted(BaseModel):
    job_id: UUID
    status: Literal["queued"] = "queued"
    status_url: str


class ExplanationFact(BaseModel):
    """A fact the server extracted from the result. ``label`` is an untrusted name: it is never sent
    to the model and is shown as plain text only."""

    model_config = ConfigDict(extra="forbid")

    fact_id: str = Field(pattern=r"^F-(MODE|IMPACT|P05|P10|P50|P90|P95|ZERO|ITER|ASSET-[0-9]{2}|SERVICE-[0-9]{2}|FIN-(TOTAL|MEAN|P50|P90|P95|SERVICE-[0-9]{2}|NOTE-[a-z_]+))$")
    kind: Literal["execution_mode", "impact_score", "quantile", "zero_impact_share", "iterations", "asset_impact", "service_impact",
                  "financial_total", "financial_quantile", "service_loss", "financial_note"]
    value: str | int | None = None
    quantile: Literal["p05", "p10", "p50", "p90", "p95", "mean"] | None = None
    final_state: str | None = None
    criticality: str | None = None
    first_impact_step: int | None = None
    contribution: str | None = None
    failure_frequency: str | None = None
    service_impact: str | None = None
    availability: str | None = None
    mode: str | None = Field(default=None, description="financial_total: deterministic or monte_carlo")
    loss_kzt: str | None = Field(default=None, description="financial_total / service_loss: loss in KZT (decimal string)")
    complete: bool | None = None
    is_synthetic: bool | None = None
    downtime_hours: str | None = None
    rto_breached: bool | None = None
    unrecovered_to_horizon: bool | None = None
    code: str | None = Field(default=None, description="financial_note: FIN-1.0 note code")
    label: str | None = Field(default=None, description="Untrusted name (asset or service); never sent to the model")


class ExplanationStatement(BaseModel):
    template: Literal["mode_meaning", "overall_impact", "typical_and_tail", "low_tail", "no_impact_share",
                      "asset_affected", "service_affected", "financial_total", "financial_mean",
                      "financial_typical_and_tail", "service_loss", "financial_note"]
    fact_ids: list[str] = Field(min_length=1, max_length=2)
    text: str = Field(description="Rendered by the server from the template and the fact values, not written by the model")


class ExplanationResult(BaseModel):
    ai_generated: Literal[True] = True
    verified: Literal[False] = Field(default=False, description="The selection of statements is not reviewed by a person")
    llm_model: str
    prompt_version: str
    facts_sha256: str
    facts: list[ExplanationFact]
    statements: list[ExplanationStatement]


class ExplanationJobError(BaseModel):
    code: str
    detail: str


class ExplanationJobRead(BaseModel):
    job_id: UUID
    run_id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    ai_generated: Literal[True] = True
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: ExplanationResult | None = None
    error: ExplanationJobError | None = None


def _require_enabled() -> Any:
    settings = get_settings()
    if not settings.llm_explain_enabled:
        raise ProblemException(status=503, code="llm_explain.disabled", title="LLM explanation is disabled",
                               detail="The experimental LLM explanation is not enabled on this deployment")
    return settings


def _not_found() -> ProblemException:
    return ProblemException(status=404, code="llm_explain.job_not_found", title="Explanation job not found",
                            detail="The explanation job does not exist, has expired, or belongs to another user")


def _names(connection, document: dict[str, Any], organization_id: UUID) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    model_id = (document.get("infrastructure_model") or {}).get("id")
    components = connection.execute(
        text("SELECT tc.id::text, tc.name, tc.criticality::text FROM technical_component tc "
             "JOIN infrastructure_model im ON im.id = tc.model_id "
             "WHERE tc.model_id = :model_id AND im.organization_id = :org"),
        {"model_id": model_id, "org": organization_id},
    ).all()
    services = connection.execute(
        text("SELECT bs.id::text, bs.name FROM business_service bs JOIN infrastructure_model im ON im.id = bs.model_id "
             "WHERE bs.model_id = :model_id AND im.organization_id = :org"),
        {"model_id": model_id, "org": organization_id},
    ).all()
    return {row[0]: (row[1], row[2]) for row in components}, {row[0]: row[1] for row in services}


def _audit(user: AuthenticatedUser, correlation_id: str, run_id: UUID, result: str, details: dict[str, Any]) -> None:
    with get_engine().begin() as connection:
        append_audit(connection, user=user, action="simulation_results.explanation", object_type="simulation_result",
                     object_id=run_id, result=result, correlation_id=correlation_id, details=details)


def _read(job: DraftJob) -> ExplanationJobRead:
    return ExplanationJobRead(
        job_id=job.id, run_id=_RUN_OF_JOB[job.id], status=job.status, created_at=job.created_at,
        started_at=job.started_at, finished_at=job.finished_at,
        result=ExplanationResult(**job.result) if job.result else None,
        error=ExplanationJobError(**job.error) if job.error else None,
    )


@router.post("/{run_id}/explanations", response_model=ExplanationJobAccepted, status_code=202)
def create_explanation(run_id: UUID, request: Request, user: ResultReader) -> ExplanationJobAccepted:
    validate_csrf(request, user)
    settings = _require_enabled()
    try:
        local_endpoint(settings.llm_base_url)
    except LlmExplainError as exc:
        raise ProblemException(status=exc.status, code=exc.code, title=exc.title, detail=exc.detail) from exc
    with get_engine().connect() as connection:
        document = _result_document(connection, run_id, user.organization_id)  # 404 other org, 409 not ready
        component_names, service_names = _names(connection, document, user.organization_id)
    facts = build_facts(document, component_names, service_names,
                        financial_enabled=settings.llm_explain_financial_enabled)
    correlation_id = request.state.correlation_id

    def run(job: DraftJob) -> None:
        try:
            explanation = explain(facts, base_url=settings.llm_base_url, llm_model=settings.llm_model,
                                  timeout_seconds=settings.llm_timeout_seconds)
        except LlmExplainError as exc:
            details = {**getattr(exc, "audit", {"llm_model": settings.llm_model}), "run_id": str(run_id), "error": exc.code}
            try:
                _audit(user, correlation_id, run_id, "failed", details)
            except Exception:  # noqa: BLE001 - nothing is released on this path
                logger.exception("llm_explain: failure audit could not be written (job %s)", job.id)
            QUEUE.finish(job, result=None, error={"code": exc.code, "detail": exc.detail})
            return
        # Fail closed: the explanation is released only after its audit record is stored.
        try:
            _audit(user, correlation_id, run_id, "success", {**explanation.audit, "run_id": str(run_id)})
        except Exception:  # noqa: BLE001
            logger.exception("llm_explain: audit could not be written, explanation withheld (job %s)", job.id)
            QUEUE.finish(job, result=None, error={"code": "llm_explain.audit_unavailable",
                                                  "detail": "The explanation was withheld because its audit record could not be stored"})
            return
        QUEUE.finish(job, result=explanation.result, error=None)

    try:
        job = QUEUE.submit(organization_id=user.organization_id, user_id=user.id, input_chars=0, runner=run,
                           max_active=settings.llm_max_active_jobs, ttl_seconds=settings.llm_job_ttl_seconds)
    except QueueFull as exc:
        raise ProblemException(status=429, code="llm_explain.busy", title="Explanation queue is full",
                               detail="Too many explanations are waiting; try again in a few minutes") from exc
    _RUN_OF_JOB[job.id] = run_id
    for stale in set(_RUN_OF_JOB) - QUEUE.known_ids():  # jobs purged by the queue TTL
        _RUN_OF_JOB.pop(stale, None)
    return ExplanationJobAccepted(job_id=job.id, status_url=f"/api/v1/simulation-runs/{run_id}/explanations/{job.id}")


@router.get("/{run_id}/explanations/{job_id}", response_model=ExplanationJobRead)
def get_explanation(run_id: UUID, job_id: UUID, user: ResultReader) -> ExplanationJobRead:
    _require_enabled()
    job = QUEUE.get(job_id, organization_id=user.organization_id, user_id=user.id)
    if job is None or _RUN_OF_JOB.get(job_id) != run_id:
        raise _not_found()
    return _read(job)
