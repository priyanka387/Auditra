"""Tenant-scoped persistence for RF-05 compliance frameworks.

Mirrors ``risk_treatment/repository.py``: every read and write is filtered
by ``tenant_id``, list queries compose optional filters over a whitelisted
sort map, and the commit helper translates the tenant/code unique-index
race into the module's domain error (Ruling 5 — the DB, not the service,
enforces code uniqueness).

This module starts with the framework block; Tasks 5-7 append the
version, section and requirement blocks.
"""

from collections.abc import Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import and_, case, distinct, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.compliance.enums import (
    ComplianceControlMappingCoverage,
    ComplianceControlMappingType,
    ComplianceControlStatus,
    ComplianceFrameworkStatus,
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementStatus,
)
from app.modules.compliance.errors import (
    ComplianceError,
    DuplicateComplianceControlCategoryError,
    DuplicateComplianceControlError,
    DuplicateComplianceControlRequirementMappingError,
    DuplicateComplianceFrameworkError,
    DuplicateComplianceFrameworkVersionError,
    DuplicateComplianceRequirementError,
    DuplicateComplianceRequirementSectionError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import (
    ComplianceControl,
    ComplianceControlCategory,
    ComplianceControlRequirementMapping,
    ComplianceFramework,
    ComplianceFrameworkVersion,
    ComplianceRequirement,
    ComplianceRequirementSection,
)
from app.modules.compliance.schemas import (
    ComplianceControlCategoryFilter,
    ComplianceControlFilter,
    ComplianceControlRequirementMappingFilter,
    ComplianceFrameworkFilter,
    ComplianceFrameworkVersionFilter,
    ComplianceRequirementControlFilter,
    ComplianceRequirementCoverageFilter,
    ComplianceRequirementFilter,
    ComplianceRequirementSectionFilter,
)

# Framework sorts are register oriented: when it was added, when it last
# moved, and the two identity columns users scan by (plan Ruling 15).
FRAMEWORK_SORT_COLUMNS = {
    "created_at": ComplianceFramework.created_at,
    "updated_at": ComplianceFramework.updated_at,
    "name": ComplianceFramework.name,
    "code": ComplianceFramework.code,
}


def create_framework(db: Session, **fields) -> ComplianceFramework:
    framework = ComplianceFramework(**fields)
    db.add(framework)
    return framework


def get_framework(db: Session, tenant_id: UUID, framework_id: UUID) -> ComplianceFramework | None:
    return db.scalar(
        select(ComplianceFramework).where(
            ComplianceFramework.tenant_id == tenant_id,
            ComplianceFramework.id == framework_id,
        )
    )


def find_framework_by_code(db: Session, tenant_id: UUID, code: str) -> ComplianceFramework | None:
    """Exact-match lookup on the normalized code (Ruling 5)."""
    return db.scalar(
        select(ComplianceFramework).where(
            ComplianceFramework.tenant_id == tenant_id,
            ComplianceFramework.code == code,
        )
    )


def _framework_conditions(tenant_id: UUID, filters: ComplianceFrameworkFilter) -> list:
    conditions = [ComplianceFramework.tenant_id == tenant_id]
    if filters.framework_type is not None:
        conditions.append(ComplianceFramework.framework_type == filters.framework_type.value)
    if filters.status is not None:
        conditions.append(ComplianceFramework.status == filters.status.value)
    if filters.publisher is not None:
        # Publisher is a label, not a full-text field: match it
        # case-insensitively but exactly.
        conditions.append(func.lower(ComplianceFramework.publisher) == filters.publisher.lower())
    if filters.search is not None:
        term = f"%{filters.search}%"
        conditions.append(
            or_(
                ComplianceFramework.name.ilike(term),
                ComplianceFramework.code.ilike(term),
            )
        )
    return conditions


def list_frameworks(
    db: Session, tenant_id: UUID, filters: ComplianceFrameworkFilter
) -> tuple[list[ComplianceFramework], int]:
    conditions = _framework_conditions(tenant_id, filters)
    total = db.scalar(select(func.count()).select_from(ComplianceFramework).where(*conditions)) or 0

    sort_column = FRAMEWORK_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()
    items = list(
        db.scalars(
            select(ComplianceFramework)
            .where(*conditions)
            .order_by(ordering, ComplianceFramework.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def commit_framework(db: Session) -> None:
    """Persist a framework mutation.

    The ``(tenant_id, code)`` unique index may reject a second framework
    when two requests race past the service's pre-check — that is the
    invariant working, so it maps to 409. Any other integrity failure
    means a referenced row vanished; roll back rather than keep a
    half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_frameworks_tenant_code" in str(exc.orig):
            raise DuplicateComplianceFrameworkError("framework code already exists") from None
        raise ComplianceError("framework could not be saved") from exc


def framework_requirement_counts(
    db: Session, tenant_id: UUID, framework_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """Requirement counts per framework, scoped to **active** versions (Ruling 11).

    One GROUP BY query for a whole page — never one query per framework.
    Frameworks without active versions (or with no requirements) are
    absent from the result; callers fill in the all-zero entry.
    """
    if not framework_ids:
        return {}
    rows = db.execute(
        select(
            ComplianceFrameworkVersion.framework_id,
            func.count(ComplianceRequirement.id),
            func.count(ComplianceRequirement.id).filter(
                ComplianceRequirement.applicability
                == ComplianceRequirementApplicability.APPLICABLE.value
            ),
            func.count(ComplianceRequirement.id).filter(
                ComplianceRequirement.applicability
                == ComplianceRequirementApplicability.UNDER_REVIEW.value
            ),
            func.count(ComplianceRequirement.id).filter(
                ComplianceRequirement.applicability
                == ComplianceRequirementApplicability.NOT_APPLICABLE.value
            ),
            func.count(ComplianceRequirement.id).filter(
                ComplianceRequirement.status == ComplianceRequirementStatus.RETIRED.value
            ),
        )
        .select_from(ComplianceFrameworkVersion)
        .join(
            ComplianceRequirement,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.framework_id.in_(tuple(framework_ids)),
            ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value,
            ComplianceRequirement.tenant_id == tenant_id,
        )
        .group_by(ComplianceFrameworkVersion.framework_id)
    ).all()
    return {
        framework_id: {
            "total": int(total),
            "applicable": int(applicable),
            "under_review": int(under_review),
            "not_applicable": int(not_applicable),
            "retired": int(retired),
        }
        for framework_id, total, applicable, under_review, not_applicable, retired in rows
    }


def framework_versions_for(
    db: Session, tenant_id: UUID, framework_ids: Sequence[UUID]
) -> dict[UUID, list[ComplianceFrameworkVersion]]:
    """Every version of a page of frameworks, grouped by framework id.

    Active versions come first, then ``effective_date desc`` and
    ``version desc`` so ``select_current_version`` can take the head of
    the list when it only needs the current edition.
    """
    if not framework_ids:
        return {}
    rows = db.scalars(
        select(ComplianceFrameworkVersion)
        .where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.framework_id.in_(tuple(framework_ids)),
        )
        .order_by(
            ComplianceFrameworkVersion.framework_id,
            case(
                (
                    ComplianceFrameworkVersion.status
                    == ComplianceFrameworkVersionStatus.ACTIVE.value,
                    0,
                ),
                else_=1,
            ),
            ComplianceFrameworkVersion.effective_date.desc().nulls_last(),
            ComplianceFrameworkVersion.version.desc(),
        )
    )
    grouped: dict[UUID, list[ComplianceFrameworkVersion]] = {}
    for row in rows:
        grouped.setdefault(row.framework_id, []).append(row)
    return grouped


def select_current_version(
    versions: Sequence[ComplianceFrameworkVersion],
) -> ComplianceFrameworkVersion | None:
    """The current edition: active only, greatest ``effective_date``,
    ties broken by the greatest ``version`` string (Ruling 11).

    Undated versions sort below dated ones; when every active version is
    undated the version label decides.
    """
    active = [
        version
        for version in versions
        if version.status == ComplianceFrameworkVersionStatus.ACTIVE.value
    ]
    if not active:
        return None
    return max(
        active,
        key=lambda version: (
            version.effective_date is not None,
            version.effective_date or date.min,
            version.version,
        ),
    )


# --- versions ----------------------------------------------------------------

# Version sorts are history oriented: when the row was recorded and when
# the edition takes effect (plan Ruling 15).
FRAMEWORK_VERSION_SORT_COLUMNS = {
    "created_at": ComplianceFrameworkVersion.created_at,
    "effective_date": ComplianceFrameworkVersion.effective_date,
}


def create_version(db: Session, **fields) -> ComplianceFrameworkVersion:
    version = ComplianceFrameworkVersion(**fields)
    db.add(version)
    return version


def get_version(
    db: Session, tenant_id: UUID, version_id: UUID
) -> ComplianceFrameworkVersion | None:
    return db.scalar(
        select(ComplianceFrameworkVersion).where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.id == version_id,
        )
    )


def find_version(
    db: Session, tenant_id: UUID, framework_id: UUID, version: str
) -> ComplianceFrameworkVersion | None:
    """Exact-match lookup on the per-framework version label (spec §12)."""
    return db.scalar(
        select(ComplianceFrameworkVersion).where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.framework_id == framework_id,
            ComplianceFrameworkVersion.version == version,
        )
    )


def _version_conditions(
    tenant_id: UUID, framework_id: UUID, filters: ComplianceFrameworkVersionFilter
) -> list:
    conditions = [
        ComplianceFrameworkVersion.tenant_id == tenant_id,
        ComplianceFrameworkVersion.framework_id == framework_id,
    ]
    if filters.status is not None:
        conditions.append(ComplianceFrameworkVersion.status == filters.status.value)
    return conditions


def list_versions(
    db: Session,
    tenant_id: UUID,
    framework_id: UUID,
    filters: ComplianceFrameworkVersionFilter,
) -> tuple[list[ComplianceFrameworkVersion], int]:
    conditions = _version_conditions(tenant_id, framework_id, filters)
    total = (
        db.scalar(select(func.count()).select_from(ComplianceFrameworkVersion).where(*conditions))
        or 0
    )

    sort_column = FRAMEWORK_VERSION_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()
    items = list(
        db.scalars(
            select(ComplianceFrameworkVersion)
            .where(*conditions)
            .order_by(ordering, ComplianceFrameworkVersion.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def commit_version(db: Session) -> None:
    """Persist a version mutation.

    The ``(framework_id, version)`` unique index rejects a second label
    when two requests race past the service's pre-check — that is the
    invariant working, so it maps to 409. Any other integrity failure
    means a referenced row vanished; roll back rather than keep a
    half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_framework_versions_framework_version" in str(exc.orig):
            raise DuplicateComplianceFrameworkVersionError(
                "framework version already exists"
            ) from None
        raise ComplianceError("framework version could not be saved") from exc


def version_requirement_counts(
    db: Session, tenant_id: UUID, version_ids: Sequence[UUID]
) -> dict[UUID, int]:
    """Requirement counts per version, across **all** statuses (Ruling 11).

    One GROUP BY query for a whole page — never one query per version.
    Versions without requirements are absent; callers fill in zero.
    """
    if not version_ids:
        return {}
    rows = db.execute(
        select(
            ComplianceFrameworkVersion.id,
            func.count(ComplianceRequirement.id),
        )
        .select_from(ComplianceFrameworkVersion)
        .join(
            ComplianceRequirement,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.id.in_(tuple(version_ids)),
            ComplianceRequirement.tenant_id == tenant_id,
        )
        .group_by(ComplianceFrameworkVersion.id)
    ).all()
    return {version_id: int(total) for version_id, total in rows}


# --- requirement sections ----------------------------------------------------


def create_section(db: Session, **fields) -> ComplianceRequirementSection:
    section = ComplianceRequirementSection(**fields)
    db.add(section)
    return section


def get_section(
    db: Session, tenant_id: UUID, section_id: UUID
) -> ComplianceRequirementSection | None:
    return db.scalar(
        select(ComplianceRequirementSection).where(
            ComplianceRequirementSection.tenant_id == tenant_id,
            ComplianceRequirementSection.id == section_id,
        )
    )


def get_section_in_version(
    db: Session,
    tenant_id: UUID,
    framework_version_id: UUID,
    section_id: UUID,
) -> ComplianceRequirementSection | None:
    """Ruling 9 scoped lookup: cross-tenant, cross-version and nonexistent
    ids all return ``None`` so callers can answer with one indistinguishable 400."""
    return db.scalar(
        select(ComplianceRequirementSection).where(
            ComplianceRequirementSection.tenant_id == tenant_id,
            ComplianceRequirementSection.framework_version_id == framework_version_id,
            ComplianceRequirementSection.id == section_id,
        )
    )


def find_section(
    db: Session,
    tenant_id: UUID,
    framework_version_id: UUID,
    code: str,
) -> ComplianceRequirementSection | None:
    """Exact-match lookup on the per-version normalized section code."""
    return db.scalar(
        select(ComplianceRequirementSection).where(
            ComplianceRequirementSection.tenant_id == tenant_id,
            ComplianceRequirementSection.framework_version_id == framework_version_id,
            ComplianceRequirementSection.code == code,
        )
    )


def _section_conditions(
    tenant_id: UUID,
    framework_version_id: UUID,
    filters: ComplianceRequirementSectionFilter,
) -> list:
    conditions = [
        ComplianceRequirementSection.tenant_id == tenant_id,
        ComplianceRequirementSection.framework_version_id == framework_version_id,
    ]
    if filters.parent_section_id is not None:
        conditions.append(
            ComplianceRequirementSection.parent_section_id == filters.parent_section_id
        )
    return conditions


def list_sections(
    db: Session,
    tenant_id: UUID,
    framework_version_id: UUID,
    filters: ComplianceRequirementSectionFilter,
) -> tuple[list[ComplianceRequirementSection], int]:
    """The tree is listed flat, in stored order: ``sort_order asc, code asc``
    with the id as a deterministic tiebreak (Ruling 15)."""
    conditions = _section_conditions(tenant_id, framework_version_id, filters)
    total = (
        db.scalar(select(func.count()).select_from(ComplianceRequirementSection).where(*conditions))
        or 0
    )
    items = list(
        db.scalars(
            select(ComplianceRequirementSection)
            .where(*conditions)
            .order_by(
                ComplianceRequirementSection.sort_order.asc(),
                ComplianceRequirementSection.code.asc(),
                ComplianceRequirementSection.id.asc(),
            )
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def count_section_requirements(db: Session, tenant_id: UUID, section_id: UUID) -> int:
    """Requirements directly attached to the section, across all statuses."""
    return (
        db.scalar(
            select(func.count())
            .select_from(ComplianceRequirement)
            .where(
                ComplianceRequirement.tenant_id == tenant_id,
                ComplianceRequirement.section_id == section_id,
            )
        )
        or 0
    )


def count_section_children(db: Session, tenant_id: UUID, section_id: UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(ComplianceRequirementSection)
            .where(
                ComplianceRequirementSection.tenant_id == tenant_id,
                ComplianceRequirementSection.parent_section_id == section_id,
            )
        )
        or 0
    )


def delete_section(db: Session, section: ComplianceRequirementSection) -> None:
    db.delete(section)


def commit_section(db: Session) -> None:
    """Persist a section mutation.

    The ``(framework_version_id, code)`` unique index rejects a second
    section when two requests race past the service's pre-check — that is
    the invariant working, so it maps to 409. Any other integrity failure
    means a referenced row vanished; roll back rather than keep a
    half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_requirement_sections_version_code" in str(exc.orig):
            raise DuplicateComplianceRequirementSectionError(
                "requirement section code already exists in this framework version"
            ) from None
        raise ComplianceError("requirement section could not be saved") from exc


# --- requirements ------------------------------------------------------------


def create_requirement(db: Session, **fields) -> ComplianceRequirement:
    requirement = ComplianceRequirement(**fields)
    db.add(requirement)
    return requirement


def get_requirement(
    db: Session, tenant_id: UUID, requirement_id: UUID
) -> ComplianceRequirement | None:
    return db.scalar(
        select(ComplianceRequirement).where(
            ComplianceRequirement.tenant_id == tenant_id,
            ComplianceRequirement.id == requirement_id,
        )
    )


def find_requirement(
    db: Session,
    tenant_id: UUID,
    framework_version_id: UUID,
    code: str,
) -> ComplianceRequirement | None:
    """Exact-match lookup on the per-version normalized requirement code."""
    return db.scalar(
        select(ComplianceRequirement).where(
            ComplianceRequirement.tenant_id == tenant_id,
            ComplianceRequirement.framework_version_id == framework_version_id,
            ComplianceRequirement.code == code,
        )
    )


# Requirement sorts are catalog oriented: code order (the default users
# scan by), when the row was recorded, and when it last moved (Ruling 15).
REQUIREMENT_SORT_COLUMNS = {
    "code": ComplianceRequirement.code,
    "created_at": ComplianceRequirement.created_at,
    "updated_at": ComplianceRequirement.updated_at,
}


def _requirement_conditions(
    tenant_id: UUID,
    framework_version_id: UUID,
    filters: ComplianceRequirementFilter,
) -> list:
    conditions = [
        ComplianceRequirement.tenant_id == tenant_id,
        ComplianceRequirement.framework_version_id == framework_version_id,
    ]
    if filters.section_id is not None:
        conditions.append(ComplianceRequirement.section_id == filters.section_id)
    if filters.status is not None:
        conditions.append(ComplianceRequirement.status == filters.status.value)
    if filters.applicability is not None:
        conditions.append(ComplianceRequirement.applicability == filters.applicability.value)
    if filters.priority is not None:
        conditions.append(ComplianceRequirement.priority == filters.priority.value)
    if filters.code is not None:
        conditions.append(ComplianceRequirement.code == filters.code)
    if filters.search is not None:
        term = f"%{filters.search}%"
        conditions.append(
            or_(
                ComplianceRequirement.code.ilike(term),
                ComplianceRequirement.title.ilike(term),
                ComplianceRequirement.requirement_text.ilike(term),
            )
        )
    return conditions


def list_requirements(
    db: Session,
    tenant_id: UUID,
    framework_version_id: UUID,
    filters: ComplianceRequirementFilter,
) -> tuple[list[ComplianceRequirement], int]:
    conditions = _requirement_conditions(tenant_id, framework_version_id, filters)
    total = (
        db.scalar(select(func.count()).select_from(ComplianceRequirement).where(*conditions)) or 0
    )

    sort_column = REQUIREMENT_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()
    items = list(
        db.scalars(
            select(ComplianceRequirement)
            .where(*conditions)
            .order_by(ordering, ComplianceRequirement.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def commit_requirement(db: Session) -> None:
    """Persist a requirement mutation.

    The ``(framework_version_id, code)`` unique index rejects a second
    requirement when two requests race past the service's pre-check —
    that is the invariant working, so it maps to 409. Any other integrity
    failure means a referenced row vanished or the applicability backstop
    fired; roll back rather than keep a half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_requirements_version_code" in str(exc.orig):
            raise DuplicateComplianceRequirementError(
                "requirement code already exists in this framework version"
            ) from None
        raise ComplianceError("requirement could not be saved") from exc


# --- overview ----------------------------------------------------------------


def count_active_frameworks(db: Session, tenant_id: UUID) -> int:
    """Active frameworks in the tenant (spec §35 overview metric)."""
    return (
        db.scalar(
            select(func.count())
            .select_from(ComplianceFramework)
            .where(
                ComplianceFramework.tenant_id == tenant_id,
                ComplianceFramework.status == ComplianceFrameworkStatus.ACTIVE.value,
            )
        )
        or 0
    )


def count_active_versions(db: Session, tenant_id: UUID) -> int:
    """Active framework versions in the tenant (spec §35 overview metric)."""
    return (
        db.scalar(
            select(func.count())
            .select_from(ComplianceFrameworkVersion)
            .where(
                ComplianceFrameworkVersion.tenant_id == tenant_id,
                ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value,
            )
        )
        or 0
    )


def requirement_applicability_distribution(db: Session, tenant_id: UUID) -> dict[str, int]:
    """Requirement counts by applicability, scoped to **active** versions.

    One GROUP BY query for the whole tenant; requirements under retired or
    draft versions never count (Ruling 11). Applicabilities with no rows
    are absent; the service fills in zero.
    """
    rows = db.execute(
        select(
            ComplianceRequirement.applicability,
            func.count(ComplianceRequirement.id),
        )
        .select_from(ComplianceRequirement)
        .join(
            ComplianceFrameworkVersion,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .where(
            ComplianceRequirement.tenant_id == tenant_id,
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value,
        )
        .group_by(ComplianceRequirement.applicability)
    ).all()
    return {applicability: int(total) for applicability, total in rows}


# --- RF-06 control categories ------------------------------------------------


CATEGORY_SORT_COLUMNS = {
    "created_at": ComplianceControlCategory.created_at,
    "updated_at": ComplianceControlCategory.updated_at,
    "name": ComplianceControlCategory.name,
    "code": ComplianceControlCategory.code,
}


def create_control_category(db: Session, **fields) -> ComplianceControlCategory:
    category = ComplianceControlCategory(**fields)
    db.add(category)
    return category


def get_control_category(
    db: Session, tenant_id: UUID, category_id: UUID
) -> ComplianceControlCategory | None:
    return db.scalar(
        select(ComplianceControlCategory).where(
            ComplianceControlCategory.tenant_id == tenant_id,
            ComplianceControlCategory.id == category_id,
        )
    )


def find_control_category_by_code(
    db: Session, tenant_id: UUID, code: str
) -> ComplianceControlCategory | None:
    """Exact-match lookup on the normalized code (Ruling 5)."""
    return db.scalar(
        select(ComplianceControlCategory).where(
            ComplianceControlCategory.tenant_id == tenant_id,
            ComplianceControlCategory.code == code,
        )
    )


def list_control_categories(
    db: Session, tenant_id: UUID, filters: ComplianceControlCategoryFilter
) -> tuple[list[ComplianceControlCategory], int]:
    conditions = [ComplianceControlCategory.tenant_id == tenant_id]
    total = (
        db.scalar(select(func.count()).select_from(ComplianceControlCategory).where(*conditions))
        or 0
    )

    sort_column = CATEGORY_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()
    items = list(
        db.scalars(
            select(ComplianceControlCategory)
            .where(*conditions)
            .order_by(ordering, ComplianceControlCategory.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def count_category_controls(db: Session, tenant_id: UUID, category_id: UUID) -> int:
    """Controls directly attached to the category, across all statuses."""
    return (
        db.scalar(
            select(func.count())
            .select_from(ComplianceControl)
            .where(
                ComplianceControl.tenant_id == tenant_id,
                ComplianceControl.category_id == category_id,
            )
        )
        or 0
    )


def category_control_counts(
    db: Session, tenant_id: UUID, category_ids: Sequence[UUID]
) -> dict[UUID, int]:
    """One GROUP BY for a whole page of category control counts (§44).

    Categories without controls are absent; callers fill in the zero.
    """
    wanted = set(category_ids)
    if not wanted:
        return {}
    rows = db.execute(
        select(ComplianceControl.category_id, func.count(ComplianceControl.id))
        .where(
            ComplianceControl.tenant_id == tenant_id,
            ComplianceControl.category_id.in_(wanted),
        )
        .group_by(ComplianceControl.category_id)
    ).all()
    return {category_id: int(count) for category_id, count in rows}


def delete_control_category(db: Session, category: ComplianceControlCategory) -> None:
    db.delete(category)


def commit_control_category(db: Session) -> None:
    """Persist a category mutation.

    The ``(tenant_id, code)`` unique index rejects a second category when
    two requests race past the service's pre-check — that is the
    invariant working, so it maps to 409. Any other integrity failure
    means a referenced row vanished; roll back rather than keep a
    half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_control_categories_tenant_code" in str(exc.orig):
            raise DuplicateComplianceControlCategoryError(
                "control category code already exists"
            ) from None
        raise ComplianceError("control category could not be saved") from exc


# --- RF-06 controls -----------------------------------------------------------


CONTROL_SORT_COLUMNS = {
    "created_at": ComplianceControl.created_at,
    "updated_at": ComplianceControl.updated_at,
    "name": ComplianceControl.name,
    "code": ComplianceControl.code,
}


def create_control(db: Session, **fields) -> ComplianceControl:
    control = ComplianceControl(**fields)
    db.add(control)
    return control


def get_control(db: Session, tenant_id: UUID, control_id: UUID) -> ComplianceControl | None:
    return db.scalar(
        select(ComplianceControl).where(
            ComplianceControl.tenant_id == tenant_id,
            ComplianceControl.id == control_id,
        )
    )


def find_control_by_code(db: Session, tenant_id: UUID, code: str) -> ComplianceControl | None:
    """Exact-match lookup on the normalized code (Ruling 5)."""
    return db.scalar(
        select(ComplianceControl).where(
            ComplianceControl.tenant_id == tenant_id,
            ComplianceControl.code == code,
        )
    )


def _control_conditions(tenant_id: UUID, filters: ComplianceControlFilter) -> list:
    conditions = [ComplianceControl.tenant_id == tenant_id]
    if filters.category_id is not None:
        conditions.append(ComplianceControl.category_id == filters.category_id)
    if filters.status is not None:
        conditions.append(ComplianceControl.status == filters.status.value)
    if filters.control_type is not None:
        conditions.append(ComplianceControl.control_type == filters.control_type.value)
    if filters.implementation_type is not None:
        conditions.append(
            ComplianceControl.implementation_type == filters.implementation_type.value
        )
    if filters.frequency is not None:
        conditions.append(ComplianceControl.frequency == filters.frequency.value)
    if filters.owner is not None:
        # Owner is a free-text label: exact match, case-sensitive.
        conditions.append(ComplianceControl.owner == filters.owner)
    if filters.search is not None:
        term = f"%{filters.search}%"
        conditions.append(
            or_(
                ComplianceControl.code.ilike(term),
                ComplianceControl.name.ilike(term),
                ComplianceControl.objective.ilike(term),
                ComplianceControl.description.ilike(term),
            )
        )
    if filters.framework_id is not None:
        # A control "belongs to" a framework through any of its mappings
        # (Ruling 17): EXISTS over mappings → requirements → versions.
        conditions.append(
            exists(
                select(ComplianceControlRequirementMapping.id)
                .join(
                    ComplianceRequirement,
                    ComplianceControlRequirementMapping.requirement_id == ComplianceRequirement.id,
                )
                .join(
                    ComplianceFrameworkVersion,
                    ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
                )
                .where(
                    ComplianceControlRequirementMapping.control_id == ComplianceControl.id,
                    ComplianceControlRequirementMapping.tenant_id == tenant_id,
                    ComplianceFrameworkVersion.framework_id == filters.framework_id,
                )
            )
        )
    return conditions


def list_controls(
    db: Session, tenant_id: UUID, filters: ComplianceControlFilter
) -> tuple[list[ComplianceControl], int]:
    conditions = _control_conditions(tenant_id, filters)
    total = db.scalar(select(func.count()).select_from(ComplianceControl).where(*conditions)) or 0

    sort_column = CONTROL_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()
    items = list(
        db.scalars(
            select(ComplianceControl)
            .where(*conditions)
            .order_by(ordering, ComplianceControl.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    )
    return items, total


def control_categories_for(
    db: Session, tenant_id: UUID, category_ids: Sequence[UUID]
) -> dict[UUID, ComplianceControlCategory]:
    """One query per page for the list labels (spec §35)."""
    wanted = set(category_ids)
    if not wanted:
        return {}
    rows = db.scalars(
        select(ComplianceControlCategory).where(
            ComplianceControlCategory.tenant_id == tenant_id,
            ComplianceControlCategory.id.in_(wanted),
        )
    ).all()
    return {category.id: category for category in rows}


def commit_control(db: Session) -> None:
    """Persist a control mutation.

    The ``(tenant_id, code)`` unique index rejects a second control when
    two requests race past the service's pre-check — that is the
    invariant working, so it maps to 409. Any other integrity failure
    means a referenced row vanished; roll back rather than keep a
    half-applied change.
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_controls_tenant_code" in str(exc.orig):
            raise DuplicateComplianceControlError("control code already exists") from None
        raise ComplianceError("control could not be saved") from exc


# --- control ↔ requirement mappings (RF-06 Task 6) ----------------------------

# Mapping lists are audit ordered: when the link was made and when it last
# moved — nothing user-authored to scan by.
MAPPING_SORT_COLUMNS = {
    "created_at": ComplianceControlRequirementMapping.created_at,
    "updated_at": ComplianceControlRequirementMapping.updated_at,
}


def create_control_requirement_mapping(
    db: Session, **fields
) -> ComplianceControlRequirementMapping:
    mapping = ComplianceControlRequirementMapping(**fields)
    db.add(mapping)
    return mapping


def get_control_requirement_mapping(
    db: Session, tenant_id: UUID, mapping_id: UUID
) -> ComplianceControlRequirementMapping | None:
    return db.scalar(
        select(ComplianceControlRequirementMapping).where(
            ComplianceControlRequirementMapping.tenant_id == tenant_id,
            ComplianceControlRequirementMapping.id == mapping_id,
        )
    )


def find_control_requirement_mapping(
    db: Session,
    tenant_id: UUID,
    control_id: UUID,
    requirement_id: UUID,
) -> ComplianceControlRequirementMapping | None:
    """Exact lookup on the pair the unique index protects (Ruling 5:
    the pre-check exists for the error message, the index for the race)."""
    return db.scalar(
        select(ComplianceControlRequirementMapping).where(
            ComplianceControlRequirementMapping.tenant_id == tenant_id,
            ComplianceControlRequirementMapping.control_id == control_id,
            ComplianceControlRequirementMapping.requirement_id == requirement_id,
        )
    )


def _control_mapping_labels(stmt):
    """Control-centric page: mapping rows joined to the requirement,
    its version and its framework so the route can render labels
    without N+1 lookups (RF-05 label pattern)."""
    return (
        stmt.join(
            ComplianceRequirement,
            ComplianceControlRequirementMapping.requirement_id == ComplianceRequirement.id,
        )
        .join(
            ComplianceFrameworkVersion,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .join(
            ComplianceFramework,
            ComplianceFrameworkVersion.framework_id == ComplianceFramework.id,
        )
    )


def _control_mapping_conditions(
    tenant_id: UUID,
    control_id: UUID,
    filters: ComplianceControlRequirementMappingFilter,
) -> list:
    mapping = ComplianceControlRequirementMapping
    conditions = [mapping.tenant_id == tenant_id, mapping.control_id == control_id]
    if filters.mapping_type is not None:
        conditions.append(mapping.mapping_type == filters.mapping_type.value)
    if filters.coverage is not None:
        conditions.append(mapping.coverage == filters.coverage.value)
    # Framework narrowing runs on the joined version (Ruling 17): a
    # mapping inherits its framework through the requirement.
    if filters.framework_id is not None:
        conditions.append(ComplianceFramework.id == filters.framework_id)
    if filters.framework_version_id is not None:
        conditions.append(
            ComplianceFrameworkVersion.id == filters.framework_version_id
        )
    return conditions


def list_control_mappings(
    db: Session,
    tenant_id: UUID,
    control_id: UUID,
    filters: ComplianceControlRequirementMappingFilter,
) -> tuple[list, int]:
    mapping = ComplianceControlRequirementMapping
    conditions = _control_mapping_conditions(tenant_id, control_id, filters)
    total = (
        db.scalar(
            _control_mapping_labels(select(func.count()).select_from(mapping)).where(
                *conditions
            )
        )
        or 0
    )

    sort_column = MAPPING_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()

    # Flat labeled columns: every response field (mapping + labels) is
    # one attribute on the row, so the route validates with
    # ``from_attributes=True`` straight off this result.
    stmt = _control_mapping_labels(
        select(
            mapping.id,
            mapping.tenant_id,
            mapping.control_id,
            mapping.requirement_id,
            mapping.mapping_type,
            mapping.coverage,
            mapping.rationale,
            mapping.created_by,
            mapping.created_at,
            mapping.updated_at,
            ComplianceRequirement.code.label("requirement_code"),
            ComplianceRequirement.title.label("requirement_title"),
            ComplianceRequirement.status.label("requirement_status"),
            ComplianceFramework.id.label("framework_id"),
            ComplianceFramework.code.label("framework_code"),
            ComplianceFramework.name.label("framework_name"),
            ComplianceFrameworkVersion.version.label("framework_version"),
        )
    ).where(*conditions)
    rows = db.execute(
        stmt.order_by(ordering, mapping.id)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    ).all()
    return list(rows), total


def list_requirement_mappings(
    db: Session,
    tenant_id: UUID,
    requirement_id: UUID,
    filters: ComplianceRequirementControlFilter,
) -> tuple[list, int]:
    """Requirement-centric page (Ruling 17): control labels only — no
    framework filters exist on this filter model at all."""
    mapping = ComplianceControlRequirementMapping
    conditions = [mapping.tenant_id == tenant_id, mapping.requirement_id == requirement_id]
    if filters.mapping_type is not None:
        conditions.append(mapping.mapping_type == filters.mapping_type.value)
    if filters.coverage is not None:
        conditions.append(mapping.coverage == filters.coverage.value)
    total = (
        db.scalar(
            select(func.count())
            .select_from(mapping)
            .join(
                ComplianceControl,
                mapping.control_id == ComplianceControl.id,
            )
            .where(*conditions)
        )
        or 0
    )

    sort_column = MAPPING_SORT_COLUMNS.get(filters.sort_by)
    if sort_column is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()

    stmt = (
        select(
            mapping.id,
            mapping.tenant_id,
            mapping.control_id,
            mapping.requirement_id,
            mapping.mapping_type,
            mapping.coverage,
            mapping.rationale,
            mapping.created_by,
            mapping.created_at,
            mapping.updated_at,
            ComplianceControl.code.label("control_code"),
            ComplianceControl.name.label("control_name"),
            ComplianceControl.control_type.label("control_type"),
            ComplianceControl.status.label("control_status"),
            ComplianceControl.owner.label("control_owner"),
        )
        .join(
            ComplianceControl,
            mapping.control_id == ComplianceControl.id,
        )
        .where(*conditions)
    )
    rows = db.execute(
        stmt.order_by(ordering, mapping.id)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    ).all()
    return list(rows), total


def delete_control_requirement_mapping(
    db: Session, mapping: ComplianceControlRequirementMapping
) -> None:
    db.delete(mapping)


def commit_control_requirement_mapping(db: Session) -> None:
    """Persist a mapping mutation.

    The ``(tenant_id, control_id, requirement_id)`` unique index rejects
    a second mapping of the same pair when two requests race past the
    service's pre-check — that is the invariant working, so it maps to
    409. Any other integrity failure means a referenced row vanished;
    roll back rather than keep a half-applied change (a delete's stray
    IntegrityError lands here as the generic 400 too).
    """
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_compliance_control_requirement_mappings_tenant_ctrl_req" in str(exc.orig):
            raise DuplicateComplianceControlRequirementMappingError(
                "control is already mapped to this requirement"
            ) from None
        raise ComplianceError("control requirement mapping could not be saved") from exc


# --- coverage queries (RF-06 Task 7) -----------------------------------------

# The coverage view sorts by the requirement's own code or creation time;
# both ride the derived table under these labels.
REQUIREMENT_COVERAGE_SORT_COLUMNS = {
    "code": "requirement_code",
    "created_at": "created_at",
}


def requirement_mapping_counts(
    db: Session, tenant_id: UUID, requirement_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """Mapping aggregates per requirement (spec §25).

    One GROUP BY query for a whole page — never one query per
    requirement. Requirements with no mappings are absent; callers fill
    in the all-zero entry.
    """
    if not requirement_ids:
        return {}
    mapping = ComplianceControlRequirementMapping
    rows = db.execute(
        select(
            mapping.requirement_id,
            func.count(mapping.id),
            func.count(mapping.id).filter(
                mapping.mapping_type == ComplianceControlMappingType.PRIMARY.value
            ),
            func.count(mapping.id).filter(
                mapping.mapping_type == ComplianceControlMappingType.SUPPORTING.value
            ),
            func.count(mapping.id).filter(
                mapping.coverage == ComplianceControlMappingCoverage.FULL.value
            ),
            func.count(mapping.id).filter(
                mapping.coverage == ComplianceControlMappingCoverage.PARTIAL.value
            ),
        )
        .where(
            mapping.tenant_id == tenant_id,
            mapping.requirement_id.in_(tuple(requirement_ids)),
        )
        .group_by(mapping.requirement_id)
    ).all()
    return {
        requirement_id: {
            "total": int(total),
            "primary": int(primary),
            "supporting": int(supporting),
            "full": int(full),
            "partial": int(partial),
        }
        for requirement_id, total, primary, supporting, full, partial in rows
    }


def control_coverage_counts(
    db: Session, tenant_id: UUID, control_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """§27 control summary: mapped requirements, their split, and the
    distinct frameworks reached (spec §27).

    One LEFT-joined GROUP BY for the whole page — a control with no
    mappings still appears, with zeros. ``frameworks`` counts distinct
    ``framework_version.framework_id`` over the mapped requirements.
    """
    if not control_ids:
        return {}
    mapping = ComplianceControlRequirementMapping
    rows = db.execute(
        select(
            ComplianceControl.id,
            func.count(mapping.id),
            func.count(mapping.id).filter(
                mapping.mapping_type == ComplianceControlMappingType.PRIMARY.value
            ),
            func.count(mapping.id).filter(
                mapping.mapping_type == ComplianceControlMappingType.SUPPORTING.value
            ),
            func.count(distinct(ComplianceFrameworkVersion.framework_id)),
        )
        .select_from(ComplianceControl)
        .outerjoin(
            mapping,
            and_(
                mapping.control_id == ComplianceControl.id,
                mapping.tenant_id == tenant_id,
            ),
        )
        .outerjoin(
            ComplianceRequirement,
            ComplianceRequirement.id == mapping.requirement_id,
        )
        .outerjoin(
            ComplianceFrameworkVersion,
            ComplianceFrameworkVersion.id == ComplianceRequirement.framework_version_id,
        )
        .where(
            ComplianceControl.tenant_id == tenant_id,
            ComplianceControl.id.in_(tuple(control_ids)),
        )
        .group_by(ComplianceControl.id)
    ).all()
    return {
        control_id: {
            "mapped": int(mapped),
            "primary": int(primary),
            "supporting": int(supporting),
            "frameworks": int(frameworks),
        }
        for control_id, mapped, primary, supporting, frameworks in rows
    }


def framework_mapping_counts(
    db: Session, tenant_id: UUID, framework_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """§26 mapped/unmapped requirements per framework, scoped to
    **active** versions (Ruling 14; Ruling 13: unmapped = zero mapping
    rows).

    Requirements with several mappings count once via ``COUNT(DISTINCT
    ...)``; every requested framework gets an entry — absent ones stay
    all-zero.
    """
    if not framework_ids:
        return {}
    mapping = ComplianceControlRequirementMapping
    rows = db.execute(
        select(
            ComplianceFrameworkVersion.framework_id,
            func.count(distinct(ComplianceRequirement.id)),
            func.count(distinct(ComplianceRequirement.id)).filter(mapping.id.is_not(None)),
        )
        .select_from(ComplianceFrameworkVersion)
        .join(
            ComplianceRequirement,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .outerjoin(
            mapping,
            and_(
                mapping.requirement_id == ComplianceRequirement.id,
                mapping.tenant_id == tenant_id,
            ),
        )
        .where(
            ComplianceFrameworkVersion.tenant_id == tenant_id,
            ComplianceFrameworkVersion.framework_id.in_(tuple(framework_ids)),
            ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value,
            ComplianceRequirement.tenant_id == tenant_id,
        )
        .group_by(ComplianceFrameworkVersion.framework_id)
    ).all()
    counts: dict[UUID, dict[str, int]] = {
        framework_id: {
            "total": int(total),
            "mapped": int(mapped),
            "unmapped": int(total) - int(mapped),
        }
        for framework_id, total, mapped in rows
    }
    for framework_id in framework_ids:
        counts.setdefault(framework_id, {"total": 0, "mapped": 0, "unmapped": 0})
    return counts


def _requirement_coverage_derived(tenant_id: UUID, scope: list):
    """The grouped requirement-coverage derivation shared by the view
    (spec §36) and the overview metrics (spec §37).

    One row per requirement: its labels, the mapping aggregates, and the
    Ruling 12 rollup computed *over* those aggregates. Callers filter,
    count and page on the returned subquery — never in Python, so
    pagination stays honest.
    """
    mapping = ComplianceControlRequirementMapping
    total = func.count(mapping.id)
    primary = func.count(mapping.id).filter(
        mapping.mapping_type == ComplianceControlMappingType.PRIMARY.value
    )
    supporting = func.count(mapping.id).filter(
        mapping.mapping_type == ComplianceControlMappingType.SUPPORTING.value
    )
    partial = func.count(mapping.id).filter(
        mapping.coverage == ComplianceControlMappingCoverage.PARTIAL.value
    )
    # Ruling 12: no mappings → unmapped; a primary and no partial →
    # full; anything else (supporting-only or any partial) → partial.
    rollup = case(
        (total == 0, "unmapped"),
        (and_(primary >= 1, partial == 0), "full"),
        else_="partial",
    )
    stmt = (
        select(
            ComplianceRequirement.id.label("requirement_id"),
            ComplianceRequirement.code.label("requirement_code"),
            ComplianceRequirement.title.label("requirement_title"),
            ComplianceRequirement.status.label("requirement_status"),
            # Ruling 17 whitelists created_at as a sort key, so the
            # derived table has to carry it (the view sorts on labels).
            ComplianceRequirement.created_at.label("created_at"),
            ComplianceFramework.id.label("framework_id"),
            ComplianceFramework.code.label("framework_code"),
            ComplianceFramework.name.label("framework_name"),
            ComplianceFrameworkVersion.version.label("framework_version"),
            total.label("mapped_controls"),
            primary.label("primary_controls"),
            supporting.label("supporting_controls"),
            rollup.label("coverage"),
        )
        .select_from(ComplianceRequirement)
        .join(
            ComplianceFrameworkVersion,
            ComplianceRequirement.framework_version_id == ComplianceFrameworkVersion.id,
        )
        .join(
            ComplianceFramework,
            ComplianceFrameworkVersion.framework_id == ComplianceFramework.id,
        )
        .outerjoin(
            mapping,
            and_(
                mapping.requirement_id == ComplianceRequirement.id,
                mapping.tenant_id == tenant_id,
            ),
        )
        .where(*scope)
        .group_by(
            ComplianceRequirement.id,
            ComplianceRequirement.code,
            ComplianceRequirement.title,
            ComplianceRequirement.status,
            ComplianceRequirement.created_at,
            ComplianceFramework.id,
            ComplianceFramework.code,
            ComplianceFramework.name,
            ComplianceFrameworkVersion.version,
        )
    )
    return stmt.subquery()


def _coverage_scope(tenant_id: UUID, filters: ComplianceRequirementCoverageFilter) -> list:
    """Active versions by default; an explicit version asks for that
    edition regardless of status (Ruling 14). ``framework_id`` narrows
    further."""
    scope = [
        ComplianceRequirement.tenant_id == tenant_id,
        ComplianceFrameworkVersion.tenant_id == tenant_id,
        ComplianceFramework.tenant_id == tenant_id,
    ]
    if filters.framework_version_id is not None:
        scope.append(ComplianceFrameworkVersion.id == filters.framework_version_id)
    else:
        scope.append(
            ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value
        )
    if filters.framework_id is not None:
        scope.append(ComplianceFramework.id == filters.framework_id)
    return scope


def requirement_coverage_rows(
    db: Session, tenant_id: UUID, filters: ComplianceRequirementCoverageFilter
) -> tuple[list, int]:
    """The §36 requirement coverage view: labels, counts and rollup.

    The ``coverage`` filter, the total and the page all apply to the
    same derived table, so ``total`` always matches the filtered set.
    """
    derived = _requirement_coverage_derived(tenant_id, _coverage_scope(tenant_id, filters))
    conditions = []
    if filters.coverage is not None:
        conditions.append(derived.c.coverage == filters.coverage)
    total = db.scalar(select(func.count()).select_from(derived).where(*conditions)) or 0

    sort_label = REQUIREMENT_COVERAGE_SORT_COLUMNS.get(filters.sort_by)
    if sort_label is None:
        raise InvalidComplianceQueryError(f"unsupported sort field '{filters.sort_by}'")
    sort_column = derived.c[sort_label]
    ordering = sort_column.desc() if filters.sort_order == "desc" else sort_column.asc()

    rows = db.execute(
        select(derived)
        .where(*conditions)
        .order_by(ordering, derived.c.requirement_id)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    ).all()
    return list(rows), total


def coverage_metrics(db: Session, tenant_id: UUID) -> dict[str, int]:
    """The six RF-06 overview numbers (spec §37, Ruling 15).

    Controls are plain tenant counts; the requirement side scopes to
    **active versions** so ``mapped + unmapped`` equals RF-05's
    ``total_requirements`` on the same payload (Ruling 14).
    """
    mapping = ComplianceControlRequirementMapping
    total_controls = (
        db.scalar(
            select(func.count())
            .select_from(ComplianceControl)
            .where(ComplianceControl.tenant_id == tenant_id)
        )
        or 0
    )
    active_controls = (
        db.scalar(
            select(func.count())
            .select_from(ComplianceControl)
            .where(
                ComplianceControl.tenant_id == tenant_id,
                ComplianceControl.status == ComplianceControlStatus.ACTIVE.value,
            )
        )
        or 0
    )
    controls_without_mappings = (
        db.scalar(
            select(func.count())
            .select_from(
                select(ComplianceControl.id)
                .outerjoin(
                    mapping,
                    and_(
                        mapping.control_id == ComplianceControl.id,
                        mapping.tenant_id == tenant_id,
                    ),
                )
                .where(ComplianceControl.tenant_id == tenant_id)
                .group_by(ComplianceControl.id)
                .having(func.count(mapping.id) == 0)
                .subquery()
            )
        )
        or 0
    )

    scope = [
        ComplianceRequirement.tenant_id == tenant_id,
        ComplianceFrameworkVersion.tenant_id == tenant_id,
        ComplianceFramework.tenant_id == tenant_id,
        ComplianceFrameworkVersion.status == ComplianceFrameworkVersionStatus.ACTIVE.value,
    ]
    derived = _requirement_coverage_derived(tenant_id, scope)
    unmapped, partial, full = db.execute(
        select(
            func.count().filter(derived.c.coverage == "unmapped"),
            func.count().filter(derived.c.coverage == "partial"),
            func.count().filter(derived.c.coverage == "full"),
        ).select_from(derived)
    ).one()
    return {
        "total_controls": int(total_controls),
        "active_controls": int(active_controls),
        "controls_without_mappings": int(controls_without_mappings),
        "mapped_requirements": int(partial) + int(full),
        "unmapped_requirements": int(unmapped),
        "partially_covered_requirements": int(partial),
    }
