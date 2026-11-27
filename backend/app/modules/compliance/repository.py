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

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.compliance.enums import (
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementStatus,
)
from app.modules.compliance.errors import (
    ComplianceError,
    DuplicateComplianceFrameworkError,
    DuplicateComplianceFrameworkVersionError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import (
    ComplianceFramework,
    ComplianceFrameworkVersion,
    ComplianceRequirement,
)
from app.modules.compliance.schemas import (
    ComplianceFrameworkFilter,
    ComplianceFrameworkVersionFilter,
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
        db.scalar(
            select(func.count()).select_from(ComplianceFrameworkVersion).where(*conditions)
        )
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
