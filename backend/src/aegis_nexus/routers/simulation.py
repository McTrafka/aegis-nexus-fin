from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.export_service import content_sha256, json_export, result_csv_export
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.financials import SimulationFinancial
from aegis_nexus.result_semantics import execution_semantics
from aegis_nexus.settings import get_settings
from aegis_nexus.simulation_engine import (
    IMPACT_METHOD_VERSION,
    SIMULATOR_VERSION,
)
from aegis_nexus.simulation_foundation import (
    MonteCarloPlan,
    simulation_capabilities,
    validate_monte_carlo_workload,
)
from aegis_nexus.simulation_service import canonical_hash, execute_run


router = APIRouter(tags=["Simulation"])

ScenarioEditor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.SCENARIO_DRAFT_MANAGE)),
]
ScenarioPublisher = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.SCENARIO_PUBLISH)),
]
ScenarioReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.SCENARIO_PUBLISHED_READ)),
]
RunCreator = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RUN_CREATE)),
]
RunReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RUN_READ)),
]
ResultReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RESULT_READ)),
]
ResultPublisher = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RESULT_PUBLICATION_MANAGE)),
]
ResultExporter = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RESULT_EXPORT)),
]
RunCanceller = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.RUN_CANCEL)),
]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScenarioSeedCreate(StrictModel):
    component_id: UUID
    initial_state: Literal["degraded", "failed"]
    start_step: int = Field(default=0, ge=0, le=100)
    initial_failure_probability: Decimal | None = Field(default=None, ge=0, le=1)


class ScenarioRecoveryCreate(StrictModel):
    component_id: UUID
    recovery_start_delay_steps: int = Field(default=0, ge=0, le=100)
    recovery_time_steps: int = Field(default=1, ge=0, le=100)


class CommonCauseCreate(StrictModel):
    external_key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    name: str = Field(min_length=1, max_length=200)
    start_step: int = Field(default=0, ge=0, le=100)
    conditional_probability: Decimal | None = Field(default=None, ge=0, le=1)
    shock_strength: Decimal = Field(ge=0, le=1)
    target_component_ids: list[UUID] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def unique_targets(self) -> "CommonCauseCreate":
        if len(set(self.target_component_ids)) != len(self.target_component_ids):
            raise ValueError("duplicate common-cause target")
        return self


class ScenarioCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    model_id: UUID
    seeds: list[ScenarioSeedCreate] = Field(default_factory=list, max_length=2000)
    recoveries: list[ScenarioRecoveryCreate] = Field(default_factory=list, max_length=2000)
    common_cause_events: list[CommonCauseCreate] = Field(
        default_factory=list, max_length=1000
    )

    @model_validator(mode="after")
    def unique_entries(self) -> "ScenarioCreate":
        seed_keys = {(item.component_id, item.start_step) for item in self.seeds}
        if len(seed_keys) != len(self.seeds):
            raise ValueError("duplicate scenario seed")
        recovery_keys = {item.component_id for item in self.recoveries}
        if len(recovery_keys) != len(self.recoveries):
            raise ValueError("duplicate scenario recovery")
        event_keys = {item.external_key for item in self.common_cause_events}
        if len(event_keys) != len(self.common_cause_events):
            raise ValueError("duplicate common-cause external_key")
        if not self.seeds and not self.common_cause_events:
            raise ValueError("at least one seed or common-cause event is required")
        return self


class ScenarioVersionRead(StrictModel):
    scenario_id: UUID
    version_id: UUID
    organization_id: UUID
    model_id: UUID
    name: str
    description: str | None
    version_no: int
    status: str
    validation_status: str
    checksum: str | None
    created_at: datetime
    published_at: datetime | None


class ScenarioSeedRead(StrictModel):
    component_id: UUID
    initial_state: str
    start_step: int
    initial_failure_probability: Decimal | None


class ScenarioRecoveryRead(StrictModel):
    component_id: UUID
    recovery_start_delay_steps: int
    recovery_time_steps: int


class CommonCauseRead(StrictModel):
    external_key: str
    name: str
    start_step: int
    conditional_probability: Decimal | None
    shock_strength: Decimal
    target_component_ids: list[UUID]


class ScenarioVersionDetail(ScenarioVersionRead):
    """0.22.0: a published scenario version with where the attack starts and how assets recover."""

    seeds: list[ScenarioSeedRead]
    recoveries: list[ScenarioRecoveryRead]
    common_cause_events: list[CommonCauseRead]


class ScenarioVersionPage(StrictModel):
    items: list[ScenarioVersionRead]
    total: int
    limit: int
    offset: int


class ParameterSetCreate(StrictModel):
    model_id: UUID
    name: str = Field(min_length=1, max_length=200)
    mode: Literal["deterministic", "monte_carlo"] = "deterministic"
    max_steps: int = Field(default=10, ge=1, le=100)
    step_duration_minutes: Decimal = Field(default=Decimal("1"), gt=0)
    monte_carlo_iterations: int | None = Field(default=None, ge=1, le=5000)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_mode(self) -> "ParameterSetCreate":
        if self.mode == "monte_carlo" and self.monte_carlo_iterations is None:
            raise ValueError("monte_carlo_iterations is required for monte_carlo mode")
        if self.mode == "deterministic" and self.monte_carlo_iterations is not None:
            raise ValueError("monte_carlo_iterations is not used by deterministic mode")
        threshold = self.parameters.get("propagation_threshold", "0.5")
        if not Decimal("0") <= Decimal(str(threshold)) <= Decimal("1"):
            raise ValueError("propagation_threshold must be between 0 and 1")
        return self


class ParameterSetRead(StrictModel):
    id: UUID
    organization_id: UUID
    model_id: UUID
    name: str
    version_no: int
    mode: str
    max_steps: int
    step_duration_minutes: Decimal
    monte_carlo_iterations: int | None
    parameters: dict[str, Any]
    checksum: str | None
    status: str
    created_at: datetime
    published_at: datetime | None


class ParameterSetPage(StrictModel):
    items: list[ParameterSetRead]
    total: int
    limit: int
    offset: int


class RunCreate(StrictModel):
    scenario_version_id: UUID
    parameter_set_version_id: UUID
    control_set_id: UUID | None = None
    master_seed: int = Field(ge=0, le=18_446_744_073_709_551_615)
    iterations: int | None = Field(default=None, ge=1, le=5000)
    include_trace: bool = True


class RunAccepted(StrictModel):
    run_id: UUID
    status: str
    status_url: str
    result_url: str
    correlation_id: str


class RunRead(StrictModel):
    id: UUID
    model_id: UUID
    scenario_version_id: UUID
    parameter_set_version_id: UUID
    mode: str
    control_set_id: UUID | None
    status: str
    phase: str
    progress_percent: int
    current_step: int | None
    iterations_completed: int | None
    iteration_count: int | None
    simulator_version: str
    impact_method_version: str
    master_seed: int
    validation_status: str
    error: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunPage(StrictModel):
    items: list[RunRead]
    total: int
    limit: int
    offset: int


class OpenModel(BaseModel):
    """Documents a stored JSON document: named fields are described, any other field passes through."""

    model_config = ConfigDict(extra="allow")


DecimalText = Annotated[str, Field(pattern=r"^-?[0-9]+(\.[0-9]+)?$", description="Decimal number as text")]


class ExecutionSemantics(OpenModel):
    mode: Literal["deterministic", "monte_carlo"]
    kind: Literal["conditional_on_initial_failures", "sampled_iterations"] = Field(
        description=(
            "conditional_on_initial_failures: one calculation on the condition that the scenario's "
            "initial failures happened (initial_failure_probability is not applied; not an expected "
            "value). sampled_iterations: every iteration samples failures with their probabilities."
        )
    )
    description: str


class MonteCarloQuantiles(OpenModel):
    p05: DecimalText | None = Field(default=None, description="Since 0.18.0-working; absent in older results")
    p10: DecimalText | None = Field(default=None, description="Since 0.18.0-working; absent in older results")
    p50: DecimalText
    p90: DecimalText
    p95: DecimalText


class MonteCarloSummary(OpenModel):
    iterations: int
    master_seed: int
    quantiles: MonteCarloQuantiles = Field(
        description="Quantiles of the per-iteration IMPACT-1.0 impact_score (6 decimals)"
    )
    confidence_interval_95: dict[str, DecimalText] | None = None
    representative_trace: str | None = None
    zero_impact_iterations: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Since 0.18.0-working: iterations whose impact_score, the same per-iteration value the "
            "quantiles use, rounded to 6 decimals, equals 0.000000. Absent in older results."
        ),
    )
    zero_impact_share: DecimalText | None = Field(
        default=None,
        description="Since 0.18.0-working: zero_impact_iterations / iterations, a fraction in [0, 1]. Absent in older results.",
    )


class SimulationResultDocument(OpenModel):
    """GET /simulation-runs/{run_id}/result: the stored result document plus fields added when read."""

    run_id: str
    impact_score: DecimalText
    validation_status: str
    execution_semantics: ExecutionSemantics | None = Field(
        default=None, description="Since 0.18.0-working; derived from parameter_set.mode when the result is read"
    )
    monte_carlo: MonteCarloSummary | None = Field(default=None, description="null for a deterministic run")
    financial: SimulationFinancial | None = Field(
        default=None,
        description=(
            "Since 0.23.0-working: financial estimate of the run in tenge (FIN-1.0, docs/fin/FIN-1.0.md); "
            "null for results stored before FIN-1.0"
        ),
    )


class PublicationDecision(StrictModel):
    decision_note: str | None = Field(default=None, max_length=2000)


def _etag(payload: object) -> str:
    return f'"{canonical_hash(payload)}"'


def _require_if_match(supplied: str | None, current: str) -> None:
    if not supplied:
        raise ProblemException(
            status=428,
            code="resource.precondition_required",
            title="If-Match required",
            detail="Supply the current ETag before publishing this resource",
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


def _scenario_row(connection, scenario_id: UUID, version_id: UUID, organization_id: UUID, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return connection.execute(
        text(
            """
            SELECT s.id AS scenario_id, sv.id AS version_id,
                   s.organization_id, sv.model_id, s.name, s.description,
                   sv.version_no, sv.status::text AS status,
                   sv.validation_status::text AS validation_status,
                   sv.checksum, sv.created_at, sv.published_at
            FROM scenario s
            JOIN scenario_version sv ON sv.scenario_id = s.id
            WHERE s.id = :scenario_id AND sv.id = :version_id
              AND s.organization_id = :organization_id
            """ + suffix
        ),
        {
            "scenario_id": scenario_id,
            "version_id": version_id,
            "organization_id": organization_id,
        },
    ).mappings().one_or_none()


def _scenario_snapshot(connection, scenario_id: UUID, version_id: UUID, organization_id: UUID):
    row = _scenario_row(connection, scenario_id, version_id, organization_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="scenario.not_found",
            title="Scenario not found",
            detail="The requested scenario version was not found",
        )
    seeds = [
        dict(item)
        for item in connection.execute(
            text(
                "SELECT * FROM scenario_seed WHERE scenario_version_id = :id "
                "ORDER BY start_step, component_id"
            ),
            {"id": version_id},
        ).mappings()
    ]
    recoveries = [
        dict(item)
        for item in connection.execute(
            text(
                "SELECT * FROM scenario_recovery WHERE scenario_version_id = :id "
                "ORDER BY component_id"
            ),
            {"id": version_id},
        ).mappings()
    ]
    common_causes = [
        dict(item)
        for item in connection.execute(
            text(
                "SELECT * FROM common_cause_event WHERE scenario_version_id = :id "
                "ORDER BY start_step, external_key"
            ),
            {"id": version_id},
        ).mappings()
    ]
    common_cause_targets = [
        dict(item)
        for item in connection.execute(
            text(
                "SELECT cct.* FROM common_cause_target cct "
                "JOIN common_cause_event cce ON cce.id = cct.common_cause_event_id "
                "WHERE cce.scenario_version_id = :id "
                "ORDER BY cct.common_cause_event_id, cct.component_id"
            ),
            {"id": version_id},
        ).mappings()
    ]
    return {
        "scenario": dict(row),
        "seeds": seeds,
        "recoveries": recoveries,
        "common_causes": common_causes,
        "common_cause_targets": common_cause_targets,
    }


def _parameter_row(connection, parameter_id: UUID, organization_id: UUID, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return connection.execute(
        text(
            """
            SELECT id, organization_id, model_id, name, version_no, mode,
                   max_steps, step_duration_minutes, monte_carlo_iterations,
                   parameters, checksum, status::text AS status,
                   created_at, published_at
            FROM simulation_parameter_set
            WHERE id = :id AND organization_id = :organization_id
            """ + suffix
        ),
        {"id": parameter_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _require_published_model(connection, model_id: UUID, organization_id: UUID) -> dict[str, Any]:
    row = connection.execute(
        text(
            """
            SELECT id, version_no, checksum, status::text AS status
            FROM infrastructure_model
            WHERE id = :id AND organization_id = :organization_id
            """
        ),
        {"id": model_id, "organization_id": organization_id},
    ).mappings().one_or_none()
    if row is None or row["status"] != "published":
        raise ProblemException(
            status=409,
            code="simulation.model_not_published",
            title="Published model required",
            detail="Scenario and simulation resources require a published infrastructure model",
        )
    return dict(row)


@router.get("/simulation-capabilities")
def get_simulation_capabilities() -> dict[str, object]:
    # 0.19.0 (issue #84): whether the local LLM explanation is switched on (the response is an open object).
    return {**simulation_capabilities(),
            "llm_explanation": {"enabled": get_settings().llm_explain_enabled, "local_only": True}}


@router.get("/scenarios", response_model=ScenarioVersionPage)
def list_scenarios(
    user: ScenarioReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ScenarioVersionPage:
    parameters = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM scenario_version "
                "WHERE organization_id = :organization_id AND status = 'published'"
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT s.id AS scenario_id, sv.id AS version_id,
                       s.organization_id, sv.model_id, s.name, s.description,
                       sv.version_no, sv.status::text AS status,
                       sv.validation_status::text AS validation_status,
                       sv.checksum, sv.created_at, sv.published_at
                FROM scenario s
                JOIN scenario_version sv ON sv.scenario_id = s.id
                WHERE s.organization_id = :organization_id
                  AND sv.status = 'published'
                ORDER BY sv.created_at DESC, sv.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ).mappings().all()
    return ScenarioVersionPage(
        items=[ScenarioVersionRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/scenarios/{scenario_id}/versions/{version_id}", response_model=ScenarioVersionDetail)
def get_scenario_version(scenario_id: UUID, version_id: UUID, user: ScenarioReader) -> ScenarioVersionDetail:
    """0.22.0: one published scenario version with its seeds, recoveries and common-cause events."""
    parameters = {"organization_id": user.organization_id, "scenario_id": scenario_id, "version_id": version_id}
    with get_engine().connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT s.id AS scenario_id, sv.id AS version_id,
                       s.organization_id, sv.model_id, s.name, s.description,
                       sv.version_no, sv.status::text AS status,
                       sv.validation_status::text AS validation_status,
                       sv.checksum, sv.created_at, sv.published_at
                FROM scenario s
                JOIN scenario_version sv ON sv.scenario_id = s.id
                WHERE s.organization_id = :organization_id AND s.id = :scenario_id
                  AND sv.id = :version_id AND sv.status = 'published'
                """
            ),
            parameters,
        ).mappings().one_or_none()
        if row is None:
            raise ProblemException(
                status=404,
                code="scenario.not_found",
                title="Scenario not found",
                detail="The requested published scenario version was not found",
            )
        seeds = connection.execute(
            text(
                """
                SELECT ss.component_id, ss.initial_state::text AS initial_state, ss.start_step,
                       ss.initial_failure_probability
                FROM scenario_seed ss
                JOIN technical_component tc ON tc.id = ss.component_id
                WHERE ss.scenario_version_id = :version_id
                ORDER BY ss.start_step, tc.external_key
                """
            ),
            parameters,
        ).mappings().all()
        recoveries = connection.execute(
            text(
                """
                SELECT sr.component_id, sr.recovery_start_delay_steps, sr.recovery_time_steps
                FROM scenario_recovery sr
                JOIN technical_component tc ON tc.id = sr.component_id
                WHERE sr.scenario_version_id = :version_id
                ORDER BY tc.external_key
                """
            ),
            parameters,
        ).mappings().all()
        events = connection.execute(
            text(
                """
                SELECT e.id, e.external_key, e.name, e.start_step, e.conditional_probability,
                       e.shock_strength,
                       coalesce(array_agg(t.component_id ORDER BY t.component_id)
                                FILTER (WHERE t.component_id IS NOT NULL), '{}') AS target_component_ids
                FROM common_cause_event e
                LEFT JOIN common_cause_target t ON t.common_cause_event_id = e.id
                WHERE e.scenario_version_id = :version_id
                GROUP BY e.id
                ORDER BY e.start_step, e.external_key
                """
            ),
            parameters,
        ).mappings().all()
    return ScenarioVersionDetail(
        **row,
        seeds=[ScenarioSeedRead(**item) for item in seeds],
        recoveries=[ScenarioRecoveryRead(**item) for item in recoveries],
        common_cause_events=[
            CommonCauseRead(**{k: v for k, v in item.items() if k != "id"}) for item in events
        ],
    )


@router.post("/scenarios", response_model=ScenarioVersionRead, status_code=201)
def create_scenario(
    payload: ScenarioCreate,
    request: Request,
    response: Response,
    user: ScenarioEditor,
) -> ScenarioVersionRead:
    validate_csrf(request, user)
    scenario_id = uuid4()
    version_id = uuid4()
    try:
        with get_engine().begin() as connection:
            _require_published_model(connection, payload.model_id, user.organization_id)
            referenced = {item.component_id for item in payload.seeds + payload.recoveries}
            referenced.update(
                component_id
                for event in payload.common_cause_events
                for component_id in event.target_component_ids
            )
            if referenced:
                found = set(
                    connection.execute(
                        text(
                            "SELECT id FROM technical_component "
                            "WHERE model_id = :model_id "
                            "AND id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"model_id": payload.model_id, "ids": list(referenced)},
                    ).scalars()
                )
                if found != referenced:
                    raise ProblemException(
                        status=422,
                        code="scenario.component_not_found",
                        title="Scenario component not found",
                        detail="Every seed and recovery must reference the selected model",
                    )
            connection.execute(
                text(
                    """
                    INSERT INTO scenario (
                        id, organization_id, name, description, created_by
                    ) VALUES (
                        :id, :organization_id, :name, :description, :created_by
                    )
                    """
                ),
                {
                    "id": scenario_id,
                    "organization_id": user.organization_id,
                    "name": payload.name,
                    "description": payload.description,
                    "created_by": user.id,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO scenario_version (
                        id, scenario_id, organization_id, model_id,
                        version_no, status, validation_status, created_by
                    ) VALUES (
                        :id, :scenario_id, :organization_id, :model_id,
                        1, 'draft', 'unvalidated', :created_by
                    )
                    """
                ),
                {
                    "id": version_id,
                    "scenario_id": scenario_id,
                    "organization_id": user.organization_id,
                    "model_id": payload.model_id,
                    "created_by": user.id,
                },
            )
            for item in payload.seeds:
                connection.execute(
                    text(
                        """
                        INSERT INTO scenario_seed (
                            scenario_version_id, model_id, component_id,
                            initial_state, start_step, initial_failure_probability
                        ) VALUES (
                            :scenario_version_id, :model_id, :component_id,
                            CAST(:initial_state AS component_state),
                            :start_step, :initial_failure_probability
                        )
                        """
                    ),
                    {
                        "scenario_version_id": version_id,
                        "model_id": payload.model_id,
                        **item.model_dump(),
                    },
                )
            for item in payload.recoveries:
                connection.execute(
                    text(
                        """
                        INSERT INTO scenario_recovery (
                            scenario_version_id, model_id, component_id,
                            recovery_start_delay_steps, recovery_time_steps
                        ) VALUES (
                            :scenario_version_id, :model_id, :component_id,
                            :recovery_start_delay_steps, :recovery_time_steps
                        )
                        """
                    ),
                    {
                        "scenario_version_id": version_id,
                        "model_id": payload.model_id,
                        **item.model_dump(),
                    },
                )
            for event in payload.common_cause_events:
                event_id = uuid4()
                connection.execute(
                    text(
                        """
                        INSERT INTO common_cause_event (
                            id, scenario_version_id, model_id, external_key,
                            name, start_step, conditional_probability, shock_strength
                        ) VALUES (
                            :id, :scenario_version_id, :model_id, :external_key,
                            :name, :start_step, :conditional_probability, :shock_strength
                        )
                        """
                    ),
                    {
                        "id": event_id,
                        "scenario_version_id": version_id,
                        "model_id": payload.model_id,
                        **event.model_dump(exclude={"target_component_ids"}),
                    },
                )
                for component_id in event.target_component_ids:
                    connection.execute(
                        text(
                            """
                            INSERT INTO common_cause_target (
                                common_cause_event_id, component_id, model_id
                            ) VALUES (:event_id, :component_id, :model_id)
                            """
                        ),
                        {
                            "event_id": event_id,
                            "component_id": component_id,
                            "model_id": payload.model_id,
                        },
                    )
            row = _scenario_row(connection, scenario_id, version_id, user.organization_id)
            snapshot = _scenario_snapshot(connection, scenario_id, version_id, user.organization_id)
            etag = _etag(snapshot)
            append_audit(
                connection,
                user=user,
                action="scenarios.create",
                object_type="scenario_version",
                object_id=version_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=etag.strip('"'),
                details={
                    "model_id": str(payload.model_id),
                    "seed_count": len(payload.seeds),
                    "common_cause_count": len(payload.common_cause_events),
                },
            )
    except IntegrityError as exc:
        raise ProblemException(
            status=409,
            code="scenario.duplicate",
            title="Scenario already exists",
            detail="A scenario with this name already exists",
        ) from exc
    response.headers["ETag"] = etag
    return ScenarioVersionRead(**row)


@router.post(
    "/scenarios/{scenario_id}/versions/{version_id}/publish",
    response_model=ScenarioVersionRead,
)
def publish_scenario(
    scenario_id: UUID,
    version_id: UUID,
    request: Request,
    response: Response,
    user: ScenarioPublisher,
    if_match: IfMatch = None,
) -> ScenarioVersionRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _scenario_row(
            connection, scenario_id, version_id, user.organization_id, lock=True
        )
        if before is None:
            raise ProblemException(
                status=404,
                code="scenario.not_found",
                title="Scenario not found",
                detail="The requested scenario version was not found",
            )
        snapshot = _scenario_snapshot(connection, scenario_id, version_id, user.organization_id)
        _require_if_match(if_match, _etag(snapshot))
        if before["status"] != "draft":
            raise ProblemException(
                status=409,
                code="scenario.immutable",
                title="Scenario is immutable",
                detail="Only a draft scenario version can be published",
            )
        if not snapshot["seeds"] and not snapshot["common_causes"]:
            raise ProblemException(
                status=422,
                code="scenario.seed_required",
                title="Scenario seed required",
                detail="At least one scenario seed or common-cause event is required",
            )
        checksum = canonical_hash(snapshot)
        connection.execute(
            text(
                """
                UPDATE scenario_version
                SET status = 'published', validation_status = 'synthetic_only',
                    checksum = :checksum, published_at = clock_timestamp()
                WHERE id = :id
                """
            ),
            {"id": version_id, "checksum": checksum},
        )
        after = _scenario_row(connection, scenario_id, version_id, user.organization_id)
        new_etag = _etag(
            _scenario_snapshot(connection, scenario_id, version_id, user.organization_id)
        )
        append_audit(
            connection,
            user=user,
            action="scenarios.publish",
            object_type="scenario_version",
            object_id=version_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_etag(snapshot).strip('"'),
            after_hash=new_etag.strip('"'),
            details={"checksum": checksum, "validation_status": "synthetic_only"},
        )
    response.headers["ETag"] = new_etag
    return ScenarioVersionRead(**after)


@router.post("/parameter-sets", response_model=ParameterSetRead, status_code=201)
def create_parameter_set(
    payload: ParameterSetCreate,
    request: Request,
    response: Response,
    user: ScenarioEditor,
) -> ParameterSetRead:
    validate_csrf(request, user)
    parameter_id = uuid4()
    with get_engine().begin() as connection:
        _require_published_model(connection, payload.model_id, user.organization_id)
        connection.execute(
            text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
            {"id": user.organization_id},
        )
        version_no = connection.execute(
            text(
                """
                SELECT coalesce(max(version_no), 0) + 1
                FROM simulation_parameter_set
                WHERE organization_id = :organization_id
                  AND model_id = :model_id AND name = :name
                """
            ),
            {
                "organization_id": user.organization_id,
                "model_id": payload.model_id,
                "name": payload.name,
            },
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO simulation_parameter_set (
                    id, organization_id, model_id, name, version_no, mode,
                    max_steps, step_duration_minutes, monte_carlo_iterations,
                    parameters, status, created_by
                ) VALUES (
                    :id, :organization_id, :model_id, :name, :version_no, :mode,
                    :max_steps, :step_duration_minutes, :monte_carlo_iterations,
                    CAST(:parameters AS jsonb), 'draft', :created_by
                )
                """
            ),
            {
                "id": parameter_id,
                "organization_id": user.organization_id,
                "created_by": user.id,
                "parameters": json.dumps(payload.parameters, sort_keys=True),
                "version_no": version_no,
                **payload.model_dump(exclude={"parameters"}),
            },
        )
        row = _parameter_row(connection, parameter_id, user.organization_id)
        etag = _etag(dict(row))
        append_audit(
            connection,
            user=user,
            action="parameter_sets.create",
            object_type="simulation_parameter_set",
            object_id=parameter_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=etag.strip('"'),
            details={"mode": payload.mode, "model_id": str(payload.model_id)},
        )
    response.headers["ETag"] = etag
    return ParameterSetRead(**row)


@router.get("/parameter-sets", response_model=ParameterSetPage)
def list_parameter_sets(
    user: ScenarioReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ParameterSetPage:
    parameters = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM simulation_parameter_set "
                "WHERE organization_id = :organization_id AND status = 'published'"
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, organization_id, model_id, name, version_no,
                       mode::text AS mode, max_steps, step_duration_minutes,
                       monte_carlo_iterations, parameters, checksum,
                       status::text AS status, created_at, published_at
                FROM simulation_parameter_set
                WHERE organization_id = :organization_id
                  AND status = 'published'
                ORDER BY created_at DESC, id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ).mappings().all()
    return ParameterSetPage(
        items=[ParameterSetRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/parameter-sets/{parameter_id}/publish", response_model=ParameterSetRead)
def publish_parameter_set(
    parameter_id: UUID,
    request: Request,
    response: Response,
    user: ScenarioPublisher,
    if_match: IfMatch = None,
) -> ParameterSetRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _parameter_row(connection, parameter_id, user.organization_id, lock=True)
        if before is None:
            raise ProblemException(
                status=404,
                code="parameter_set.not_found",
                title="Parameter set not found",
                detail="The requested parameter set was not found",
            )
        current_etag = _etag(dict(before))
        _require_if_match(if_match, current_etag)
        if before["status"] != "draft":
            raise ProblemException(
                status=409,
                code="parameter_set.immutable",
                title="Parameter set is immutable",
                detail="Only a draft parameter set can be published",
            )
        if before["mode"] == "monte_carlo":
            MonteCarloPlan(master_seed=0, iterations=before["monte_carlo_iterations"])
        checksum = canonical_hash(dict(before))
        connection.execute(
            text(
                """
                UPDATE simulation_parameter_set
                SET status = 'published', checksum = :checksum,
                    published_at = clock_timestamp()
                WHERE id = :id
                """
            ),
            {"id": parameter_id, "checksum": checksum},
        )
        after = _parameter_row(connection, parameter_id, user.organization_id)
        new_etag = _etag(dict(after))
        append_audit(
            connection,
            user=user,
            action="parameter_sets.publish",
            object_type="simulation_parameter_set",
            object_id=parameter_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=current_etag.strip('"'),
            after_hash=new_etag.strip('"'),
            details={"checksum": checksum, "mode": before["mode"]},
        )
    response.headers["ETag"] = new_etag
    return ParameterSetRead(**after)


@router.post("/simulation-runs", response_model=RunAccepted, status_code=202)
def create_run(
    payload: RunCreate,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    user: RunCreator,
    idempotency_key: IdempotencyKey,
) -> RunAccepted:
    validate_csrf(request, user)
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise ProblemException(
            status=428,
            code="idempotency.key_required",
            title="Idempotency-Key required",
            detail="Supply an Idempotency-Key between 8 and 128 characters",
        )
    request_document = payload.model_dump(mode="json")
    request_fingerprint = canonical_hash(request_document)
    key_hash = sha256(idempotency_key.encode()).hexdigest()
    run_id = uuid4()
    created = False
    with get_engine().begin() as connection:
        connection.execute(
            text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
            {"id": user.organization_id},
        )
        existing = connection.execute(
            text(
                """
                SELECT id, status::text AS status, input_snapshot
                FROM simulation_run
                WHERE organization_id = :organization_id
                  AND created_by = :created_by
                  AND input_snapshot->>'idempotency_key_hash' = :key_hash
                ORDER BY created_at DESC LIMIT 1
                """
            ),
            {
                "organization_id": user.organization_id,
                "created_by": user.id,
                "key_hash": key_hash,
            },
        ).mappings().one_or_none()
        if existing is not None:
            if existing["input_snapshot"].get("request_fingerprint") != request_fingerprint:
                raise ProblemException(
                    status=409,
                    code="idempotency.conflict",
                    title="Idempotency conflict",
                    detail="The Idempotency-Key was already used for a different request",
                )
            run_id = existing["id"]
            status = existing["status"]
        else:
            scenario = connection.execute(
                text(
                    """
                    SELECT sv.id, sv.model_id, sv.status::text AS status,
                           sv.validation_status::text AS validation_status,
                           sv.checksum, sv.version_no,
                           im.version_no AS model_version, im.checksum AS model_checksum,
                           im.status::text AS model_status
                    FROM scenario_version sv
                    JOIN infrastructure_model im ON im.id = sv.model_id
                    WHERE sv.id = :id AND sv.organization_id = :organization_id
                    """
                ),
                {
                    "id": payload.scenario_version_id,
                    "organization_id": user.organization_id,
                },
            ).mappings().one_or_none()
            parameter = _parameter_row(
                connection, payload.parameter_set_version_id, user.organization_id
            )
            if scenario is None or parameter is None:
                raise ProblemException(
                    status=404,
                    code="simulation.input_not_found",
                    title="Simulation input not found",
                    detail="Scenario or parameter set was not found",
                )
            if (
                scenario["status"] != "published"
                or scenario["validation_status"] in {"unvalidated", "rejected"}
                or scenario["model_status"] != "published"
                or parameter["status"] != "published"
                or parameter["model_id"] != scenario["model_id"]
            ):
                raise ProblemException(
                    status=409,
                    code="simulation.input_not_published",
                    title="Published simulation inputs required",
                    detail="Model, scenario and parameter set must be published and compatible",
                )
            control_set = None
            if payload.control_set_id is not None:
                control_set = connection.execute(
                    text(
                        """
                        SELECT id, model_id, name, version_no, checksum,
                               status::text AS status
                        FROM control_set
                        WHERE id = :id AND organization_id = :organization_id
                        """
                    ),
                    {
                        "id": payload.control_set_id,
                        "organization_id": user.organization_id,
                    },
                ).mappings().one_or_none()
                if control_set is None:
                    raise ProblemException(
                        status=404,
                        code="simulation.control_set_not_found",
                        title="Control set not found",
                        detail="The requested control set was not found",
                    )
                if (
                    control_set["status"] != "published"
                    or control_set["model_id"] != scenario["model_id"]
                ):
                    raise ProblemException(
                        status=409,
                        code="simulation.control_set_not_published",
                        title="Published compatible control set required",
                        detail="The control set must be published for the selected model",
                    )
            if parameter["mode"] not in {"deterministic", "monte_carlo"}:
                raise ProblemException(
                    status=422,
                    code="simulation.mode_not_executable",
                    title="Simulation mode is not executable",
                    detail="V10 executes deterministic and Monte Carlo parameter sets",
                    extra={"capabilities": simulation_capabilities()},
                )
            if parameter["mode"] == "deterministic" and payload.iterations is not None:
                raise ProblemException(
                    status=422,
                    code="simulation.iterations_not_applicable",
                    title="Iterations are not applicable",
                    detail="iterations is reserved for Monte Carlo runs",
                )
            iteration_count = None
            if parameter["mode"] == "monte_carlo":
                if (
                    payload.iterations is not None
                    and payload.iterations > parameter["monte_carlo_iterations"]
                ):
                    raise ProblemException(
                        status=422,
                        code="simulation.iteration_limit_exceeded",
                        title="Iteration limit exceeded",
                        detail="Run iterations cannot exceed the published parameter-set limit",
                    )
                iteration_count = payload.iterations or parameter["monte_carlo_iterations"]
                MonteCarloPlan(
                    master_seed=payload.master_seed,
                    iterations=iteration_count,
                )
                model_units = connection.execute(
                    text(
                        """
                        SELECT greatest(1,
                            (SELECT count(*) FROM technical_component WHERE model_id = :model_id)
                          + (SELECT count(*) FROM dependency WHERE model_id = :model_id)
                          + (SELECT count(*) FROM common_cause_target WHERE model_id = :model_id)
                        )
                        """
                    ),
                    {"model_id": scenario["model_id"]},
                ).scalar_one()
                try:
                    validate_monte_carlo_workload(iteration_count, model_units)
                except ValueError as exc:
                    raise ProblemException(
                        status=422,
                        code="simulation.workload_limit_exceeded",
                        title="Monte Carlo workload limit exceeded",
                        detail=str(exc),
                        extra={"iterations": iteration_count, "model_units": model_units},
                    ) from exc
            snapshot = {
                "schema_version": "1.1",
                "idempotency_key_hash": key_hash,
                "request_fingerprint": request_fingerprint,
                "request": request_document,
                "model": {
                    "id": str(scenario["model_id"]),
                    "version": scenario["model_version"],
                    "checksum": scenario["model_checksum"],
                },
                "scenario": {
                    "id": str(scenario["id"]),
                    "version": scenario["version_no"],
                    "checksum": scenario["checksum"],
                },
                "parameter_set": {
                    "id": str(parameter["id"]),
                    "version": parameter["version_no"],
                    "checksum": parameter["checksum"],
                    "mode": parameter["mode"],
                },
                "control_set": (
                    {
                        "id": str(control_set["id"]),
                        "name": control_set["name"],
                        "version": control_set["version_no"],
                        "checksum": control_set["checksum"],
                    }
                    if control_set is not None
                    else None
                ),
                "iterations": iteration_count,
            }
            connection.execute(
                text(
                    """
                    INSERT INTO simulation_run (
                        id, organization_id, model_id, model_version,
                        scenario_version_id, parameter_set_version_id,
                        control_set_id, created_by, status, phase,
                        simulator_version, impact_method_version, master_seed,
                        iteration_count, iterations_completed,
                        input_fingerprint, input_snapshot, validation_status
                    ) VALUES (
                        :id, :organization_id, :model_id, :model_version,
                        :scenario_version_id, :parameter_set_version_id,
                        :control_set_id, :created_by, 'queued', 'queued',
                        :simulator_version, :impact_method_version, :master_seed,
                        :iteration_count, :iterations_completed,
                        :input_fingerprint, CAST(:input_snapshot AS jsonb),
                        'synthetic_only'
                    )
                    """
                ),
                {
                    "id": run_id,
                    "organization_id": user.organization_id,
                    "model_id": scenario["model_id"],
                    "model_version": scenario["model_version"],
                    "scenario_version_id": payload.scenario_version_id,
                    "parameter_set_version_id": payload.parameter_set_version_id,
                    "control_set_id": payload.control_set_id,
                    "created_by": user.id,
                    "simulator_version": SIMULATOR_VERSION,
                    "impact_method_version": IMPACT_METHOD_VERSION,
                    "master_seed": payload.master_seed,
                    "iteration_count": iteration_count,
                    "iterations_completed": 0 if iteration_count is not None else None,
                    "input_fingerprint": request_fingerprint,
                    "input_snapshot": json.dumps(snapshot, sort_keys=True),
                },
            )
            append_audit(
                connection,
                user=user,
                action="simulation_runs.create",
                object_type="simulation_run",
                object_id=run_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=request_fingerprint,
                details={
                    "mode": parameter["mode"],
                    "master_seed": payload.master_seed,
                    "iterations": iteration_count,
                    "control_set_id": (
                        str(payload.control_set_id) if payload.control_set_id else None
                    ),
                },
            )
            status = "queued"
            created = True

    if created:
        background_tasks.add_task(execute_run, run_id)
    response.headers["Retry-After"] = "2"
    response.headers["Location"] = f"/api/v1/simulation-runs/{run_id}"
    return RunAccepted(
        run_id=run_id,
        status=status,
        status_url=f"/api/v1/simulation-runs/{run_id}",
        result_url=f"/api/v1/simulation-runs/{run_id}/result",
        correlation_id=request.state.correlation_id,
    )


def _run_row(connection, run_id: UUID, organization_id: UUID):
    return connection.execute(
        text(
            """
            SELECT sr.id, sr.model_id, sr.scenario_version_id,
                   sr.parameter_set_version_id, sps.mode::text AS mode,
                   sr.control_set_id, sr.status::text AS status,
                   sr.phase::text AS phase,
                   sr.progress_percent, sr.current_step, sr.iterations_completed,
                   sr.iteration_count, sr.simulator_version, sr.impact_method_version,
                   sr.master_seed, sr.validation_status::text AS validation_status,
                   sr.error, sr.created_at, sr.updated_at, sr.started_at, sr.finished_at
            FROM simulation_run sr
            JOIN simulation_parameter_set sps ON sps.id = sr.parameter_set_version_id
            WHERE sr.id = :id AND sr.organization_id = :organization_id
            """
        ),
        {"id": run_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _result_document(connection, run_id: UUID, organization_id: UUID) -> dict[str, Any]:
    run = _run_row(connection, run_id, organization_id)
    if run is None:
        raise ProblemException(
            status=404,
            code="run.not_found",
            title="Simulation run not found",
            detail="The requested run was not found",
        )
    if run["status"] != "completed":
        raise ProblemException(
            status=409,
            code="result.not_ready",
            title="Result is not ready",
            detail="A result is available only for a completed run",
        )
    result = connection.execute(
        text(
            """
            SELECT sr.result_document, sr.result_checksum,
                   sr.trace_checksum, sr.trace_event_count,
                   rp.publication_status::text AS publication_status,
                   rp.approved_by_user_id, rp.approved_at,
                   rp.revoked_at, rp.decision_note
            FROM simulation_result sr
            JOIN result_publication rp ON rp.run_id = sr.run_id
            WHERE sr.run_id = :run_id
            """
        ),
        {"run_id": run_id},
    ).mappings().one()
    document = dict(result["result_document"])
    document["publication"] = {
        "status": result["publication_status"],
        "approved_by_user_id": (
            str(result["approved_by_user_id"]) if result["approved_by_user_id"] else None
        ),
        "approved_at": result["approved_at"],
        "revoked_at": result["revoked_at"],
        "decision_note": result["decision_note"],
    }
    document["result_checksum"] = result["result_checksum"]
    # 0.18.0: derived from the mode when read (like "publication"); the stored document is unchanged.
    document["execution_semantics"] = execution_semantics((document.get("parameter_set") or {}).get("mode"))
    # 0.23.0: results stored before FIN-1.0 have no block; "financial": null is a derived field of the reply,
    # the stored document and result_checksum are unchanged.
    document.setdefault("financial", None)
    return document


@router.get("/simulation-runs", response_model=RunPage)
def list_runs(
    user: RunReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunPage:
    parameters = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM simulation_run "
                "WHERE organization_id = :organization_id"
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT sr.id, sr.model_id, sr.scenario_version_id,
                       sr.parameter_set_version_id, sps.mode::text AS mode,
                       sr.control_set_id, sr.status::text AS status,
                       sr.phase::text AS phase,
                       sr.progress_percent, sr.current_step, sr.iterations_completed,
                       sr.iteration_count, sr.simulator_version, sr.impact_method_version,
                       sr.master_seed, sr.validation_status::text AS validation_status,
                       sr.error, sr.created_at, sr.updated_at, sr.started_at, sr.finished_at
                FROM simulation_run sr
                JOIN simulation_parameter_set sps ON sps.id = sr.parameter_set_version_id
                WHERE sr.organization_id = :organization_id
                ORDER BY sr.created_at DESC, sr.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ).mappings().all()
    return RunPage(
        items=[RunRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/simulation-runs/{run_id}", response_model=RunRead)
def get_run(run_id: UUID, user: RunReader) -> RunRead:
    with get_engine().connect() as connection:
        row = _run_row(connection, run_id, user.organization_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="run.not_found",
            title="Simulation run not found",
            detail="The requested run was not found",
        )
    return RunRead(**row)


@router.post("/simulation-runs/{run_id}/cancel", response_model=RunRead, status_code=202)
def cancel_run(
    run_id: UUID,
    request: Request,
    user: RunCanceller,
) -> RunRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        row = connection.execute(
            text(
                """
                SELECT status::text AS status FROM simulation_run
                WHERE id = :id AND organization_id = :organization_id FOR UPDATE
                """
            ),
            {"id": run_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
        if row is None:
            raise ProblemException(
                status=404,
                code="run.not_found",
                title="Simulation run not found",
                detail="The requested run was not found",
            )
        if row["status"] not in {"queued", "running", "cancel_requested"}:
            raise ProblemException(
                status=409,
                code="run.not_cancellable",
                title="Run is not cancellable",
                detail="Only queued or running simulations can be cancelled",
            )
        if row["status"] != "cancel_requested":
            connection.execute(
                text(
                    """
                    UPDATE simulation_run
                    SET status = 'cancel_requested',
                        cancel_requested_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {"id": run_id},
            )
        updated = _run_row(connection, run_id, user.organization_id)
    return RunRead(**updated)


@router.get(
    "/simulation-runs/{run_id}/result",
    response_model=None,
    responses={200: {"model": SimulationResultDocument, "description": "Simulation result document"}},
)
def get_result(run_id: UUID, user: ResultReader) -> dict[str, Any]:
    with get_engine().connect() as connection:
        return _result_document(connection, run_id, user.organization_id)


@router.get("/simulation-runs/{run_id}/export")
def export_result(
    run_id: UUID,
    request: Request,
    user: ResultExporter,
    export_format: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
) -> Response:
    with get_engine().begin() as connection:
        document = _result_document(connection, run_id, user.organization_id)
        if export_format == "json":
            content = json_export(document)
            media_type = "application/json"
        else:
            content = result_csv_export(document)
            media_type = "text/csv; charset=utf-8"
        digest = content_sha256(content)
        append_audit(
            connection,
            user=user,
            action="simulation_results.export",
            object_type="simulation_result",
            object_id=run_id,
            result="success",
            correlation_id=request.state.correlation_id,
            details={"format": export_format, "content_sha256": digest},
        )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="aegis-result-{run_id}.{export_format}"'
            ),
            "X-Content-SHA256": digest,
        },
    )


@router.get("/simulation-runs/{run_id}/cascade-trace")
def get_cascade_trace(run_id: UUID, user: ResultReader) -> dict[str, Any]:
    with get_engine().connect() as connection:
        run = _run_row(connection, run_id, user.organization_id)
        if run is None:
            raise ProblemException(
                status=404,
                code="run.not_found",
                title="Simulation run not found",
                detail="The requested run was not found",
            )
        if run["status"] != "completed":
            raise ProblemException(
                status=409,
                code="result.not_ready",
                title="Trace is not ready",
                detail="A trace is available only for a completed run",
            )
        rows = connection.execute(
            text(
                """
                SELECT sequence_no, phase, step, component_id,
                       from_state::text AS from_state,
                       to_state::text AS to_state, cause, provider_id, details
                FROM cascade_trace_event
                WHERE run_id = :run_id ORDER BY sequence_no
                """
            ),
            {"run_id": run_id},
        ).mappings().all()
    return {"run_id": str(run_id), "events": [dict(row) for row in rows]}


@router.post("/simulation-runs/{run_id}/publication/approve")
def approve_result(
    run_id: UUID,
    payload: PublicationDecision,
    request: Request,
    user: ResultPublisher,
) -> dict[str, Any]:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        run = _run_row(connection, run_id, user.organization_id)
        if run is None:
            raise ProblemException(
                status=404,
                code="run.not_found",
                title="Simulation run not found",
                detail="The requested run was not found",
            )
        if run["status"] != "completed":
            raise ProblemException(
                status=409,
                code="result.not_ready",
                title="Result is not ready",
                detail="Only a completed result can be approved",
            )
        before = connection.execute(
            text(
                "SELECT publication_status::text AS status FROM result_publication "
                "WHERE run_id = :run_id FOR UPDATE"
            ),
            {"run_id": run_id},
        ).mappings().one()
        if before["status"] == "revoked":
            raise ProblemException(
                status=409,
                code="result.publication_revoked",
                title="Publication was revoked",
                detail="A revoked result cannot be approved again in Demo MVP+",
            )
        if before["status"] != "approved":
            connection.execute(
                text(
                    """
                    UPDATE result_publication
                    SET publication_status = 'approved',
                        approved_by_user_id = :user_id,
                        approved_at = clock_timestamp(),
                        revoked_at = NULL, decision_note = :decision_note
                    WHERE run_id = :run_id
                    """
                ),
                {
                    "run_id": run_id,
                    "user_id": user.id,
                    "decision_note": payload.decision_note,
                },
            )
            append_audit(
                connection,
                user=user,
                action="simulation_results.approve",
                object_type="simulation_result",
                object_id=run_id,
                result="success",
                correlation_id=request.state.correlation_id,
                details={"decision_note": payload.decision_note},
            )
        row = connection.execute(
            text(
                """
                SELECT publication_status::text AS status,
                       approved_by_user_id, approved_at, decision_note
                FROM result_publication WHERE run_id = :run_id
                """
            ),
            {"run_id": run_id},
        ).mappings().one()
    return dict(row)
