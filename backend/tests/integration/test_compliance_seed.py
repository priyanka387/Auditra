"""Integration tests: RF-05 synthetic compliance-framework seed.

The seed provisions one clearly synthetic AI governance framework per
tenant so the compliance screens have data on a fresh install. It is
idempotent on ``(tenant_id, code)`` and every title/statement is invented
for Auditra — no copyrighted standard text (spec §37).
"""

from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.core.config import settings
from app.modules.compliance.models import (
    ComplianceFramework,
    ComplianceFrameworkVersion,
    ComplianceRequirement,
)
from app.modules.compliance.seed import (
    AI_GOVERNANCE_FRAMEWORK_CODE,
    AI_GOVERNANCE_FRAMEWORK_NAME,
    seed_compliance_framework,
)

TENANT = settings.default_tenant_id


# --- helpers -----------------------------------------------------------------


def _framework(db, tenant_id: UUID) -> ComplianceFramework | None:
    return db.scalar(
        select(ComplianceFramework).where(
            ComplianceFramework.tenant_id == tenant_id,
            ComplianceFramework.code == AI_GOVERNANCE_FRAMEWORK_CODE,
        )
    )


def _version(db, framework: ComplianceFramework) -> ComplianceFrameworkVersion | None:
    return db.scalar(
        select(ComplianceFrameworkVersion).where(
            ComplianceFrameworkVersion.tenant_id == framework.tenant_id,
            ComplianceFrameworkVersion.framework_id == framework.id,
            ComplianceFrameworkVersion.version == "1.0",
        )
    )


def _requirements(db, version: ComplianceFrameworkVersion) -> list[ComplianceRequirement]:
    return list(
        db.scalars(
            select(ComplianceRequirement)
            .where(ComplianceRequirement.framework_version_id == version.id)
            .order_by(ComplianceRequirement.code)
        )
    )


def _count(db, model, *conditions) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


# --- seed --------------------------------------------------------------------


def test_seed_creates_synthetic_framework(db):
    inserted = seed_compliance_framework(db, TENANT)
    db.commit()

    assert inserted == 1

    framework = _framework(db, TENANT)
    assert framework is not None
    assert framework.name == AI_GOVERNANCE_FRAMEWORK_NAME
    assert framework.code == AI_GOVERNANCE_FRAMEWORK_CODE
    assert framework.status == "active"
    assert framework.framework_type == "internal"
    assert framework.publisher == "Auditra (synthetic)"
    assert framework.description

    version = _version(db, framework)
    assert version is not None
    assert version.status == "active"
    assert version.release_date == date(2026, 1, 1)
    assert version.effective_date == date(2026, 1, 1)

    requirements = _requirements(db, version)
    assert [requirement.code for requirement in requirements] == [
        "AI-GOV-01",
        "AI-GOV-02",
        "AI-GOV-03",
    ]
    assert [requirement.title for requirement in requirements] == [
        "AI Governance Policy",
        "AI Risk Assessment",
        "AI System Inventory",
    ]
    assert all(requirement.status == "active" for requirement in requirements)
    assert [requirement.applicability for requirement in requirements] == [
        "applicable",
        "applicable",
        "under_review",
    ]
    assert [requirement.priority for requirement in requirements] == [
        "high",
        "high",
        "medium",
    ]
    assert all(requirement.requirement_text for requirement in requirements)


def test_seed_is_idempotent(db):
    first = seed_compliance_framework(db, TENANT)
    db.commit()
    second = seed_compliance_framework(db, TENANT)
    db.commit()

    assert first == 1
    assert second == 0

    framework = _framework(db, TENANT)
    assert framework is not None
    version = _version(db, framework)
    assert version is not None

    assert _count(db, ComplianceFramework, ComplianceFramework.tenant_id == TENANT) == 1
    assert (
        _count(db, ComplianceFrameworkVersion, ComplianceFrameworkVersion.tenant_id == TENANT)
        == 1
    )
    assert (
        _count(db, ComplianceRequirement, ComplianceRequirement.tenant_id == TENANT) == 3
    )


def test_seed_is_per_tenant(db):
    other_tenant = uuid4()

    assert seed_compliance_framework(db, TENANT) == 1
    assert seed_compliance_framework(db, other_tenant) == 1
    db.commit()

    default_framework = _framework(db, TENANT)
    other_framework = _framework(db, other_tenant)
    assert default_framework is not None
    assert other_framework is not None
    assert default_framework.id != other_framework.id

    assert len(_requirements(db, _version(db, other_framework))) == 3
