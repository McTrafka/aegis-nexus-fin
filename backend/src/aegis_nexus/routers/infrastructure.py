from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import (
    AuthenticatedUser,
    audit_permission_denied,
    current_user_from_request,
    validate_csrf,
)
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.financials import (
    BusinessServiceFinancialsPage,
    BusinessServiceFinancialsRead,
    BusinessServiceFinancialsWrite,
    format_money,
)
from aegis_nexus.graph_validation import GraphEdge, validate_dag
from aegis_nexus.model_lifecycle import (
    clone_model_version,
    model_content_checksum,
    model_etag,
    require_if_match,
    set_etag,
    validate_model,
)
from aegis_nexus.permissions import Permission, has_permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings
from aegis_nexus.simulation_service import canonical_hash


router = APIRouter(prefix="/models", tags=["Models"])

Criticality = Literal["low", "medium", "high", "critical"]
DependencyType = Literal["hard", "soft", "capacity", "data", "control"]
ModelStatus = Literal["draft", "validating", "published", "archived"]

CurrentUser = Annotated[AuthenticatedUser, Depends(current_user_from_request)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
ModelCreator = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.DRAFT_MODEL_CREATE)),
]
ModelEditor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.DRAFT_MODEL_UPDATE)),
]
InfrastructureEditor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.INFRASTRUCTURE_DRAFT_MANAGE)),
]
ModelPublisher = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.MODEL_PUBLISH)),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class ModelUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_change(self) -> "ModelUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class ModelRead(StrictModel):
    id: UUID
    organization_id: UUID
    version_no: int
    status: ModelStatus
    name: str
    description: str | None
    checksum: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None
    archived_at: datetime | None


class ModelPage(StrictModel):
    items: list[ModelRead]
    total: int
    limit: int
    offset: int


class ModelVersionCreate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class ModelValidationReport(StrictModel):
    status: Literal["valid", "invalid"]
    model_id: UUID
    counts: dict[str, int]
    issues: list[dict[str, object]]


class ComponentCreate(StrictModel):
    external_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
    )
    name: str = Field(min_length=1, max_length=200)
    component_type: str = Field(min_length=1, max_length=64)
    criticality: Criticality
    capacity: Decimal | None = Field(default=None, ge=0)


class ComponentUpdate(StrictModel):
    external_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
    )
    name: str | None = Field(default=None, min_length=1, max_length=200)
    component_type: str | None = Field(default=None, min_length=1, max_length=64)
    criticality: Criticality | None = None
    capacity: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_change(self) -> "ComponentUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        required_fields = {"external_key", "name", "component_type", "criticality"}
        for field in required_fields & self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ComponentRead(StrictModel):
    id: UUID
    model_id: UUID
    external_key: str
    name: str
    component_type: str
    criticality: Criticality
    capacity: Decimal | None
    created_at: datetime
    updated_at: datetime


class ComponentPage(StrictModel):
    items: list[ComponentRead]
    total: int
    limit: int
    offset: int


class ServiceComponentRead(StrictModel):
    component_id: UUID
    mandatory: bool
    weight: Decimal


class BusinessServiceRead(StrictModel):
    """0.22.0: a business service of the model and the components it relies on (read only)."""

    id: UUID
    model_id: UUID
    external_key: str
    name: str
    criticality: Criticality
    rto_target_minutes: int | None
    rpo_target_minutes: int | None
    components: list[ServiceComponentRead]


class BusinessServicePage(StrictModel):
    items: list[BusinessServiceRead]
    total: int
    limit: int
    offset: int


class DependencyCreate(StrictModel):
    provider_id: UUID
    dependent_id: UUID
    dependency_type: DependencyType
    weight: Decimal = Field(ge=0, le=1)
    propagation_probability: Decimal | None = Field(default=None, ge=0, le=1)
    delay_steps: int = Field(default=0, ge=0, le=100)


class DependencyUpdate(StrictModel):
    provider_id: UUID | None = None
    dependent_id: UUID | None = None
    dependency_type: DependencyType | None = None
    weight: Decimal | None = Field(default=None, ge=0, le=1)
    propagation_probability: Decimal | None = Field(default=None, ge=0, le=1)
    delay_steps: int | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def require_change(self) -> "DependencyUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        required_fields = {
            "provider_id",
            "dependent_id",
            "dependency_type",
            "weight",
            "delay_steps",
        }
        for field in required_fields & self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DependencyRead(StrictModel):
    id: UUID
    model_id: UUID
    provider_id: UUID
    dependent_id: UUID
    dependency_type: DependencyType
    weight: Decimal
    propagation_probability: Decimal | None
    delay_steps: int
    created_at: datetime
    updated_at: datetime


class DependencyPage(StrictModel):
    items: list[DependencyRead]
    total: int
    limit: int
    offset: int


def _hash(value: object) -> str:
    encoded = json.dumps(
        value,
        default=str,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _model_row(connection, model_id: UUID, organization_id: UUID, *, lock: bool = False):
    suffix = " FOR UPDATE" if lock else ""
    return connection.execute(
        text(
            """
            SELECT id, organization_id, version_no, status::text AS status,
                   name, description, checksum, created_by,
                   created_at, updated_at, published_at, archived_at
            FROM infrastructure_model
            WHERE id = :model_id AND organization_id = :organization_id
            """ + suffix
        ),
        {"model_id": model_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _require_model(connection, model_id: UUID, user: AuthenticatedUser, *, lock: bool = False):
    row = _model_row(connection, model_id, user.organization_id, lock=lock)
    if row is None:
        raise ProblemException(
            status=404,
            code="model.not_found",
            title="Model not found",
            detail="The requested infrastructure model was not found",
        )
    return row


def _deny(user: AuthenticatedUser, request: Request, permission: str) -> None:
    audit_permission_denied(
        user=user,
        correlation_id=request.state.correlation_id,
        permission=permission,
    )
    raise ProblemException(
        status=403,
        code="auth.forbidden",
        title="Permission denied",
        detail="The requested action is not permitted",
    )


def _require_model_read(user: AuthenticatedUser, request: Request, status: str) -> None:
    if status in {"draft", "validating"} and has_permission(
        set(user.roles), Permission.DRAFT_MODEL_READ
    ):
        return
    if status == "published" and has_permission(
        set(user.roles), Permission.PUBLISHED_MODEL_READ
    ):
        return
    if status == "archived" and has_permission(set(user.roles), Permission.MODEL_PUBLISH):
        return
    _deny(user, request, "model:read")


def _require_content_read(user: AuthenticatedUser, request: Request, status: str) -> None:
    if status in {"draft", "validating"} and has_permission(
        set(user.roles), Permission.INFRASTRUCTURE_DRAFT_MANAGE
    ):
        return
    if status == "published" and has_permission(
        set(user.roles), Permission.INFRASTRUCTURE_PUBLISHED_READ
    ):
        return
    if status == "archived" and has_permission(set(user.roles), Permission.MODEL_PUBLISH):
        return
    _deny(user, request, "infrastructure:read")


def _require_draft(model) -> None:
    if model["status"] != "draft":
        raise ProblemException(
            status=409,
            code="model.immutable",
            title="Model is immutable",
            detail="Only draft infrastructure models can be changed",
        )


def _component_exists(connection, model_id: UUID, component_id: UUID) -> bool:
    return bool(
        connection.execute(
            text(
                "SELECT 1 FROM technical_component "
                "WHERE id = :component_id AND model_id = :model_id"
            ),
            {"component_id": component_id, "model_id": model_id},
        ).scalar_one_or_none()
    )


def _graph_edges(connection, model_id: UUID) -> list[GraphEdge]:
    rows = connection.execute(
        text(
            "SELECT id, provider_id, dependent_id "
            "FROM dependency WHERE model_id = :model_id ORDER BY id"
        ),
        {"model_id": model_id},
    ).mappings()
    return [GraphEdge(**row) for row in rows]


def _raise_graph_invalid(report: dict[str, object]) -> None:
    raise ProblemException(
        status=422,
        code="graph.invalid",
        title="Graph validation failed",
        detail="The infrastructure dependency graph must be directed and acyclic",
        extra={
            "validation_status": report["status"],
            "issues": report["issues"],
        },
    )


def _translate_integrity_error(exc: IntegrityError, *, code: str, detail: str) -> None:
    raise ProblemException(
        status=409,
        code=code,
        title="Resource conflict",
        detail=detail,
    ) from exc


@router.get("", response_model=ModelPage)
def list_models(
    request: Request,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ModelPage:
    del request
    permissions = set(user.roles)
    if has_permission(permissions, Permission.MODEL_PUBLISH):
        status_filter = ""
    elif has_permission(permissions, Permission.DRAFT_MODEL_READ):
        status_filter = "AND status IN ('draft', 'validating', 'published')"
    elif has_permission(permissions, Permission.PUBLISHED_MODEL_READ):
        status_filter = "AND status = 'published'"
    else:
        raise ProblemException(
            status=403,
            code="auth.forbidden",
            title="Permission denied",
            detail="The requested action is not permitted",
        )

    parameters = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM infrastructure_model "
                "WHERE organization_id = :organization_id " + status_filter
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, organization_id, version_no, status::text AS status,
                       name, description, checksum, created_by,
                       created_at, updated_at, published_at, archived_at
                FROM infrastructure_model
                WHERE organization_id = :organization_id
                """ + status_filter +
                " ORDER BY version_no DESC LIMIT :limit OFFSET :offset"
            ),
            parameters,
        ).mappings().all()
    return ModelPage(items=[ModelRead(**row) for row in rows], total=total, limit=limit, offset=offset)


@router.post("", response_model=ModelRead, status_code=201)
def create_model(
    payload: ModelCreate,
    request: Request,
    response: Response,
    user: ModelCreator,
) -> ModelRead:
    validate_csrf(request, user)
    model_id = uuid4()
    with get_engine().begin() as connection:
        connection.execute(
            text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
            {"id": user.organization_id},
        )
        version_no = connection.execute(
            text(
                "SELECT coalesce(max(version_no), 0) + 1 "
                "FROM infrastructure_model WHERE organization_id = :organization_id"
            ),
            {"organization_id": user.organization_id},
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO infrastructure_model (
                    id, organization_id, version_no, status,
                    name, description, created_by
                ) VALUES (
                    :id, :organization_id, :version_no, 'draft',
                    :name, :description, :created_by
                )
                """
            ),
            {
                "id": model_id,
                "organization_id": user.organization_id,
                "version_no": version_no,
                "name": payload.name,
                "description": payload.description,
                "created_by": user.id,
            },
        )
        row = _require_model(connection, model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.create",
            object_type="infrastructure_model",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=_hash(dict(row)),
            details={"version_no": version_no},
        )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**row)


@router.get("/{model_id}", response_model=ModelRead)
def get_model(
    model_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
) -> ModelRead:
    with get_engine().connect() as connection:
        row = _require_model(connection, model_id, user)
        _require_model_read(user, request, row["status"])
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**row)


@router.patch("/{model_id}", response_model=ModelRead)
def update_model(
    model_id: UUID,
    payload: ModelUpdate,
    request: Request,
    response: Response,
    user: ModelEditor,
    if_match: IfMatch = None,
) -> ModelRead:
    validate_csrf(request, user)
    changes = payload.model_dump(exclude_unset=True)
    with get_engine().begin() as connection:
        before = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        _require_draft(before)
        assignments = ", ".join(f"{field} = :{field}" for field in changes)
        connection.execute(
            text(f"UPDATE infrastructure_model SET {assignments} WHERE id = :id"),
            {**changes, "id": model_id},
        )
        after = _require_model(connection, model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.update",
            object_type="infrastructure_model",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            after_hash=_hash(dict(after)),
            details={"changed_fields": sorted(changes)},
        )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**after)


@router.post("/{model_id}/validate", response_model=ModelValidationReport)
def validate_model_for_publication(
    model_id: UUID,
    request: Request,
    response: Response,
    user: ModelEditor,
) -> ModelValidationReport:
    validate_csrf(request, user)
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        if model["status"] not in {"draft", "validating"}:
            raise ProblemException(
                status=409,
                code="model.validation_state_invalid",
                title="Model cannot be validated",
                detail="Only draft or submitted models can be validated",
            )
        report = validate_model(connection, model_id)
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelValidationReport(**report)


@router.post("/{model_id}/submit", response_model=ModelRead)
def submit_model_for_publication(
    model_id: UUID,
    request: Request,
    response: Response,
    user: ModelEditor,
    if_match: IfMatch = None,
) -> ModelRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        _require_draft(before)
        report = validate_model(connection, model_id)
        if report["status"] != "valid":
            raise ProblemException(
                status=422,
                code="model.validation_failed",
                title="Model validation failed",
                detail="Resolve blocking validation issues before submission",
                extra={"validation_report": report},
            )
        connection.execute(
            text(
                "UPDATE infrastructure_model "
                "SET status = 'validating' WHERE id = :id"
            ),
            {"id": model_id},
        )
        after = _require_model(connection, model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.submit",
            object_type="infrastructure_model",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            after_hash=_hash(dict(after)),
            details={"validation_report": report},
        )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**after)


@router.post("/{model_id}/publish", response_model=ModelRead)
def publish_model(
    model_id: UUID,
    request: Request,
    response: Response,
    user: ModelPublisher,
    if_match: IfMatch = None,
) -> ModelRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        if before["status"] != "validating":
            raise ProblemException(
                status=409,
                code="model.not_submitted",
                title="Model is not submitted",
                detail="Validate and submit the draft before publication",
            )
        report = validate_model(connection, model_id)
        if report["status"] != "valid":
            raise ProblemException(
                status=422,
                code="model.validation_failed",
                title="Model validation failed",
                detail="The submitted model no longer passes publication validation",
                extra={"validation_report": report},
            )
        checksum = model_content_checksum(connection, model_id)
        connection.execute(
            text(
                """
                UPDATE infrastructure_model
                SET status = 'published', checksum = :checksum,
                    published_at = clock_timestamp()
                WHERE id = :id
                """
            ),
            {"checksum": checksum, "id": model_id},
        )
        after = _require_model(connection, model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.publish",
            object_type="infrastructure_model",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            after_hash=_hash(dict(after)),
            details={
                "validation_report": report,
                "checksum": checksum,
            },
        )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**after)


@router.post("/{model_id}/archive", response_model=ModelRead)
def archive_model(
    model_id: UUID,
    request: Request,
    response: Response,
    user: ModelPublisher,
    if_match: IfMatch = None,
) -> ModelRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        if before["status"] != "published":
            raise ProblemException(
                status=409,
                code="model.archive_state_invalid",
                title="Published model required",
                detail="Only a published model can be archived",
            )
        connection.execute(
            text(
                """
                UPDATE infrastructure_model
                SET status = 'archived', archived_at = clock_timestamp()
                WHERE id = :id
                """
            ),
            {"id": model_id},
        )
        after = _require_model(connection, model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.archive",
            object_type="infrastructure_model",
            object_id=model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            after_hash=_hash(dict(after)),
            details={"checksum": after["checksum"]},
        )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ModelRead(**after)


@router.post("/{model_id}/versions", response_model=ModelRead, status_code=201)
def create_model_version(
    model_id: UUID,
    payload: ModelVersionCreate,
    request: Request,
    response: Response,
    user: ModelCreator,
    if_match: IfMatch = None,
) -> ModelRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        source = _require_model(connection, model_id, user, lock=True)
        _require_model_read(user, request, source["status"])
        require_if_match(if_match, model_etag(connection, model_id))
        new_model_id, counts = clone_model_version(
            connection,
            source_model_id=model_id,
            user=user,
            name=payload.name,
            description=payload.description,
            description_supplied="description" in payload.model_fields_set,
        )
        created = _require_model(connection, new_model_id, user)
        append_audit(
            connection,
            user=user,
            action="models.version.create",
            object_type="infrastructure_model",
            object_id=new_model_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=_hash(dict(created)),
            details={
                "source_model_id": str(model_id),
                "source_version_no": source["version_no"],
                "copied": counts,
            },
        )
        etag = model_etag(connection, new_model_id)
    set_etag(response, etag)
    return ModelRead(**created)


@router.get("/{model_id}/components", response_model=ComponentPage)
def list_components(
    model_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ComponentPage:
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        total = connection.execute(
            text("SELECT count(*) FROM technical_component WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, model_id, external_key, name, component_type,
                       criticality, capacity, created_at, updated_at
                FROM technical_component
                WHERE model_id = :model_id
                ORDER BY external_key
                LIMIT :limit OFFSET :offset
                """
            ),
            {"model_id": model_id, "limit": limit, "offset": offset},
        ).mappings().all()
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return ComponentPage(
        items=[ComponentRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{model_id}/business-services", response_model=BusinessServicePage)
def list_business_services(
    model_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BusinessServicePage:
    """0.22.0: business services of the model with their component links; same access as the components."""
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        total = connection.execute(
            text("SELECT count(*) FROM business_service WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, model_id, external_key, name, criticality,
                       rto_target_minutes, rpo_target_minutes
                FROM business_service
                WHERE model_id = :model_id
                ORDER BY external_key
                LIMIT :limit OFFSET :offset
                """
            ),
            {"model_id": model_id, "limit": limit, "offset": offset},
        ).mappings().all()
        links: dict[UUID, list[ServiceComponentRead]] = {row["id"]: [] for row in rows}
        if links:
            for link in connection.execute(
                text(
                    """
                    SELECT sc.service_id, sc.component_id, sc.mandatory, sc.weight
                    FROM service_component sc
                    JOIN technical_component tc ON tc.id = sc.component_id
                    WHERE sc.model_id = :model_id AND sc.service_id = ANY(:ids)
                    ORDER BY sc.service_id, tc.external_key
                    """
                ),
                {"model_id": model_id, "ids": list(links)},
            ).mappings():
                links[link["service_id"]].append(
                    ServiceComponentRead(
                        component_id=link["component_id"],
                        mandatory=link["mandatory"],
                        weight=link["weight"],
                    )
                )
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return BusinessServicePage(
        items=[BusinessServiceRead(**row, components=links[row["id"]]) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


_SERVICE_FINANCIALS_SELECT = """
    SELECT bs.id AS service_id, bs.external_key, bs.name, bs.rto_target_minutes,
           f.revenue_loss_per_hour_kzt, f.data_loss_cost_per_hour_kzt,
           f.incident_fixed_cost_kzt, f.rto_breach_penalty_kzt,
           COALESCE(f.is_synthetic, false) AS is_synthetic,
           f.row_version, f.updated_by, f.updated_at
    FROM business_service bs
    LEFT JOIN business_service_financials f ON f.service_id = bs.id
    WHERE bs.model_id = :model_id
"""
_SERVICE_FINANCIAL_FIELDS = (
    "revenue_loss_per_hour_kzt",
    "data_loss_cost_per_hour_kzt",
    "incident_fixed_cost_kzt",
    "rto_breach_penalty_kzt",
)


def _service_financials_read(row) -> BusinessServiceFinancialsRead:
    values = dict(row)
    for field in _SERVICE_FINANCIAL_FIELDS:
        values[field] = format_money(values[field])
    return BusinessServiceFinancialsRead(currency="KZT", **values)


def _service_financials_snapshot(service_id: UUID, model_id: UUID, row) -> dict[str, object]:
    """Row snapshot for the audit hashes (timestamps left out, amounts as 2-digit strings)."""
    snapshot: dict[str, object] = {"service_id": str(service_id), "model_id": str(model_id)}
    for field in _SERVICE_FINANCIAL_FIELDS:
        snapshot[field] = format_money(row[field])
    snapshot["is_synthetic"] = row["is_synthetic"]
    snapshot["row_version"] = row["row_version"]
    return snapshot


@router.get("/{model_id}/business-services/financials", response_model=BusinessServiceFinancialsPage)
def list_business_service_financials(
    model_id: UUID,
    request: Request,
    user: CurrentUser,
) -> BusinessServiceFinancialsPage:
    """0.23.0 (FIN-1.0): financial parameters of every business service of the model (services without a row
    have null amounts and row_version null); same access as the business services."""
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        rows = connection.execute(
            text(_SERVICE_FINANCIALS_SELECT + " ORDER BY bs.external_key"),
            {"model_id": model_id},
        ).mappings().all()
    items = [_service_financials_read(row) for row in rows]
    return BusinessServiceFinancialsPage(items=items, total=len(items))


def _financials_conflict(current_row_version: int | None) -> ProblemException:
    return ProblemException(
        status=409,
        code="financials.version_conflict",
        title="Financial parameters version conflict",
        detail="The financial parameters changed after they were read",
        extra={"current_row_version": current_row_version},
    )


@router.put(
    "/{model_id}/business-services/{service_id}/financials",
    response_model=BusinessServiceFinancialsRead,
)
def put_business_service_financials(
    model_id: UUID,
    service_id: UUID,
    payload: BusinessServiceFinancialsWrite,
    request: Request,
    user: ModelEditor,
) -> BusinessServiceFinancialsRead:
    """0.23.0 (FIN-1.0): create or update the financial parameters of a business service with optimistic
    concurrency (expected_row_version). Allowed for any model status except archived."""
    validate_csrf(request, user)
    amounts = {field: getattr(payload, field) for field in _SERVICE_FINANCIAL_FIELDS}
    with get_engine().begin() as connection:
        model = _require_model(connection, model_id, user, lock=True)
        if model["status"] == "archived":
            raise ProblemException(
                status=409,
                code="financials.model_archived",
                title="Model is archived",
                detail="Financial parameters of an archived model cannot be changed",
            )
        service = connection.execute(
            text("SELECT id FROM business_service WHERE id = :service_id AND model_id = :model_id"),
            {"service_id": service_id, "model_id": model_id},
        ).one_or_none()
        if service is None:
            raise ProblemException(
                status=404,
                code="business_service.not_found",
                title="Business service not found",
                detail="The requested business service was not found in this model",
            )
        current = connection.execute(
            text(
                """
                SELECT revenue_loss_per_hour_kzt, data_loss_cost_per_hour_kzt,
                       incident_fixed_cost_kzt, rto_breach_penalty_kzt, is_synthetic, row_version
                FROM business_service_financials
                WHERE service_id = :service_id FOR UPDATE
                """
            ),
            {"service_id": service_id},
        ).mappings().one_or_none()
        params = {
            "service_id": service_id,
            "model_id": model_id,
            "organization_id": user.organization_id,
            "user_id": user.id,
            "is_synthetic": payload.is_synthetic,
            **amounts,
        }
        if current is None:
            if payload.expected_row_version is not None:
                raise _financials_conflict(None)
            connection.execute(
                text(
                    """
                    INSERT INTO business_service_financials (
                        service_id, model_id, organization_id,
                        revenue_loss_per_hour_kzt, data_loss_cost_per_hour_kzt,
                        incident_fixed_cost_kzt, rto_breach_penalty_kzt,
                        is_synthetic, row_version, updated_by
                    ) VALUES (
                        :service_id, :model_id, :organization_id,
                        :revenue_loss_per_hour_kzt, :data_loss_cost_per_hour_kzt,
                        :incident_fixed_cost_kzt, :rto_breach_penalty_kzt,
                        :is_synthetic, 1, :user_id
                    )
                    """
                ),
                params,
            )
            before_hash = None
        else:
            if payload.expected_row_version != current["row_version"]:
                raise _financials_conflict(current["row_version"])
            connection.execute(
                text(
                    """
                    UPDATE business_service_financials SET
                        revenue_loss_per_hour_kzt = :revenue_loss_per_hour_kzt,
                        data_loss_cost_per_hour_kzt = :data_loss_cost_per_hour_kzt,
                        incident_fixed_cost_kzt = :incident_fixed_cost_kzt,
                        rto_breach_penalty_kzt = :rto_breach_penalty_kzt,
                        is_synthetic = :is_synthetic,
                        row_version = row_version + 1,
                        updated_by = :user_id
                    WHERE service_id = :service_id
                    """
                ),
                params,
            )
            before_hash = canonical_hash(_service_financials_snapshot(service_id, model_id, current))
        row = connection.execute(
            text(_SERVICE_FINANCIALS_SELECT + " AND bs.id = :service_id"),
            {"model_id": model_id, "service_id": service_id},
        ).mappings().one()
        append_audit(
            connection,
            user=user,
            action="business_service_financials.update",
            object_type="business_service_financials",
            object_id=service_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=before_hash,
            after_hash=canonical_hash(_service_financials_snapshot(service_id, model_id, row)),
            details={"model_id": str(model_id), "row_version": row["row_version"], "created": current is None},
        )
    return _service_financials_read(row)


@router.post("/{model_id}/components", response_model=ComponentRead, status_code=201)
def create_component(
    model_id: UUID,
    payload: ComponentCreate,
    request: Request,
    response: Response,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> ComponentRead:
    validate_csrf(request, user)
    component_id = uuid4()
    try:
        with get_engine().begin() as connection:
            model = _require_model(connection, model_id, user, lock=True)
            require_if_match(if_match, model_etag(connection, model_id))
            _require_draft(model)
            count = connection.execute(
                text("SELECT count(*) FROM technical_component WHERE model_id = :model_id"),
                {"model_id": model_id},
            ).scalar_one()
            if count >= get_settings().max_components:
                raise ProblemException(
                    status=422,
                    code="model.component_limit",
                    title="Component limit reached",
                    detail="The preliminary MVP component limit is 2000 per model",
                )
            connection.execute(
                text(
                    """
                    INSERT INTO technical_component (
                        id, model_id, external_key, name,
                        component_type, criticality, capacity
                    ) VALUES (
                        :id, :model_id, :external_key, :name,
                        :component_type, :criticality, :capacity
                    )
                    """
                ),
                {"id": component_id, "model_id": model_id, **payload.model_dump()},
            )
            row = connection.execute(
                text("SELECT * FROM technical_component WHERE id = :id"),
                {"id": component_id},
            ).mappings().one()
            append_audit(
                connection,
                user=user,
                action="components.create",
                object_type="technical_component",
                object_id=component_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=_hash(dict(row)),
                details={"model_id": str(model_id)},
            )
            etag = model_etag(connection, model_id)
    except IntegrityError as exc:
        _translate_integrity_error(
            exc,
            code="component.duplicate",
            detail="The component external_key already exists in this model",
        )
    set_etag(response, etag)
    return ComponentRead(**row)


@router.get("/{model_id}/components/{component_id}", response_model=ComponentRead)
def get_component(
    model_id: UUID,
    component_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
) -> ComponentRead:
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        row = connection.execute(
            text(
                "SELECT * FROM technical_component "
                "WHERE id = :id AND model_id = :model_id"
            ),
            {"id": component_id, "model_id": model_id},
        ).mappings().one_or_none()
        etag = model_etag(connection, model_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="component.not_found",
            title="Component not found",
            detail="The requested technical component was not found",
        )
    set_etag(response, etag)
    return ComponentRead(**row)


class ComponentProvenanceRead(StrictModel):
    source_type: Literal["manual", "csv", "json", "synthetic", "document", "derived"]
    source_ref: str | None
    observed_at: datetime
    confidence: Decimal
    verification_status: Literal["unverified", "reviewed", "approved", "rejected"]
    verified_by_role: Literal["Admin", "Modeler", "Analyst", "Viewer"] | None
    field_name: str | None
    note: str | None
    source_dataset_version_id: UUID | None = Field(
        description="0.20.0: the external dataset version the record came from (parsed from source_ref), if any")
    source_sha256: str | None = Field(description="0.20.0: sha256 of that dataset file, if any")


class ComponentProvenancePage(StrictModel):
    items: list[ComponentProvenanceRead]


_DATASET_REF = re.compile(r"^external-dataset-version:([0-9a-f-]{36});sha256:([0-9a-f]{64})$")


@router.get("/{model_id}/components/{component_id}/provenance", response_model=ComponentProvenancePage)
def get_component_provenance(
    model_id: UUID,
    component_id: UUID,
    request: Request,
    user: CurrentUser,
) -> ComponentProvenancePage:
    """Where a component's data came from (0.20.0, issue #83): e.g. an external dataset version
    approved for infrastructure_model and the sha256 of its file."""
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        exists = connection.execute(
            text("SELECT 1 FROM technical_component WHERE id = :id AND model_id = :model_id"),
            {"id": component_id, "model_id": model_id},
        ).one_or_none()
        if exists is None:
            raise ProblemException(
                status=404,
                code="component.not_found",
                title="Component not found",
                detail="The requested technical component was not found",
            )
        rows = connection.execute(
            text(
                """
                SELECT dp.source_type::text AS source_type, dp.source_ref, dp.observed_at, dp.confidence,
                       dp.verification_status::text AS verification_status,
                       dp.verified_by_role::text AS verified_by_role, cp.field_name, dp.note
                  FROM component_provenance cp
                  JOIN data_provenance dp ON dp.id = cp.provenance_id AND dp.model_id = cp.model_id
                 WHERE cp.component_id = :id AND cp.model_id = :model_id
                 ORDER BY dp.observed_at, dp.id
                """
            ),
            {"id": component_id, "model_id": model_id},
        ).mappings().all()
    items = []
    for row in rows:
        match = _DATASET_REF.fullmatch(row["source_ref"] or "")
        items.append(ComponentProvenanceRead(
            **row,
            source_dataset_version_id=UUID(match.group(1)) if match else None,
            source_sha256=match.group(2) if match else None,
        ))
    return ComponentProvenancePage(items=items)


@router.patch("/{model_id}/components/{component_id}", response_model=ComponentRead)
def update_component(
    model_id: UUID,
    component_id: UUID,
    payload: ComponentUpdate,
    request: Request,
    response: Response,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> ComponentRead:
    validate_csrf(request, user)
    changes = payload.model_dump(exclude_unset=True)
    try:
        with get_engine().begin() as connection:
            model = _require_model(connection, model_id, user, lock=True)
            require_if_match(if_match, model_etag(connection, model_id))
            _require_draft(model)
            before = connection.execute(
                text(
                    "SELECT * FROM technical_component "
                    "WHERE id = :id AND model_id = :model_id FOR UPDATE"
                ),
                {"id": component_id, "model_id": model_id},
            ).mappings().one_or_none()
            if before is None:
                raise ProblemException(
                    status=404,
                    code="component.not_found",
                    title="Component not found",
                    detail="The requested technical component was not found",
                )
            assignments = ", ".join(f"{field} = :{field}" for field in changes)
            connection.execute(
                text(f"UPDATE technical_component SET {assignments} WHERE id = :id"),
                {**changes, "id": component_id},
            )
            after = connection.execute(
                text("SELECT * FROM technical_component WHERE id = :id"),
                {"id": component_id},
            ).mappings().one()
            append_audit(
                connection,
                user=user,
                action="components.update",
                object_type="technical_component",
                object_id=component_id,
                result="success",
                correlation_id=request.state.correlation_id,
                before_hash=_hash(dict(before)),
                after_hash=_hash(dict(after)),
                details={"model_id": str(model_id), "changed_fields": sorted(changes)},
            )
            etag = model_etag(connection, model_id)
    except IntegrityError as exc:
        _translate_integrity_error(
            exc,
            code="component.duplicate",
            detail="The component external_key already exists in this model",
        )
    set_etag(response, etag)
    return ComponentRead(**after)


@router.delete("/{model_id}/components/{component_id}", status_code=204)
def delete_component(
    model_id: UUID,
    component_id: UUID,
    request: Request,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> Response:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        model = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        _require_draft(model)
        before = connection.execute(
            text(
                "SELECT * FROM technical_component "
                "WHERE id = :id AND model_id = :model_id FOR UPDATE"
            ),
            {"id": component_id, "model_id": model_id},
        ).mappings().one_or_none()
        if before is None:
            raise ProblemException(
                status=404,
                code="component.not_found",
                title="Component not found",
                detail="The requested technical component was not found",
            )
        references = connection.execute(
            text(
                "SELECT count(*) FROM dependency WHERE model_id = :model_id "
                "AND (provider_id = :id OR dependent_id = :id)"
            ),
            {"model_id": model_id, "id": component_id},
        ).scalar_one()
        if references:
            raise ProblemException(
                status=409,
                code="component.in_use",
                title="Component is referenced",
                detail="Delete dependent graph edges before deleting this component",
            )
        connection.execute(
            text("DELETE FROM technical_component WHERE id = :id"),
            {"id": component_id},
        )
        append_audit(
            connection,
            user=user,
            action="components.delete",
            object_type="technical_component",
            object_id=component_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            details={"model_id": str(model_id)},
        )
        etag = model_etag(connection, model_id)
    return Response(status_code=204, headers={"ETag": etag})


@router.get("/{model_id}/dependencies", response_model=DependencyPage)
def list_dependencies(
    model_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DependencyPage:
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        total = connection.execute(
            text("SELECT count(*) FROM dependency WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, model_id, provider_id, dependent_id,
                       dependency_type, weight, propagation_probability,
                       delay_steps, created_at, updated_at
                FROM dependency
                WHERE model_id = :model_id
                ORDER BY provider_id, dependent_id, dependency_type
                LIMIT :limit OFFSET :offset
                """
            ),
            {"model_id": model_id, "limit": limit, "offset": offset},
        ).mappings().all()
        etag = model_etag(connection, model_id)
    set_etag(response, etag)
    return DependencyPage(
        items=[DependencyRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/{model_id}/dependencies", response_model=DependencyRead, status_code=201)
def create_dependency(
    model_id: UUID,
    payload: DependencyCreate,
    request: Request,
    response: Response,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> DependencyRead:
    validate_csrf(request, user)
    dependency_id = uuid4()
    try:
        with get_engine().begin() as connection:
            model = _require_model(connection, model_id, user, lock=True)
            require_if_match(if_match, model_etag(connection, model_id))
            _require_draft(model)
            count = connection.execute(
                text("SELECT count(*) FROM dependency WHERE model_id = :model_id"),
                {"model_id": model_id},
            ).scalar_one()
            if count >= get_settings().max_dependencies:
                raise ProblemException(
                    status=422,
                    code="model.dependency_limit",
                    title="Dependency limit reached",
                    detail="The preliminary MVP dependency limit is 10000 per model",
                )
            if not _component_exists(connection, model_id, payload.provider_id) or not _component_exists(
                connection, model_id, payload.dependent_id
            ):
                raise ProblemException(
                    status=422,
                    code="reference.not_found",
                    title="Component reference not found",
                    detail="provider_id and dependent_id must reference components in the same model",
                )
            proposed = _graph_edges(connection, model_id) + [
                GraphEdge(
                    id=dependency_id,
                    provider_id=payload.provider_id,
                    dependent_id=payload.dependent_id,
                )
            ]
            report = validate_dag(proposed)
            if report["status"] != "valid":
                _raise_graph_invalid(report)
            connection.execute(
                text(
                    """
                    INSERT INTO dependency (
                        id, model_id, provider_id, dependent_id,
                        dependency_type, weight,
                        propagation_probability, delay_steps
                    ) VALUES (
                        :id, :model_id, :provider_id, :dependent_id,
                        :dependency_type, :weight,
                        :propagation_probability, :delay_steps
                    )
                    """
                ),
                {"id": dependency_id, "model_id": model_id, **payload.model_dump()},
            )
            row = connection.execute(
                text("SELECT * FROM dependency WHERE id = :id"),
                {"id": dependency_id},
            ).mappings().one()
            append_audit(
                connection,
                user=user,
                action="dependencies.create",
                object_type="dependency",
                object_id=dependency_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=_hash(dict(row)),
                details={"model_id": str(model_id), "validation_status": "valid"},
            )
            etag = model_etag(connection, model_id)
    except IntegrityError as exc:
        _translate_integrity_error(
            exc,
            code="dependency.duplicate",
            detail="The dependency already exists in this model",
        )
    set_etag(response, etag)
    return DependencyRead(**row)


@router.get("/{model_id}/dependencies/{dependency_id}", response_model=DependencyRead)
def get_dependency(
    model_id: UUID,
    dependency_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUser,
) -> DependencyRead:
    with get_engine().connect() as connection:
        model = _require_model(connection, model_id, user)
        _require_content_read(user, request, model["status"])
        row = connection.execute(
            text(
                "SELECT * FROM dependency "
                "WHERE id = :id AND model_id = :model_id"
            ),
            {"id": dependency_id, "model_id": model_id},
        ).mappings().one_or_none()
        etag = model_etag(connection, model_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="dependency.not_found",
            title="Dependency not found",
            detail="The requested dependency was not found",
        )
    set_etag(response, etag)
    return DependencyRead(**row)


@router.patch("/{model_id}/dependencies/{dependency_id}", response_model=DependencyRead)
def update_dependency(
    model_id: UUID,
    dependency_id: UUID,
    payload: DependencyUpdate,
    request: Request,
    response: Response,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> DependencyRead:
    validate_csrf(request, user)
    changes = payload.model_dump(exclude_unset=True)
    try:
        with get_engine().begin() as connection:
            model = _require_model(connection, model_id, user, lock=True)
            require_if_match(if_match, model_etag(connection, model_id))
            _require_draft(model)
            before = connection.execute(
                text(
                    "SELECT * FROM dependency "
                    "WHERE id = :id AND model_id = :model_id FOR UPDATE"
                ),
                {"id": dependency_id, "model_id": model_id},
            ).mappings().one_or_none()
            if before is None:
                raise ProblemException(
                    status=404,
                    code="dependency.not_found",
                    title="Dependency not found",
                    detail="The requested dependency was not found",
                )
            provider_id = changes.get("provider_id", before["provider_id"])
            dependent_id = changes.get("dependent_id", before["dependent_id"])
            if not _component_exists(connection, model_id, provider_id) or not _component_exists(
                connection, model_id, dependent_id
            ):
                raise ProblemException(
                    status=422,
                    code="reference.not_found",
                    title="Component reference not found",
                    detail="provider_id and dependent_id must reference components in the same model",
                )
            proposed = [
                edge
                for edge in _graph_edges(connection, model_id)
                if edge.id != dependency_id
            ] + [
                GraphEdge(
                    id=dependency_id,
                    provider_id=provider_id,
                    dependent_id=dependent_id,
                )
            ]
            report = validate_dag(proposed)
            if report["status"] != "valid":
                _raise_graph_invalid(report)
            assignments = ", ".join(f"{field} = :{field}" for field in changes)
            connection.execute(
                text(f"UPDATE dependency SET {assignments} WHERE id = :id"),
                {**changes, "id": dependency_id},
            )
            after = connection.execute(
                text("SELECT * FROM dependency WHERE id = :id"),
                {"id": dependency_id},
            ).mappings().one()
            append_audit(
                connection,
                user=user,
                action="dependencies.update",
                object_type="dependency",
                object_id=dependency_id,
                result="success",
                correlation_id=request.state.correlation_id,
                before_hash=_hash(dict(before)),
                after_hash=_hash(dict(after)),
                details={
                    "model_id": str(model_id),
                    "changed_fields": sorted(changes),
                    "validation_status": "valid",
                },
            )
            etag = model_etag(connection, model_id)
    except IntegrityError as exc:
        _translate_integrity_error(
            exc,
            code="dependency.duplicate",
            detail="The dependency already exists in this model",
        )
    set_etag(response, etag)
    return DependencyRead(**after)


@router.delete("/{model_id}/dependencies/{dependency_id}", status_code=204)
def delete_dependency(
    model_id: UUID,
    dependency_id: UUID,
    request: Request,
    user: InfrastructureEditor,
    if_match: IfMatch = None,
) -> Response:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        model = _require_model(connection, model_id, user, lock=True)
        require_if_match(if_match, model_etag(connection, model_id))
        _require_draft(model)
        before = connection.execute(
            text(
                "SELECT * FROM dependency "
                "WHERE id = :id AND model_id = :model_id FOR UPDATE"
            ),
            {"id": dependency_id, "model_id": model_id},
        ).mappings().one_or_none()
        if before is None:
            raise ProblemException(
                status=404,
                code="dependency.not_found",
                title="Dependency not found",
                detail="The requested dependency was not found",
            )
        connection.execute(
            text("DELETE FROM dependency WHERE id = :id"),
            {"id": dependency_id},
        )
        append_audit(
            connection,
            user=user,
            action="dependencies.delete",
            object_type="dependency",
            object_id=dependency_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=_hash(dict(before)),
            details={"model_id": str(model_id)},
        )
        etag = model_etag(connection, model_id)
    return Response(status_code=204, headers={"ETag": etag})
