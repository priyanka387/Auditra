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
from app.modules.compliance.errors import InvalidComplianceQueryError
from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCategoryFilter,
    ComplianceControlCategoryListResponse,
    ComplianceControlCategoryResponse,
    ComplianceControlCategoryUpdate,
    ComplianceControlCreate,
    ComplianceControlFilter,
    ComplianceControlListResponse,
    ComplianceControlRequirementMappingCreate,
    ComplianceControlRequirementMappingFilter,
    ComplianceControlRequirementMappingListResponse,
    ComplianceControlRequirementMappingResponse,
    ComplianceControlRequirementMappingUpdate,
    ComplianceControlResponse,
    ComplianceControlUpdate,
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
    ComplianceRequirementControlFilter,
    ComplianceRequirementCoverageFilter,
    ComplianceRequirementCoverageItem,
    ComplianceRequirementCoverageListResponse,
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
    ComplianceControlMappingService,
    ComplianceControlService,
    ComplianceFrameworkService,
    ComplianceRequirementService,
    rollup_requirement_coverage,
)

frameworks_router = APIRouter(prefix="/api/v1/compliance/frameworks")
versions_router = APIRouter(prefix="/api/v1/compliance/framework-versions")
sections_router = APIRouter(prefix="/api/v1/compliance/sections")
requirements_router = APIRouter(prefix="/api/v1/compliance/requirements")
controls_router = APIRouter(prefix="/api/v1/compliance/controls")
control_categories_router = APIRouter(prefix="/api/v1/compliance/control-categories")
control_mappings_router = APIRouter(prefix="/api/v1/compliance/control-mappings")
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
CONTROL_QUERY_KEYS = {
    "page",
    "page_size",
    "category_id",
    "status",
    "control_type",
    "implementation_type",
    "owner",
    "frequency",
    "framework_id",
    "search",
    "sort_by",
    "sort_order",
}
CONTROL_CATEGORY_QUERY_KEYS = {"page", "page_size", "sort_by", "sort_order"}
CONTROL_REQUIREMENT_QUERY_KEYS = {
    "page",
    "page_size",
    "framework_id",
    "framework_version_id",
    "mapping_type",
    "coverage",
    "sort_by",
    "sort_order",
}
REQUIREMENT_CONTROL_QUERY_KEYS = {
    "page",
    "page_size",
    "mapping_type",
    "coverage",
    "sort_by",
    "sort_order",
}
COVERAGE_QUERY_KEYS = {
    "page",
    "page_size",
    "framework_id",
    "framework_version_id",
    "coverage",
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


def _control_service(request: Request, db: Session) -> ComplianceControlService:
    return ComplianceControlService(
        db, settings.default_tenant_id, request_id=request.state.request_id, actor=None
    )


def _mapping_service(request: Request, db: Session) -> ComplianceControlMappingService:
    return ComplianceControlMappingService(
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


def _build_controls(**kwargs) -> ComplianceControlFilter:
    try:
        return ComplianceControlFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_control_categories(**kwargs) -> ComplianceControlCategoryFilter:
    try:
        return ComplianceControlCategoryFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_control_requirement_mappings(
    **kwargs,
) -> ComplianceControlRequirementMappingFilter:
    try:
        return ComplianceControlRequirementMappingFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_requirement_controls(**kwargs) -> ComplianceRequirementControlFilter:
    try:
        return ComplianceRequirementControlFilter(**kwargs)
    except ValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid query") if exc.errors() else "invalid query"
        raise InvalidComplianceQueryError(message) from None


def _build_requirement_coverage(**kwargs) -> ComplianceRequirementCoverageFilter:
    try:
        return ComplianceRequirementCoverageFilter(**kwargs)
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
    if detail and db is not None:
        # RF-06 (Ruling 16): §26 mapped/unmapped counts, detail only —
        # scoped to active versions like the requirement counts above.
        mapping_counts = repository.framework_mapping_counts(
            db, settings.default_tenant_id, [framework.id]
        ).get(framework.id, {"mapped": 0, "unmapped": 0})
        update["mapped_requirement_count"] = mapping_counts["mapped"]
        update["unmapped_requirement_count"] = mapping_counts["unmapped"]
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


def _apply_requirement_coverage(db: Session, responses: list) -> None:
    """Attach the six §25 coverage fields to requirement responses.

    One GROUP BY for the whole page (Ruling 16) — never one query per
    requirement — then the Ruling 12 rollup per row.
    """
    if not responses:
        return
    counts = repository.requirement_mapping_counts(
        db, settings.default_tenant_id, [response.id for response in responses]
    )
    for response in responses:
        entry = counts.get(
            response.id,
            {"total": 0, "primary": 0, "supporting": 0, "full": 0, "partial": 0},
        )
        response.mapped_control_count = entry["total"]
        response.primary_control_count = entry["primary"]
        response.supporting_control_count = entry["supporting"]
        response.full_coverage_count = entry["full"]
        response.partial_coverage_count = entry["partial"]
        response.coverage = rollup_requirement_coverage(entry)


def _control_response(
    control,
    db: Session | None = None,
    *,
    detail: bool = False,
    mapped_requirements: int | None = None,
    category=None,
) -> ComplianceControlResponse:
    """A control response with the §35 category labels.

    List routes pass the page's pre-fetched ``category`` and
    ``mapped_requirements`` (one query each per page); ``detail=True``
    resolves the four §27 counters inline (reads and write responses —
    PATCH/lifecycle echo the real counts); create stays light without
    ``db`` (a new control has no mappings to count, RF-05 pattern).
    """
    response = ComplianceControlResponse.model_validate(control, from_attributes=True)
    update: dict = {}

    if category is None and db is not None and control.category_id is not None:
        category = repository.get_control_category(
            db, settings.default_tenant_id, control.category_id
        )
    if category is not None:
        update["category_code"] = category.code
        update["category_name"] = category.name

    if detail and db is not None:
        counts = repository.control_coverage_counts(
            db, settings.default_tenant_id, [control.id]
        ).get(control.id, {"mapped": 0, "primary": 0, "supporting": 0, "frameworks": 0})
        update["mapped_requirements"] = counts["mapped"]
        update["primary_mappings"] = counts["primary"]
        update["supporting_mappings"] = counts["supporting"]
        update["frameworks_covered"] = counts["frameworks"]
    elif mapped_requirements is not None:
        update["mapped_requirements"] = mapped_requirements

    return response.model_copy(update=update)


def _category_response(
    category,
    control_count: int | None = None,
) -> ComplianceControlCategoryResponse:
    """A category response; ``control_count`` is derived, never stored."""
    response = ComplianceControlCategoryResponse.model_validate(
        category, from_attributes=True
    )
    if control_count is None:
        return response
    return response.model_copy(update={"control_count": control_count})


def _mapping_response(
    mapping,
    db: Session,
    *,
    direction: str | None = None,
) -> ComplianceControlRequirementMappingResponse:
    """A mapping with direction-dependent labels (schema §34).

    ``direction="control"`` fills the requirement/framework side (the
    nested routes), ``direction="requirement"`` the control side, and
    ``None`` (the standalone detail routes) whichever side resolves in
    the tenant.
    """
    response = ComplianceControlRequirementMappingResponse.model_validate(
        mapping, from_attributes=True
    )
    tenant = settings.default_tenant_id
    update: dict = {}

    if direction != "requirement":
        requirement = repository.get_requirement(db, tenant, mapping.requirement_id)
        if requirement is not None:
            update["requirement_code"] = requirement.code
            update["requirement_title"] = requirement.title
            update["requirement_status"] = requirement.status
            version = repository.get_version(db, tenant, requirement.framework_version_id)
            if version is not None:
                update["framework_id"] = version.framework_id
                update["framework_version"] = version.version
                framework = repository.get_framework(db, tenant, version.framework_id)
                if framework is not None:
                    update["framework_code"] = framework.code
                    update["framework_name"] = framework.name

    if direction != "control":
        control = repository.get_control(db, tenant, mapping.control_id)
        if control is not None:
            update["control_code"] = control.code
            update["control_name"] = control.name
            update["control_type"] = control.control_type
            update["control_status"] = control.status
            update["control_owner"] = control.owner

    return response.model_copy(update=update)


def _mapping_page(
    rows: list,
    filters,
    total: int,
) -> ComplianceControlRequirementMappingListResponse:
    """A page of already-labeled mapping rows — the repository joins
    carry the labels, so this is a straight validate-per-row."""
    return ComplianceControlRequirementMappingListResponse(
        items=[
            ComplianceControlRequirementMappingResponse.model_validate(
                row, from_attributes=True
            )
            for row in rows
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


# --- frameworks ---------------------------------------------------------------


@frameworks_router.get("", response_model=ComplianceFrameworkListResponse)
def list_frameworks(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    framework_type: str | None = None,
    status: str | None = None,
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
    status: str | None = None,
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
    status: str | None = None,
    applicability: str | None = None,
    priority: str | None = None,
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
    responses = [_requirement_response(requirement) for requirement in items]
    _apply_requirement_coverage(db, responses)
    return ComplianceRequirementListResponse(
        items=responses,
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
    response = _requirement_response(requirement, db, detail=True)
    _apply_requirement_coverage(db, [response])
    return response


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


@requirements_router.get(
    "/{requirement_id}/controls",
    response_model=ComplianceControlRequirementMappingListResponse,
)
def list_requirement_controls(
    requirement_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    mapping_type: str | None = None,
    coverage: str | None = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceControlRequirementMappingListResponse:
    _reject_unknown_query(request, REQUIREMENT_CONTROL_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_requirement_controls(
        page=page,
        page_size=page_size,
        mapping_type=mapping_type,
        coverage=coverage,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _mapping_service(request, db).list_requirement_mappings(
        requirement_id, filters
    )
    return _mapping_page(items, filters, total)


# --- controls -----------------------------------------------------------------


@controls_router.get("", response_model=ComplianceControlListResponse)
def list_controls(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    category_id: UUID | None = None,
    status: str | None = None,
    control_type: str | None = None,
    implementation_type: str | None = None,
    owner: Annotated[str | None, Query(max_length=255)] = None,
    frequency: str | None = None,
    framework_id: UUID | None = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceControlListResponse:
    _reject_unknown_query(request, CONTROL_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_controls(
        page=page,
        page_size=page_size,
        category_id=category_id,
        status=status,
        control_type=control_type,
        implementation_type=implementation_type,
        owner=owner,
        frequency=frequency,
        framework_id=framework_id,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _control_service(request, db).list_controls(filters)
    # One GROUP BY for counts and one label lookup for the page (Ruling 16).
    counts = repository.control_coverage_counts(
        db, settings.default_tenant_id, [control.id for control in items]
    )
    categories = repository.control_categories_for(
        db,
        settings.default_tenant_id,
        [control.category_id for control in items if control.category_id is not None],
    )
    return ComplianceControlListResponse(
        items=[
            _control_response(
                control,
                mapped_requirements=counts.get(control.id, {}).get("mapped", 0),
                category=categories.get(control.category_id),
            )
            for control in items
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@controls_router.post("", status_code=201, response_model=ComplianceControlResponse)
def create_control(
    payload: ComplianceControlCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    return _control_response(_control_service(request, db).create_control(payload))


@controls_router.get("/{control_id}", response_model=ComplianceControlResponse)
def get_control(
    control_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    control = _control_service(request, db).get_control(control_id)
    return _control_response(control, db, detail=True)


@controls_router.patch("/{control_id}", response_model=ComplianceControlResponse)
def update_control(
    control_id: UUID,
    payload: ComplianceControlUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    return _control_response(
        _control_service(request, db).update_control(control_id, payload), db, detail=True
    )


@controls_router.post("/{control_id}/activate", response_model=ComplianceControlResponse)
def activate_control(
    control_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    return _control_response(
        _control_service(request, db).activate_control(control_id), db, detail=True
    )


@controls_router.post(
    "/{control_id}/deactivate", response_model=ComplianceControlResponse
)
def deactivate_control(
    control_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    return _control_response(
        _control_service(request, db).deactivate_control(control_id), db, detail=True
    )


@controls_router.post("/{control_id}/retire", response_model=ComplianceControlResponse)
def retire_control(
    control_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlResponse:
    return _control_response(
        _control_service(request, db).retire_control(control_id), db, detail=True
    )


@controls_router.get(
    "/{control_id}/requirements",
    response_model=ComplianceControlRequirementMappingListResponse,
)
def list_control_requirements(
    control_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    framework_id: UUID | None = None,
    framework_version_id: UUID | None = None,
    mapping_type: str | None = None,
    coverage: str | None = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceControlRequirementMappingListResponse:
    _reject_unknown_query(
        request, CONTROL_REQUIREMENT_QUERY_KEYS, InvalidComplianceQueryError
    )
    filters = _build_control_requirement_mappings(
        page=page,
        page_size=page_size,
        framework_id=framework_id,
        framework_version_id=framework_version_id,
        mapping_type=mapping_type,
        coverage=coverage,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    items, total = _mapping_service(request, db).list_control_mappings(
        control_id, filters
    )
    return _mapping_page(items, filters, total)


@controls_router.post(
    "/{control_id}/requirements",
    status_code=201,
    response_model=ComplianceControlRequirementMappingResponse,
)
def create_control_requirement(
    control_id: UUID,
    payload: ComplianceControlRequirementMappingCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlRequirementMappingResponse:
    mapping = _mapping_service(request, db).create_mapping(control_id, payload)
    return _mapping_response(mapping, db, direction="control")


# --- control categories -------------------------------------------------------


@control_categories_router.get("", response_model=ComplianceControlCategoryListResponse)
def list_control_categories(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> ComplianceControlCategoryListResponse:
    _reject_unknown_query(
        request, CONTROL_CATEGORY_QUERY_KEYS, InvalidComplianceQueryError
    )
    filters = _build_control_categories(
        page=page, page_size=page_size, sort_by=sort_by, sort_order=sort_order
    )
    items, total = _control_service(request, db).list_categories(filters)
    counts = repository.category_control_counts(
        db, settings.default_tenant_id, [category.id for category in items]
    )
    return ComplianceControlCategoryListResponse(
        items=[
            _category_response(category, control_count=counts.get(category.id, 0))
            for category in items
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


@control_categories_router.post(
    "", status_code=201, response_model=ComplianceControlCategoryResponse
)
def create_control_category(
    payload: ComplianceControlCategoryCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlCategoryResponse:
    return _category_response(_control_service(request, db).create_category(payload))


@control_categories_router.get(
    "/{category_id}", response_model=ComplianceControlCategoryResponse
)
def get_control_category(
    category_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlCategoryResponse:
    category = _control_service(request, db).get_category(category_id)
    count = repository.count_category_controls(
        db, settings.default_tenant_id, category_id
    )
    return _category_response(category, control_count=count)


@control_categories_router.patch(
    "/{category_id}", response_model=ComplianceControlCategoryResponse
)
def update_control_category(
    category_id: UUID,
    payload: ComplianceControlCategoryUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlCategoryResponse:
    category = _control_service(request, db).update_category(category_id, payload)
    count = repository.count_category_controls(
        db, settings.default_tenant_id, category_id
    )
    return _category_response(category, control_count=count)


@control_categories_router.delete("/{category_id}", status_code=204)
def delete_control_category(
    category_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _control_service(request, db).delete_category(category_id)
    return Response(status_code=204)


# --- control mappings ---------------------------------------------------------


@control_mappings_router.get(
    "/{mapping_id}", response_model=ComplianceControlRequirementMappingResponse
)
def get_control_mapping(
    mapping_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlRequirementMappingResponse:
    mapping = _mapping_service(request, db).get_mapping(mapping_id)
    return _mapping_response(mapping, db)


@control_mappings_router.patch(
    "/{mapping_id}", response_model=ComplianceControlRequirementMappingResponse
)
def update_control_mapping(
    mapping_id: UUID,
    payload: ComplianceControlRequirementMappingUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceControlRequirementMappingResponse:
    mapping = _mapping_service(request, db).update_mapping(mapping_id, payload)
    return _mapping_response(mapping, db)


@control_mappings_router.delete("/{mapping_id}", status_code=204)
def delete_control_mapping(
    mapping_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _mapping_service(request, db).delete_mapping(mapping_id)
    return Response(status_code=204)


# --- requirement coverage -----------------------------------------------------


@compliance_router.get(
    "/requirement-coverage", response_model=ComplianceRequirementCoverageListResponse
)
def list_requirement_coverage(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    framework_id: UUID | None = None,
    framework_version_id: UUID | None = None,
    coverage: str | None = None,
    sort_by: str = "code",
    sort_order: str = "asc",
) -> ComplianceRequirementCoverageListResponse:
    _reject_unknown_query(request, COVERAGE_QUERY_KEYS, InvalidComplianceQueryError)
    filters = _build_requirement_coverage(
        page=page,
        page_size=page_size,
        framework_id=framework_id,
        framework_version_id=framework_version_id,
        coverage=coverage,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    rows, total = repository.requirement_coverage_rows(
        db, settings.default_tenant_id, filters
    )
    return ComplianceRequirementCoverageListResponse(
        items=[
            ComplianceRequirementCoverageItem.model_validate(row, from_attributes=True)
            for row in rows
        ],
        page=filters.page,
        page_size=filters.page_size,
        total=total,
        total_pages=ceil(total / filters.page_size) if total else 0,
    )


# --- overview -----------------------------------------------------------------


@compliance_router.get("/overview", response_model=ComplianceOverviewResponse)
def get_compliance_overview(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> ComplianceOverviewResponse:
    overview = _service(request, db).get_overview()
    # RF-06 (Ruling 15): the RF-05 numbers stay untouched; the six
    # control-coverage metrics are merged in here at the route layer.
    metrics = _mapping_service(request, db).get_coverage_metrics()
    return overview.model_copy(update=metrics)
