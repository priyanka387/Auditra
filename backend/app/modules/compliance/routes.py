"""REST endpoints for RF-05 compliance frameworks & requirements (plan §31-§35).

Five routers mirroring ``risk_treatment/routes.py``: single-tenant service
factories bound to ``settings.default_tenant_id``, query filters built
through pydantic (``extra="forbid"`` → unknown parameters and bad sort
fields surface as 400 domain errors), and response builders that attach
the derived fields — ``current_version`` and requirement counts on every
framework row, embedded ``versions`` with per-version counts on framework
detail only, and context labels on requirement detail only (Ruling 11 /
§34). ``/overview`` lives on its own router so it never shadows a
``/{id}`` route (Ruling 14).
"""

from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.modules.compliance import repository
from app.modules.compliance.enums import (
    ComplianceFrameworkStatus,
    ComplianceFrameworkType,
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
    ComplianceRequirementStatus,
)
from app.modules.compliance.errors import InvalidComplianceQueryError
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkFilter,
    ComplianceFrameworkListResponse,
    ComplianceFrameworkResponse,
    ComplianceFrameworkUpdate,
    ComplianceFrameworkVersionCreate,
    ComplianceFrameworkVersionFilter,
    ComplianceFrameworkVersionListResponse,
    ComplianceFrameworkVersionResponse,
    ComplianceFrameworkVersionSummary,
    ComplianceFrameworkVersionUpdate,
    ComplianceOverviewResponse,
    ComplianceRequirementApplicabilityUpdate,
    ComplianceRequirementCreate,
    ComplianceRequirementFilter,
    ComplianceRequirementListResponse,
    ComplianceRequirementResponse,
    ComplianceRequirementSectionCreate,
    ComplianceRequirementSectionFilter,
    ComplianceRequirementSectionListResponse,
    ComplianceRequirementSectionResponse,
    ComplianceRequirementSectionUpdate,
    ComplianceRequirementUpdate,
)
from app.modules.compliance.service import (
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

frameworks_router = APIRouter(prefix="/api/v1/compliance/frameworks")
versions_router = APIRouter(prefix="/api/v1/compliance/framework-versions")
sections_router = APIRouter(prefix="/api/v1/compliance/sections")
requirements_router = APIRouter(prefix="/api/v1/compliance/requirements")
compliance_router = APIRouter(prefix="/api/v1/compliance")

# query keys each list endpoint understands; anything else is a client
# mistake (filters are extra="forbid"), not something to silently ignore
FRAMEWORK_QUERY_KEYS = {
    "page",
    "page_size",
    "framework_type",
    "status",
    "publisher",
    "search",
    "sort_by",
    "sort_order",
}
VERSION_QUERY_KEYS = {"page", "page_size", "status", "sort_by", "sort_order"}
SECTION_QUERY_KEYS = {"page", "page_size", "parent_section_id"}
REQUIREMENT_QUERY_KEYS = {
    "page",
    "page_size",
    "section_id",
    "status",
    "applicability",
    "priority",
    "code",
    "search",
    "sort_by",
    "sort_order",
}


def _service(request: Request, db: Session) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db, settings.default_tenant_id, request_id=request.state.request_id, actor=None
    )


def _requirement_service(request: Request, db: Session) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db, settings.default_tenant_id, request_id=request.state.request_id, actor=None
    )


def _reject_unknown_query(request: Request, allowed: set[str], error_cls) -> None:
    unknown = sorted(set(request.query_params) - allowed)
    if unknown:
        raise error_cls(f"unsupported query parameter '{unknown[0]}'")


def _build_frameworks(**kwargs) -> ComplianceFrameworkFilter:
    try:
        return ComplianceFrameworkFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_versions(**kwargs) -> ComplianceFrameworkVersionFilter:
    try:
        return ComplianceFrameworkVersionFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_sections(**kwargs) -> ComplianceRequirementSectionFilter:
    try:
        return ComplianceRequirementSectionFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_requirements(**kwargs) -> ComplianceRequirementFilter:
    try:
        return ComplianceRequirementFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _zero_counts() -> dict[str, int]:
    return {
        "total": 0,
        "applicable": 0,
        "under_review": 0,
        "not_applicable": 0,
        "retired": 0,
    }


def _framework_response(
    framework,
    db: Session | None = None,
    *,
    detail: bool = False,
    counts: dict[str, int] | None = None,
    versions: list | None = None,
) -> ComplianceFrameworkResponse:
    """Framework response with derived counters; ``detail`` embeds the
    version summaries with their per-version requirement counts."""
    response = ComplianceFrameworkResponse.model_validate(framework, from_attributes=True)

    if counts is None:
        if db is None:
            counts = _zero_counts()
        else:
            counts = repository.framework_requirement_counts(
                db, settings.default_tenant_id, [framework.id]
            ).get(framework.id, _zero_counts())

    if versions is None:
        if db is None:
            versions = []
        else:
            versions = repository.framework_versions_for(
                db, settings.default_tenant_id, [framework.id]
            ).get(framework.id, [])

    current = repository.select_current_version(versions)
    update: dict = {
        "current_version": current.version if current is not None else None,
        "requirement_count": counts["total"],
        "applicable_count": counts["applicable"],
        "under_review_count": counts["under_review"],
        "not_applicable_count": counts["not_applicable"],
        "retired_count": counts["retired"],
    }
    if detail and versions:
        version_counts = repository.version_requirement_counts(
            db, settings.default_tenant_id, [version.id for version in versions]
        )
        update["versions"] = [
            ComplianceFrameworkVersionSummary(
                id=version.id,
                version=version.version,
                effective_date=version.effective_date,
                status=version.status,
                requirement_count=version_counts.get(version.id, 0),
            )
            for version in versions
        ]
    return response.model_copy(update=update)


def _version_response(
    version,
    db: Session | None = None,
    *,
    requirement_count: int | None = None,
) -> ComplianceFrameworkVersionResponse:
    response = ComplianceFrameworkVersionResponse.model_validate(version, from_attributes=True)
    if requirement_count is None:
        if db is None:
            requirement_count = 0
        else:
            requirement_count = repository.version_requirement_counts(
                db, settings.default_tenant_id, [version.id]
            ).get(version.id, 0)
    return response.model_copy(update={"requirement_count": requirement_count})


def _section_response(section) -> ComplianceRequirementSectionResponse:
    return ComplianceRequirementSectionResponse.model_validate(section, from_attributes=True)


def _requirement_response(
    requirement,
    db: Session | None = None,
    *,
    detail: bool = False,
) -> ComplianceRequirementResponse:
    """Requirement response; ``detail`` resolves the framework/version and
    section labels (spec §34). List rows and write responses carry none."""
    response = ComplianceRequirementResponse.model_validate(
        requirement, from_attributes=True
    )
    if not detail or db is None:
        return response

    update: dict = {}
    version = repository.get_version(
        db, settings.default_tenant_id, requirement.framework_version_id
    )
    if version is not None:
        update["framework_version"] = version.version
        framework = repository.get_framework(db, settings.default_tenant_id, version.framework_id)
        if framework is not None:
            update["framework_name"] = framework.name
            update["framework_code"] = framework.code
    if requirement.section_id is not None:
        section = repository.get_section(db, settings.default_tenant_id, requirement.section_id)
        if section is not None:
            update["section_code"] = section.code
            update["section_name"] = section.name
    return response.model_copy(update=update)


# --- frameworks ---------------------------------------------------------------


@frameworks_router.get("", response_model=ComplianceFrameworkListResponse)
def list_frameworks(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    framework_type: ComplianceFrameworkType | None = None,
    status: ComplianceFrameworkStatus | None = None,
    publisher: Annotated[str | None, Query(max_length=255)] = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceFrameworkListResponse:
    _reject_unknown_query(request, FRAMEWORK_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_frameworks(
        page=page,
        page_size=page_size,
        framework_type=framework_type,
        status=status,
        publisher=publisher,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _service(request, db).list(filters)
    # One GROUP BY for counts and one query for versions per page (Ruling 11).
    counts = repository.framework_requirement_counts(
        db, settings.default_tenant_id, [framework.id for framework in items]
    )
    versions = repository.framework_versions_for(
        db, settings.default_tenant_id, [framework.id for framework in items]
    )
    return ComplianceFrameworkListResponse(
        items=[
            _framework_response(
                framework,
                counts=counts.get(framework.id, _zero_counts()),
                versions=versions.get(framework.id, []),
            )
            for framework in items
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@frameworks_router.post("", status_code=201, response_model=ComplianceFrameworkResponse)
def create_framework(
    payload: ComplianceFrameworkCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkResponse:
    return _framework_response(_service(request, db).create(payload))


@frameworks_router.get("/{framework_id}", response_model=ComplianceFrameworkResponse)
def get_framework(
    framework_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkResponse:
    framework = _service(request, db).get(framework_id)
    return _framework_response(framework, db, detail=True)


@frameworks_router.patch("/{framework_id}", response_model=ComplianceFrameworkResponse)
def update_framework(
    framework_id: UUID,
    payload: ComplianceFrameworkUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkResponse:
    return _framework_response(_service(request, db).update(framework_id, payload), db)


@frameworks_router.post("/{framework_id}/activate", response_model=ComplianceFrameworkResponse)
def activate_framework(
    framework_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkResponse:
    return _framework_response(_service(request, db).activate(framework_id), db)


@frameworks_router.post("/{framework_id}/archive", response_model=ComplianceFrameworkResponse)
def archive_framework(
    framework_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkResponse:
    return _framework_response(_service(request, db).archive(framework_id), db)


@frameworks_router.get(
    "/{framework_id}/versions", response_model=ComplianceFrameworkVersionListResponse
)
def list_framework_versions(
    framework_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    status: ComplianceFrameworkVersionStatus | None = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceFrameworkVersionListResponse:
    _reject_unknown_query(request, VERSION_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_versions(
        page=page,
        page_size=page_size,
        status=status,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _service(request, db).list_versions(framework_id, filters)
    counts = repository.version_requirement_counts(
        db, settings.default_tenant_id, [version.id for version in items]
    )
    return ComplianceFrameworkVersionListResponse(
        items=[
            _version_response(version, requirement_count=counts.get(version.id, 0))
            for version in items
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@frameworks_router.post(
    "/{framework_id}/versions",
    status_code=201,
    response_model=ComplianceFrameworkVersionResponse,
)
def create_framework_version(
    framework_id: UUID,
    payload: ComplianceFrameworkVersionCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkVersionResponse:
    return _version_response(_service(request, db).create_version(framework_id, payload))


# --- framework versions -------------------------------------------------------


@versions_router.get("/{version_id}", response_model=ComplianceFrameworkVersionResponse)
def get_version(
    version_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkVersionResponse:
    return _version_response(_service(request, db).get_version(version_id), db)


@versions_router.patch("/{version_id}", response_model=ComplianceFrameworkVersionResponse)
def update_version(
    version_id: UUID,
    payload: ComplianceFrameworkVersionUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkVersionResponse:
    return _version_response(_service(request, db).update_version(version_id, payload), db)


@versions_router.post("/{version_id}/activate", response_model=ComplianceFrameworkVersionResponse)
def activate_version(
    version_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkVersionResponse:
    return _version_response(_service(request, db).activate_version(version_id), db)


@versions_router.post("/{version_id}/retire", response_model=ComplianceFrameworkVersionResponse)
def retire_version(
    version_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceFrameworkVersionResponse:
    return _version_response(_service(request, db).retire_version(version_id), db)


@versions_router.get(
    "/{version_id}/sections", response_model=ComplianceRequirementSectionListResponse
)
def list_sections(
    version_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    parent_section_id: UUID | None = None,
) -> ComplianceRequirementSectionListResponse:
    _reject_unknown_query(request, SECTION_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_sections(
        page=page,
        page_size=page_size,
        parent_section_id=parent_section_id,
    )
    items, total = _requirement_service(request, db).list_sections(version_id, filters)
    return ComplianceRequirementSectionListResponse(
        items=[_section_response(section) for section in items],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@versions_router.post(
    "/{version_id}/sections",
    status_code=201,
    response_model=ComplianceRequirementSectionResponse,
)
def create_section(
    version_id: UUID,
    payload: ComplianceRequirementSectionCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementSectionResponse:
    return _section_response(
        _requirement_service(request, db).create_section(version_id, payload)
    )


@versions_router.get(
    "/{version_id}/requirements", response_model=ComplianceRequirementListResponse
)
def list_requirements(
    version_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    section_id: UUID | None = None,
    status: ComplianceRequirementStatus | None = None,
    applicability: ComplianceRequirementApplicability | None = None,
    priority: ComplianceRequirementPriority | None = None,
    code: Annotated[str | None, Query(max_length=64)] = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    sort_by: str = "code",
    sort_order: str = "asc",
) -> ComplianceRequirementListResponse:
    _reject_unknown_query(request, REQUIREMENT_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_requirements(
        page=page,
        page_size=page_size,
        section_id=section_id,
        status=status,
        applicability=applicability,
        priority=priority,
        code=code,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _requirement_service(request, db).list_requirements(version_id, filters)
    return ComplianceRequirementListResponse(
        items=[_requirement_response(requirement) for requirement in items],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@versions_router.post(
    "/{version_id}/requirements",
    status_code=201,
    response_model=ComplianceRequirementResponse,
)
def create_requirement(
    version_id: UUID,
    payload: ComplianceRequirementCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    return _requirement_response(
        _requirement_service(request, db).create_requirement(version_id, payload)
    )


# --- requirement sections -----------------------------------------------------


@sections_router.get("/{section_id}", response_model=ComplianceRequirementSectionResponse)
def get_section(
    section_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementSectionResponse:
    return _section_response(_requirement_service(request, db).get_section(section_id))


@sections_router.patch("/{section_id}", response_model=ComplianceRequirementSectionResponse)
def update_section(
    section_id: UUID,
    payload: ComplianceRequirementSectionUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementSectionResponse:
    return _section_response(
        _requirement_service(request, db).update_section(section_id, payload)
    )


@sections_router.delete("/{section_id}", status_code=204)
def delete_section(
    section_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _requirement_service(request, db).delete_section(section_id)
    return Response(status_code=204)


# --- requirements -------------------------------------------------------------


@requirements_router.get("/{requirement_id}", response_model=ComplianceRequirementResponse)
def get_requirement(
    requirement_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    requirement = _requirement_service(request, db).get_requirement(requirement_id)
    return _requirement_response(requirement, db, detail=True)


@requirements_router.patch("/{requirement_id}", response_model=ComplianceRequirementResponse)
def update_requirement(
    requirement_id: UUID,
    payload: ComplianceRequirementUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    return _requirement_response(
        _requirement_service(request, db).update_requirement(requirement_id, payload)
    )


@requirements_router.post(
    "/{requirement_id}/activate", response_model=ComplianceRequirementResponse
)
def activate_requirement(
    requirement_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    return _requirement_response(
        _requirement_service(request, db).activate_requirement(requirement_id)
    )


@requirements_router.post(
    "/{requirement_id}/retire", response_model=ComplianceRequirementResponse
)
def retire_requirement(
    requirement_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    return _requirement_response(
        _requirement_service(request, db).retire_requirement(requirement_id)
    )


@requirements_router.post(
    "/{requirement_id}/applicability", response_model=ComplianceRequirementResponse
)
def set_requirement_applicability(
    requirement_id: UUID,
    payload: ComplianceRequirementApplicabilityUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceRequirementResponse:
    return _requirement_response(
        _requirement_service(request, db).set_applicability(requirement_id, payload)
    )


# --- overview -----------------------------------------------------------------


@compliance_router.get("/overview", response_model=ComplianceOverviewResponse)
def get_compliance_overview(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceOverviewResponse:
    return _service(request, db).get_overview()
