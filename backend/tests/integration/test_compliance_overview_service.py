"""Integration tests: RF-05 compliance overview metrics (spec §35).

The overview counts only active frameworks, active framework versions, and
requirements that hang off **active** versions (Ruling 11) — requirements
under retired or draft versions never reach the numbers. Everything is
tenant-scoped (Rulings 2/3) and an empty tenant answers with six zeroes:
the response carries counts only, no percentages and no division.
"""

from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.modules.compliance.enums import (
    ComplianceFrameworkType,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
)
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementApplicabilityUpdate,
    ComplianceRequirementCreate,
)
from app.modules.compliance.service import (
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- helpers -----------------------------------------------------------------


def _framework_svc(db, tenant_id: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant_id or TENANT,
        request_id="req-compliance-overview-01",
        actor=None,
    )


def _requirement_svc(db, tenant_id: UUID | None = None) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db,
        tenant_id=tenant_id or TENANT,
        request_id="req-compliance-overview-01",
        actor=None,
    )


def _framework(db, tenant_id: UUID | None = None, code: str = "ISO-42001"):
    return _framework_svc(db, tenant_id).create(
        ComplianceFrameworkCreate(
            name=f"Framework {code}",
            code=code,
            framework_type=ComplianceFrameworkType.STANDARD,
        )
    )


def _version(db, framework, label: str = "1.0"):
    return _framework_svc(db, framework.tenant_id).create_version(
        framework.id, ComplianceFrameworkVersionCreate(version=label)
    )


def _activate_version(db, version):
    return _framework_svc(db, version.tenant_id).activate_version(version.id)


def _retire_version(db, version):
    return _framework_svc(db, version.tenant_id).retire_version(version.id)


def _requirement(
    db,
    version,
    code: str,
    applicability: ComplianceRequirementApplicability,
    *,
    reason: str | None = None,
):
    service = _requirement_svc(db, version.tenant_id)
    requirement = service.create_requirement(
        version.id,
        ComplianceRequirementCreate(
            code=code,
            title=f"Requirement {code}",
            requirement_text=f"Synthetic requirement text for {code}.",
            priority=ComplianceRequirementPriority.MEDIUM,
        ),
    )
    service.set_applicability(
        requirement.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=applicability,
            applicability_reason=reason,
        ),
    )
    return requirement


@pytest.fixture
def overview_state(db):
    """Known state: one active framework with an active and a retired
    version, one draft framework with a draft version, and one other tenant.
    """
    framework_service = _framework_svc(db)

    # Tenant A: active framework F1 with active version V1 (3 requirements).
    f1 = _framework(db, code="F1")
    framework_service.activate(f1.id)
    v1 = _activate_version(db, _version(db, f1, "1.0"))
    _requirement(db, v1, "V1-01", ComplianceRequirementApplicability.APPLICABLE)
    _requirement(db, v1, "V1-02", ComplianceRequirementApplicability.APPLICABLE)
    _requirement(db, v1, "V1-03", ComplianceRequirementApplicability.UNDER_REVIEW)

    # Tenant A: retired version V2 of F1 — its requirements are excluded.
    v2 = _version(db, f1, "2.0")
    _requirement(
        db,
        v2,
        "V2-01",
        ComplianceRequirementApplicability.NOT_APPLICABLE,
        reason="Not in scope for this organization.",
    )
    _requirement(db, v2, "V2-02", ComplianceRequirementApplicability.APPLICABLE)
    _activate_version(db, v2)
    _retire_version(db, v2)

    # Tenant A: draft framework F2 with a draft version — neither counts.
    f2 = _framework(db, code="F2")
    v3 = _version(db, f2, "0.1")
    _requirement(db, v3, "V3-01", ComplianceRequirementApplicability.APPLICABLE)

    # Other tenant: its own framework, active version and one requirement.
    other_framework = _framework(db, tenant_id=OTHER_TENANT, code="OTHER-1")
    _framework_svc(db, OTHER_TENANT).activate(other_framework.id)
    other_version = _activate_version(db, _version(db, other_framework, "1.0"))
    _requirement(
        db,
        other_version,
        "OTHER-01",
        ComplianceRequirementApplicability.APPLICABLE,
    )

    return {"framework_service": framework_service}


# --- overview ----------------------------------------------------------------


def test_overview_counts_active_frameworks_and_versions(db, overview_state):
    overview = overview_state["framework_service"].get_overview()

    assert overview.active_frameworks == 1
    assert overview.active_framework_versions == 1


def test_overview_requirement_metrics_scope_to_active_versions(db, overview_state):
    overview = overview_state["framework_service"].get_overview()

    # V1's three requirements only: V2 is retired and V3's version is draft.
    assert overview.total_requirements == 3
    assert overview.applicable_requirements == 2
    assert overview.under_review_requirements == 1
    assert overview.not_applicable_requirements == 0


def test_overview_excludes_other_tenant(db, overview_state):
    tenant_a = overview_state["framework_service"].get_overview()
    tenant_b = _framework_svc(db, OTHER_TENANT).get_overview()

    # Tenant B's rows never leak into tenant A's numbers.
    assert tenant_a.active_frameworks == 1
    assert tenant_a.active_framework_versions == 1
    assert tenant_a.total_requirements == 3
    assert tenant_a.applicable_requirements == 2
    assert tenant_a.under_review_requirements == 1
    assert tenant_a.not_applicable_requirements == 0

    assert tenant_b.active_frameworks == 1
    assert tenant_b.active_framework_versions == 1
    assert tenant_b.total_requirements == 1
    assert tenant_b.applicable_requirements == 1
    assert tenant_b.under_review_requirements == 0
    assert tenant_b.not_applicable_requirements == 0


def test_overview_empty_tenant_is_all_zeroes(db):
    overview = _framework_svc(db, uuid4()).get_overview()

    assert overview.active_frameworks == 0
    assert overview.active_framework_versions == 0
    assert overview.total_requirements == 0
    assert overview.applicable_requirements == 0
    assert overview.under_review_requirements == 0
    assert overview.not_applicable_requirements == 0
