"""Compliance domain enums and state machines (RF-05).

Framework types, lifecycle statuses, requirement applicability and
organizational priority are stored as lower-case strings behind
``StrEnum`` (repo convention), and each lifecycle is expressed as an
explicit transition map so services validate moves in one place
(Ruling 6). Requirement priority is deliberately separate from the
RF-03 risk severity (spec §7).
"""

from enum import StrEnum

__all__ = [
    "FRAMEWORK_TRANSITIONS",
    "REQUIREMENT_TRANSITIONS",
    "VERSION_TRANSITIONS",
    "ComplianceFrameworkStatus",
    "ComplianceFrameworkType",
    "ComplianceFrameworkVersionStatus",
    "ComplianceRequirementApplicability",
    "ComplianceRequirementPriority",
    "ComplianceRequirementStatus",
]


class ComplianceFrameworkType(StrEnum):
    """What kind of instrument a compliance framework is (spec §4)."""

    REGULATORY = "regulatory"
    STANDARD = "standard"
    CERTIFICATION = "certification"
    INTERNAL = "internal"
    CONTRACTUAL = "contractual"
    OTHER = "other"


class ComplianceFrameworkStatus(StrEnum):
    """Framework lifecycle (spec §4): draft → active → archived."""

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class ComplianceFrameworkVersionStatus(StrEnum):
    """Framework-version lifecycle (spec §5): draft → active → retired."""

    DRAFT = "draft"
    ACTIVE = "active"
    RETIRED = "retired"


class ComplianceRequirementStatus(StrEnum):
    """Requirement lifecycle (spec §7): draft → active → retired."""

    DRAFT = "draft"
    ACTIVE = "active"
    RETIRED = "retired"


class ComplianceRequirementApplicability(StrEnum):
    """Whether a requirement applies to the organization (spec §8)."""

    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    UNDER_REVIEW = "under_review"


class ComplianceRequirementPriority(StrEnum):
    """Organizational priority of a requirement (spec §7) — deliberately
    separate from the RF-03 risk severity: a critical regulatory
    requirement is not the same concept as a critical risk."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# RF-05 Ruling 6: forward-only state machines; terminals have no exits
# (no silent reopen — an explicit workflow would be needed for that).
FRAMEWORK_TRANSITIONS: dict[str, frozenset[str]] = {
    ComplianceFrameworkStatus.DRAFT: frozenset({ComplianceFrameworkStatus.ACTIVE}),
    ComplianceFrameworkStatus.ACTIVE: frozenset({ComplianceFrameworkStatus.ARCHIVED}),
    ComplianceFrameworkStatus.ARCHIVED: frozenset(),
}

VERSION_TRANSITIONS: dict[str, frozenset[str]] = {
    ComplianceFrameworkVersionStatus.DRAFT: frozenset({ComplianceFrameworkVersionStatus.ACTIVE}),
    ComplianceFrameworkVersionStatus.ACTIVE: frozenset({ComplianceFrameworkVersionStatus.RETIRED}),
    ComplianceFrameworkVersionStatus.RETIRED: frozenset(),
}

REQUIREMENT_TRANSITIONS: dict[str, frozenset[str]] = {
    ComplianceRequirementStatus.DRAFT: frozenset({ComplianceRequirementStatus.ACTIVE}),
    ComplianceRequirementStatus.ACTIVE: frozenset({ComplianceRequirementStatus.RETIRED}),
    ComplianceRequirementStatus.RETIRED: frozenset(),
}
