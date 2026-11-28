"""Idempotent seed for RF-05's synthetic compliance framework.

Provisions one clearly synthetic AI governance framework per tenant so the
compliance screens have data on a fresh install. Every title and statement
here is invented for Auditra — no copyrighted standard text (spec §37).
Identified by ``(tenant_id, code)`` so re-running the seed is
duplicate-free; the version and requirement unique constraints back the
rest.
"""

from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.compliance.enums import (
    ComplianceFrameworkStatus,
    ComplianceFrameworkType,
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
    ComplianceRequirementStatus,
)
from app.modules.compliance.models import (
    ComplianceFramework,
    ComplianceFrameworkVersion,
    ComplianceRequirement,
)

AI_GOVERNANCE_FRAMEWORK_NAME = "AI Governance Framework"
AI_GOVERNANCE_FRAMEWORK_CODE = "AI-GOV"
AI_GOVERNANCE_FRAMEWORK_DESCRIPTION = (
    "Synthetic AI governance framework seeded by Auditra for demonstration; "
    "it is not a reproduction of any external standard."
)

# (code, title, priority, applicability, requirement_text) — synthetic text
AI_GOVERNANCE_REQUIREMENTS: list[tuple[str, str, str, str, str]] = [
    (
        "AI-GOV-01",
        "AI Governance Policy",
        ComplianceRequirementPriority.HIGH.value,
        ComplianceRequirementApplicability.APPLICABLE.value,
        "Maintain a documented policy describing how the organization governs its AI systems.",
    ),
    (
        "AI-GOV-02",
        "AI Risk Assessment",
        ComplianceRequirementPriority.HIGH.value,
        ComplianceRequirementApplicability.APPLICABLE.value,
        "Assess the risks of each AI system before it is put into operation.",
    ),
    (
        "AI-GOV-03",
        "AI System Inventory",
        ComplianceRequirementPriority.MEDIUM.value,
        ComplianceRequirementApplicability.UNDER_REVIEW.value,
        "Keep an inventory of AI systems and the roles that own them.",
    ),
]


def seed_compliance_framework(db: Session, tenant_id: UUID) -> int:
    """Insert the synthetic framework for a tenant if absent.

    Returns 1 when created and 0 when ``(tenant_id, code)`` already exists;
    the unique constraint backs the idempotency.
    """
    existing = db.scalar(
        select(ComplianceFramework.id).where(
            ComplianceFramework.tenant_id == tenant_id,
            ComplianceFramework.code == AI_GOVERNANCE_FRAMEWORK_CODE,
        )
    )
    if existing is not None:
        return 0

    framework = ComplianceFramework(
        id=uuid4(),
        tenant_id=tenant_id,
        name=AI_GOVERNANCE_FRAMEWORK_NAME,
        code=AI_GOVERNANCE_FRAMEWORK_CODE,
        description=AI_GOVERNANCE_FRAMEWORK_DESCRIPTION,
        publisher="Auditra (synthetic)",
        framework_type=ComplianceFrameworkType.INTERNAL.value,
        status=ComplianceFrameworkStatus.ACTIVE.value,
    )
    db.add(framework)
    db.flush()

    version = ComplianceFrameworkVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        framework_id=framework.id,
        version="1.0",
        release_date=date(2026, 1, 1),
        effective_date=date(2026, 1, 1),
        status=ComplianceFrameworkVersionStatus.ACTIVE.value,
    )
    db.add(version)
    db.flush()

    for code, title, priority, applicability, requirement_text in AI_GOVERNANCE_REQUIREMENTS:
        db.add(
            ComplianceRequirement(
                id=uuid4(),
                tenant_id=tenant_id,
                framework_version_id=version.id,
                code=code,
                title=title,
                requirement_text=requirement_text,
                priority=priority,
                status=ComplianceRequirementStatus.ACTIVE.value,
                applicability=applicability,
            )
        )

    db.flush()
    return 1
