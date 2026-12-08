from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus import financial as fin_calc
from aegis_nexus.financials import (
    FrequencyInput,
    FrequencyText,
    RiskFinancial,
    check_frequency_range,
    format_frequency,
)
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.risk_engine import (
    RISK_METHOD_VERSION,
    risk_band,
    risk_score,
    validate_residual,
)
from aegis_nexus.simulation_service import canonical_hash


router = APIRouter(tags=["Risks and response"])

RiskReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RISK_READ)),
]
RiskManager = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RISK_MANAGE)),
]
RiskAssessor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RISK_ASSESS)),
]
ResponseManager = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RISK_RESPONSE_MANAGE)),
]
IfMatch = Annotated[str | None, Header(alias="If-Match")]

RiskCategory = Literal[
    "cyber",
    "availability",
    "confidentiality",
    "integrity",
    "third_party",
    "compliance",
    "operational",
]
RiskStatus = Literal[
    "identified",
    "assessed",
    "treatment_planned",
    "accepted",
    "closed",
]
ActionType = Literal["mitigate", "transfer", "accept", "avoid"]
ActionStatus = Literal["planned", "in_progress", "completed", "cancelled"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RiskCreate(StrictModel):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{1,31}$")
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=5000)
    category: RiskCategory
    owner_user_id: UUID | None = None
    model_id: UUID | None = None
    source_run_id: UUID | None = None
    asset_ids: list[UUID] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def unique_assets(self) -> "RiskCreate":
        if len(self.asset_ids) != len(set(self.asset_ids)):
            raise ValueError("asset_ids must be unique")
        return self


class RiskUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=5000)
    category: RiskCategory | None = None
    status: RiskStatus | None = None
    owner_user_id: UUID | None = None
    source_run_id: UUID | None = Field(
        default=None,
        description=(
            "Since 0.23.0-working: link the risk to another simulation run of the organization "
            "(422 risk.run_invalid otherwise; null removes the link). The ALE of the risk uses the "
            "financial result of this run."
        ),
    )

    @model_validator(mode="after")
    def at_least_one_field(self) -> "RiskUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self


class RiskRead(StrictModel):
    id: UUID
    organization_id: UUID
    code: str
    title: str
    description: str | None
    category: str
    status: str
    owner_user_id: UUID | None
    model_id: UUID | None
    source_run_id: UUID | None
    version_no: int
    asset_ids: list[UUID]
    financial: RiskFinancial | None = Field(
        default=None,
        description="Since 0.23.0-working: ALE of the risk (FIN-1.0); null until the calculation is available",
    )
    latest_inherent_score: int | None
    latest_inherent_band: str | None
    latest_residual_score: int | None
    latest_residual_band: str | None
    assessment_count: int
    action_count: int
    open_action_count: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class RiskPage(StrictModel):
    items: list[RiskRead]
    total: int
    limit: int
    offset: int


class AssessmentCreate(StrictModel):
    likelihood: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)
    residual_likelihood: int | None = Field(default=None, ge=1, le=5)
    residual_impact: int | None = Field(default=None, ge=1, le=5)
    rationale: str | None = Field(default=None, max_length=5000)
    annual_frequency: FrequencyInput | None = Field(
        default=None, description="Since 0.23.0-working: events per year before measures, 0..1000, up to 4 fraction digits"
    )
    residual_annual_frequency: FrequencyInput | None = Field(
        default=None,
        description="Since 0.23.0-working: events per year after measures; requires residual_likelihood",
    )

    @field_validator("annual_frequency", "residual_annual_frequency")
    @classmethod
    def frequency_in_range(cls, value: str | None) -> str | None:
        return check_frequency_range(value)

    @model_validator(mode="after")
    def validate_scores(self) -> "AssessmentCreate":
        validate_residual(
            inherent_likelihood=self.likelihood,
            inherent_impact=self.impact,
            residual_likelihood=self.residual_likelihood,
            residual_impact=self.residual_impact,
        )
        if self.residual_annual_frequency is not None and self.residual_likelihood is None:
            raise ValueError("residual_annual_frequency requires residual_likelihood")
        return self


class AssessmentRead(StrictModel):
    id: UUID
    risk_id: UUID
    method_version: str
    likelihood: int
    impact: int
    inherent_score: int
    inherent_band: str
    residual_likelihood: int | None
    residual_impact: int | None
    residual_score: int | None
    residual_band: str | None
    rationale: str | None
    annual_frequency: FrequencyText | None = Field(default=None, description="Since 0.23.0-working")
    residual_annual_frequency: FrequencyText | None = Field(default=None, description="Since 0.23.0-working")
    checksum: str
    assessed_by: UUID
    assessed_at: datetime


class AssessmentPage(StrictModel):
    items: list[AssessmentRead]
    total: int


class ActionCreate(StrictModel):
    action_type: ActionType
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=5000)
    owner_user_id: UUID | None = None
    due_date: date | None = None


class ActionUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=5000)
    owner_user_id: UUID | None = None
    due_date: date | None = None
    status: ActionStatus | None = None
    evidence: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def at_least_one_field(self) -> "ActionUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self


class ActionRead(StrictModel):
    id: UUID
    risk_id: UUID
    action_type: str
    title: str
    description: str | None
    owner_user_id: UUID | None
    due_date: date | None
    status: str
    evidence: str | None
    version_no: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class ActionPage(StrictModel):
    items: list[ActionRead]
    total: int


class RiskDashboard(StrictModel):
    total: int
    by_status: dict[str, int]
    by_band: dict[str, int]
    overdue_actions: int
    open_actions: int


def _etag(value: object) -> str:
    return f'"{canonical_hash(value)}"'


def _require_if_match(supplied: str | None, current: str) -> None:
    if not supplied:
        raise ProblemException(
            status=428,
            code="resource.precondition_required",
            title="If-Match required",
            detail="Supply the current ETag before updating this resource",
        )
    candidates = {item.strip() for item in supplied.split(",")}
    if "*" not in candidates and current not in candidates:
        raise ProblemException(
            status=409,
            code="resource.version_conflict",
            title="Resource version conflict",
            detail="The resource changed after it was read",
            extra={"current_etag": current},
        )


_RISK_SELECT = """
    SELECT r.id, r.organization_id, r.code, r.title, r.description,
           r.category, r.status, r.owner_user_id, r.model_id, r.source_run_id,
           r.version_no, r.created_by, r.created_at, r.updated_at,
           ARRAY(
               SELECT ral.component_id FROM risk_asset_link ral
               WHERE ral.risk_id = r.id ORDER BY ral.component_id
           ) AS asset_ids,
           latest.inherent_score AS latest_inherent_score,
           latest.inherent_band AS latest_inherent_band,
           latest.residual_score AS latest_residual_score,
           latest.residual_band AS latest_residual_band,
           (SELECT count(*)::integer FROM risk_assessment ra
            WHERE ra.risk_id = r.id) AS assessment_count,
           (SELECT count(*)::integer FROM risk_response_action a
            WHERE a.risk_id = r.id) AS action_count,
           (SELECT count(*)::integer FROM risk_response_action a
            WHERE a.risk_id = r.id AND a.status IN ('planned', 'in_progress'))
             AS open_action_count
    FROM risk_register_entry r
    LEFT JOIN LATERAL (
        SELECT inherent_score, inherent_band, residual_score, residual_band
        FROM risk_assessment
        WHERE risk_id = r.id
        ORDER BY assessed_at DESC, id DESC LIMIT 1
    ) latest ON true
"""


def _risk_financials(connection, risk_ids: list[UUID]) -> dict[UUID, dict]:
    """FIN-1.0 §4: ALE of risks, one query for any number of risks (SLE of the source run and the latest
    assessment are joined; the block is calculated on read and not stored)."""
    if not risk_ids:
        return {}
    rows = connection.execute(
        text(
            """
            SELECT r.id, r.source_run_id,
                   res.result_document -> 'financial' -> 'total' ->> 'loss_kzt' AS single_loss_kzt,
                   latest.id IS NOT NULL AS has_assessment,
                   latest.annual_frequency, latest.likelihood,
                   latest.residual_annual_frequency, latest.residual_likelihood
            FROM risk_register_entry r
            LEFT JOIN simulation_result res ON res.run_id = r.source_run_id
            LEFT JOIN LATERAL (
                SELECT id, annual_frequency, likelihood,
                       residual_annual_frequency, residual_likelihood
                FROM risk_assessment
                WHERE risk_id = r.id
                ORDER BY assessed_at DESC, id DESC LIMIT 1
            ) latest ON true
            WHERE r.id = ANY(:ids)
            """
        ),
        {"ids": list(risk_ids)},
    ).mappings().all()
    result: dict[UUID, dict] = {}
    for row in rows:
        assessment = (
            {
                "annual_frequency": row["annual_frequency"],
                "likelihood": row["likelihood"],
                "residual_annual_frequency": row["residual_annual_frequency"],
                "residual_likelihood": row["residual_likelihood"],
            }
            if row["has_assessment"]
            else None
        )
        result[row["id"]] = fin_calc.risk_ale(
            single_loss_kzt=row["single_loss_kzt"],
            assessment=assessment,
            source=fin_calc.NOTE_NO_SOURCE_RUN if row["source_run_id"] is None else None,
        )
    return result


def _risk_read(connection, row) -> RiskRead:
    return RiskRead(**row, financial=_risk_financials(connection, [row["id"]]).get(row["id"]))


def _risk_row(connection, risk_id: UUID, organization_id: UUID, *, lock: bool = False):
    if lock:
        connection.execute(
            text(
                "SELECT id FROM risk_register_entry "
                "WHERE id = :id AND organization_id = :organization_id FOR UPDATE"
            ),
            {"id": risk_id, "organization_id": organization_id},
        )
    return connection.execute(
        text(_RISK_SELECT + " WHERE r.id = :id AND r.organization_id = :organization_id"),
        {"id": risk_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _require_risk(connection, risk_id: UUID, organization_id: UUID, *, lock=False):
    row = _risk_row(connection, risk_id, organization_id, lock=lock)
    if row is None:
        raise ProblemException(
            status=404,
            code="risk.not_found",
            title="Risk not found",
            detail="The requested risk was not found",
        )
    return row


def _validate_user(connection, user_id: UUID | None, organization_id: UUID) -> None:
    if user_id is None:
        return
    found = connection.execute(
        text("SELECT 1 FROM app_user WHERE id = :id AND organization_id = :organization_id"),
        {"id": user_id, "organization_id": organization_id},
    ).scalar_one_or_none()
    if found is None:
        raise ProblemException(
            status=422,
            code="risk.owner_invalid",
            title="Invalid risk owner",
            detail="The owner must belong to the current organization",
        )


def _validate_run(connection, run_id: UUID, organization_id: UUID) -> None:
    found = connection.execute(
        text("SELECT 1 FROM simulation_run WHERE id = :id AND organization_id = :organization_id"),
        {"id": run_id, "organization_id": organization_id},
    ).scalar_one_or_none()
    if found is None:
        raise ProblemException(
            status=422,
            code="risk.run_invalid",
            title="Invalid simulation run",
            detail="The run was not found",
        )


def _validate_references(connection, payload: RiskCreate, organization_id: UUID) -> None:
    _validate_user(connection, payload.owner_user_id, organization_id)
    if payload.model_id is not None:
        found = connection.execute(
            text("SELECT 1 FROM infrastructure_model WHERE id = :id AND organization_id = :organization_id"),
            {"id": payload.model_id, "organization_id": organization_id},
        ).scalar_one_or_none()
        if found is None:
            raise ProblemException(
                status=422,
                code="risk.model_invalid",
                title="Invalid model",
                detail="The model was not found",
            )
    if payload.source_run_id is not None:
        _validate_run(connection, payload.source_run_id, organization_id)
    if payload.asset_ids:
        valid = set(
            connection.execute(
                text(
                    """
                    SELECT tc.id FROM technical_component tc
                    JOIN infrastructure_model im ON im.id = tc.model_id
                    WHERE im.organization_id = :organization_id
                      AND tc.id = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"organization_id": organization_id, "ids": payload.asset_ids},
            ).scalars()
        )
        if valid != set(payload.asset_ids):
            raise ProblemException(
                status=422,
                code="risk.asset_invalid",
                title="Invalid asset",
                detail="Every asset must belong to the current organization",
            )


@router.get("/risks", response_model=RiskPage)
def list_risks(
    user: RiskReader,
    status: Annotated[RiskStatus | None, Query()] = None,
    category: Annotated[RiskCategory | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RiskPage:
    clauses = ["r.organization_id = :organization_id"]
    parameters: dict[str, object] = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    if status is not None:
        clauses.append("r.status = :status")
        parameters["status"] = status
    if category is not None:
        clauses.append("r.category = :category")
        parameters["category"] = category
    where = " AND ".join(clauses)
    with get_engine().connect() as connection:
        total = connection.execute(
            text("SELECT count(*) FROM risk_register_entry r WHERE " + where), parameters
        ).scalar_one()
        rows = connection.execute(
            text(_RISK_SELECT + " WHERE " + where + " ORDER BY r.updated_at DESC LIMIT :limit OFFSET :offset"),
            parameters,
        ).mappings().all()
        financials = _risk_financials(connection, [row["id"] for row in rows])
    return RiskPage(
        items=[RiskRead(**row, financial=financials.get(row["id"])) for row in rows],
        total=total, limit=limit, offset=offset,
    )


@router.post("/risks", response_model=RiskRead, status_code=201)
def create_risk(payload: RiskCreate, request: Request, response: Response, user: RiskManager) -> RiskRead:
    validate_csrf(request, user)
    risk_id = uuid4()
    try:
        with get_engine().begin() as connection:
            _validate_references(connection, payload, user.organization_id)
            connection.execute(
                text(
                    """
                    INSERT INTO risk_register_entry (
                        id, organization_id, code, title, description, category,
                        owner_user_id, model_id, source_run_id, created_by
                    ) VALUES (
                        :id, :organization_id, :code, :title, :description, :category,
                        :owner_user_id, :model_id, :source_run_id, :created_by
                    )
                    """
                ),
                {"id": risk_id, "organization_id": user.organization_id, "created_by": user.id,
                 **payload.model_dump(exclude={"asset_ids"})},
            )
            for component_id in payload.asset_ids:
                connection.execute(
                    text("INSERT INTO risk_asset_link (risk_id, component_id) VALUES (:risk_id, :component_id)"),
                    {"risk_id": risk_id, "component_id": component_id},
                )
            row = _require_risk(connection, risk_id, user.organization_id)
            current_etag = _etag(dict(row))
            append_audit(
                connection,
                user=user,
                action="risks.create",
                object_type="risk_register_entry",
                object_id=risk_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=current_etag.strip('"'),
                details={"code": payload.code, "asset_count": len(payload.asset_ids)},
            )
            read = _risk_read(connection, row)
    except IntegrityError as exc:
        raise ProblemException(
            status=409,
            code="risk.code_conflict",
            title="Risk code conflict",
            detail="The risk code already exists",
        ) from exc
    response.headers["ETag"] = current_etag
    return read


@router.get("/risks/{risk_id}", response_model=RiskRead)
def get_risk(risk_id: UUID, response: Response, user: RiskReader) -> RiskRead:
    with get_engine().connect() as connection:
        row = _require_risk(connection, risk_id, user.organization_id)
        read = _risk_read(connection, row)
    response.headers["ETag"] = _etag(dict(row))
    return read


@router.patch("/risks/{risk_id}", response_model=RiskRead)
def update_risk(
    risk_id: UUID,
    payload: RiskUpdate,
    request: Request,
    response: Response,
    user: RiskManager,
    if_match: IfMatch = None,
) -> RiskRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _require_risk(connection, risk_id, user.organization_id, lock=True)
        before_etag = _etag(dict(before))
        _require_if_match(if_match, before_etag)
        changes = payload.model_dump(exclude_unset=True)
        if "owner_user_id" in changes:
            _validate_user(connection, changes["owner_user_id"], user.organization_id)
        if changes.get("source_run_id") is not None:
            _validate_run(connection, changes["source_run_id"], user.organization_id)
        assignments = [f"{name} = :{name}" for name in changes]
        assignments.extend(["version_no = version_no + 1", "updated_at = clock_timestamp()"])
        connection.execute(
            text("UPDATE risk_register_entry SET " + ", ".join(assignments) + " WHERE id = :id"),
            {"id": risk_id, **changes},
        )
        after = _require_risk(connection, risk_id, user.organization_id)
        after_etag = _etag(dict(after))
        append_audit(
            connection,
            user=user,
            action="risks.update",
            object_type="risk_register_entry",
            object_id=risk_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=before_etag.strip('"'),
            after_hash=after_etag.strip('"'),
            details={
                "fields": sorted(changes),
                **(
                    {
                        "source_run_id_before": str(before["source_run_id"]) if before["source_run_id"] else None,
                        "source_run_id_after": str(after["source_run_id"]) if after["source_run_id"] else None,
                    }
                    if "source_run_id" in changes
                    else {}
                ),
            },
        )
        read = _risk_read(connection, after)
    response.headers["ETag"] = after_etag
    return read


def _assessment_read(row) -> AssessmentRead:
    values = dict(row)
    for field in ("annual_frequency", "residual_annual_frequency"):
        values[field] = format_frequency(values[field])
    return AssessmentRead(**values)


@router.get("/risks/{risk_id}/assessments", response_model=AssessmentPage)
def list_assessments(risk_id: UUID, user: RiskReader) -> AssessmentPage:
    with get_engine().connect() as connection:
        _require_risk(connection, risk_id, user.organization_id)
        rows = connection.execute(
            text(
                """
                SELECT id, risk_id, method_version, likelihood, impact,
                       inherent_score, inherent_band, residual_likelihood,
                       residual_impact, residual_score, residual_band, rationale,
                       annual_frequency, residual_annual_frequency,
                       checksum, assessed_by, assessed_at
                FROM risk_assessment
                WHERE risk_id = :risk_id AND organization_id = :organization_id
                ORDER BY assessed_at DESC, id DESC
                """
            ),
            {"risk_id": risk_id, "organization_id": user.organization_id},
        ).mappings().all()
    return AssessmentPage(items=[_assessment_read(row) for row in rows], total=len(rows))


@router.post("/risks/{risk_id}/assessments", response_model=AssessmentRead, status_code=201)
def assess_risk(risk_id: UUID, payload: AssessmentCreate, request: Request, user: RiskAssessor) -> AssessmentRead:
    validate_csrf(request, user)
    inherent_score = risk_score(payload.likelihood, payload.impact)
    residual = validate_residual(
        inherent_likelihood=payload.likelihood,
        inherent_impact=payload.impact,
        residual_likelihood=payload.residual_likelihood,
        residual_impact=payload.residual_impact,
    )
    document = {
        "risk_id": str(risk_id),
        "method_version": RISK_METHOD_VERSION,
        **payload.model_dump(exclude={"annual_frequency", "residual_annual_frequency"}),
        "inherent_score": inherent_score,
        "inherent_band": risk_band(inherent_score),
        "residual_score": residual[2] if residual else None,
        "residual_band": risk_band(residual[2]) if residual else None,
    }
    # 0.23.0: the frequencies enter the checksummed document only when set, so the checksum of an
    # assessment without frequencies is the one it had before.
    frequencies = {
        "annual_frequency": payload.annual_frequency,
        "residual_annual_frequency": payload.residual_annual_frequency,
    }
    for name, value in frequencies.items():
        if value is not None:
            document[name] = format_frequency(Decimal(value))
    checksum = canonical_hash(document)
    assessment_id = uuid4()
    with get_engine().begin() as connection:
        before = _require_risk(connection, risk_id, user.organization_id, lock=True)
        connection.execute(
            text(
                """
                INSERT INTO risk_assessment (
                    id, organization_id, risk_id, method_version,
                    likelihood, impact, inherent_score, inherent_band,
                    residual_likelihood, residual_impact, residual_score,
                    residual_band, rationale, annual_frequency,
                    residual_annual_frequency, checksum, assessed_by
                ) VALUES (
                    :id, :organization_id, :risk_id, :method_version,
                    :likelihood, :impact, :inherent_score, :inherent_band,
                    :residual_likelihood, :residual_impact, :residual_score,
                    :residual_band, :rationale, :annual_frequency,
                    :residual_annual_frequency, :checksum, :assessed_by
                )
                """
            ),
            {"id": assessment_id, "organization_id": user.organization_id,
             "assessed_by": user.id, "checksum": checksum,
             "annual_frequency": Decimal(frequencies["annual_frequency"]) if frequencies["annual_frequency"] is not None else None,
             "residual_annual_frequency": (
                 Decimal(frequencies["residual_annual_frequency"])
                 if frequencies["residual_annual_frequency"] is not None else None
             ),
             **{k: v for k, v in document.items() if k not in frequencies}},
        )
        if before["status"] == "identified":
            connection.execute(
                text("UPDATE risk_register_entry SET status = 'assessed', version_no = version_no + 1, updated_at = clock_timestamp() WHERE id = :id"),
                {"id": risk_id},
            )
        row = connection.execute(
            text(
                """
                SELECT id, risk_id, method_version, likelihood, impact,
                       inherent_score, inherent_band, residual_likelihood,
                       residual_impact, residual_score, residual_band, rationale,
                       annual_frequency, residual_annual_frequency,
                       checksum, assessed_by, assessed_at
                FROM risk_assessment WHERE id = :id
                """
            ),
            {"id": assessment_id},
        ).mappings().one()
        append_audit(
            connection,
            user=user,
            action="risks.assess",
            object_type="risk_assessment",
            object_id=assessment_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=checksum,
            details={"risk_id": str(risk_id), "inherent_band": document["inherent_band"], "residual_band": document["residual_band"]},
        )
    return _assessment_read(row)


@router.get("/risks/{risk_id}/actions", response_model=ActionPage)
def list_actions(risk_id: UUID, user: RiskReader) -> ActionPage:
    with get_engine().connect() as connection:
        _require_risk(connection, risk_id, user.organization_id)
        rows = connection.execute(
            text(
                """
                SELECT id, risk_id, action_type, title, description, owner_user_id,
                       due_date, status, evidence, version_no, created_by,
                       created_at, updated_at, completed_at
                FROM risk_response_action
                WHERE risk_id = :risk_id AND organization_id = :organization_id
                ORDER BY created_at DESC
                """
            ),
            {"risk_id": risk_id, "organization_id": user.organization_id},
        ).mappings().all()
    return ActionPage(items=[ActionRead(**row) for row in rows], total=len(rows))


@router.post("/risks/{risk_id}/actions", response_model=ActionRead, status_code=201)
def create_action(risk_id: UUID, payload: ActionCreate, request: Request, response: Response, user: ResponseManager) -> ActionRead:
    validate_csrf(request, user)
    action_id = uuid4()
    with get_engine().begin() as connection:
        risk = _require_risk(connection, risk_id, user.organization_id, lock=True)
        _validate_user(connection, payload.owner_user_id, user.organization_id)
        connection.execute(
            text(
                """
                INSERT INTO risk_response_action (
                    id, organization_id, risk_id, action_type, title,
                    description, owner_user_id, due_date, created_by
                ) VALUES (
                    :id, :organization_id, :risk_id, :action_type, :title,
                    :description, :owner_user_id, :due_date, :created_by
                )
                """
            ),
            {"id": action_id, "organization_id": user.organization_id,
             "risk_id": risk_id, "created_by": user.id, **payload.model_dump()},
        )
        if risk["status"] in {"identified", "assessed"}:
            connection.execute(
                text("UPDATE risk_register_entry SET status = 'treatment_planned', version_no = version_no + 1, updated_at = clock_timestamp() WHERE id = :id"),
                {"id": risk_id},
            )
        row = connection.execute(
            text(
                """
                SELECT id, risk_id, action_type, title, description, owner_user_id,
                       due_date, status, evidence, version_no, created_by,
                       created_at, updated_at, completed_at
                FROM risk_response_action WHERE id = :id
                """
            ),
            {"id": action_id},
        ).mappings().one()
        current_etag = _etag(dict(row))
        append_audit(
            connection,
            user=user,
            action="risk_actions.create",
            object_type="risk_response_action",
            object_id=action_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=current_etag.strip('"'),
            details={"risk_id": str(risk_id), "action_type": payload.action_type},
        )
    response.headers["ETag"] = current_etag
    return ActionRead(**row)


@router.patch("/risk-actions/{action_id}", response_model=ActionRead)
def update_action(
    action_id: UUID,
    payload: ActionUpdate,
    request: Request,
    response: Response,
    user: ResponseManager,
    if_match: IfMatch = None,
) -> ActionRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = connection.execute(
            text(
                """
                SELECT id, risk_id, action_type, title, description, owner_user_id,
                       due_date, status, evidence, version_no, created_by,
                       created_at, updated_at, completed_at
                FROM risk_response_action
                WHERE id = :id AND organization_id = :organization_id FOR UPDATE
                """
            ),
            {"id": action_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
        if before is None:
            raise ProblemException(
                status=404,
                code="risk_action.not_found",
                title="Risk action not found",
                detail="The requested action was not found",
            )
        before_etag = _etag(dict(before))
        _require_if_match(if_match, before_etag)
        changes = payload.model_dump(exclude_unset=True)
        if "owner_user_id" in changes:
            _validate_user(connection, changes["owner_user_id"], user.organization_id)
        assignments = [f"{name} = :{name}" for name in changes]
        if changes.get("status") == "completed":
            assignments.append("completed_at = clock_timestamp()")
        elif "status" in changes:
            assignments.append("completed_at = NULL")
        assignments.extend(["version_no = version_no + 1", "updated_at = clock_timestamp()"])
        connection.execute(
            text("UPDATE risk_response_action SET " + ", ".join(assignments) + " WHERE id = :id"),
            {"id": action_id, **changes},
        )
        after = connection.execute(
            text(
                """
                SELECT id, risk_id, action_type, title, description, owner_user_id,
                       due_date, status, evidence, version_no, created_by,
                       created_at, updated_at, completed_at
                FROM risk_response_action WHERE id = :id
                """
            ),
            {"id": action_id},
        ).mappings().one()
        after_etag = _etag(dict(after))
        append_audit(
            connection,
            user=user,
            action="risk_actions.update",
            object_type="risk_response_action",
            object_id=action_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=before_etag.strip('"'),
            after_hash=after_etag.strip('"'),
            details={"fields": sorted(changes)},
        )
    response.headers["ETag"] = after_etag
    return ActionRead(**after)


@router.get("/risk-dashboard", response_model=RiskDashboard)
def risk_dashboard(user: RiskReader) -> RiskDashboard:
    with get_engine().connect() as connection:
        total = connection.execute(
            text("SELECT count(*) FROM risk_register_entry WHERE organization_id = :organization_id"),
            {"organization_id": user.organization_id},
        ).scalar_one()
        statuses = dict(
            connection.execute(
                text("SELECT status, count(*)::integer FROM risk_register_entry WHERE organization_id = :organization_id GROUP BY status"),
                {"organization_id": user.organization_id},
            ).all()
        )
        bands = dict(
            connection.execute(
                text(
                    """
                    SELECT coalesce(latest.residual_band, latest.inherent_band) AS band,
                           count(*)::integer
                    FROM risk_register_entry r
                    JOIN LATERAL (
                        SELECT inherent_band, residual_band
                        FROM risk_assessment WHERE risk_id = r.id
                        ORDER BY assessed_at DESC, id DESC LIMIT 1
                    ) latest ON true
                    WHERE r.organization_id = :organization_id
                    GROUP BY coalesce(latest.residual_band, latest.inherent_band)
                    """
                ),
                {"organization_id": user.organization_id},
            ).all()
        )
        action_counts = connection.execute(
            text(
                """
                SELECT
                    count(*) FILTER (WHERE status IN ('planned', 'in_progress'))::integer,
                    count(*) FILTER (
                        WHERE status IN ('planned', 'in_progress')
                          AND due_date < current_date
                    )::integer
                FROM risk_response_action WHERE organization_id = :organization_id
                """
            ),
            {"organization_id": user.organization_id},
        ).one()
    return RiskDashboard(
        total=total,
        by_status=statuses,
        by_band=bands,
        open_actions=action_counts[0],
        overdue_actions=action_counts[1],
    )

