"""Compliance domain enums and state machines (RF-05, RF-06).

Framework types, lifecycle statuses, requirement applicability and
organizational priority are stored as lower-case strings behind
``StrEnum`` (repo convention), and each lifecycle is expressed as an
explicit transition map so services validate moves in one place
(Ruling 6). Requirement priority is deliberately separate from the
RF-03 risk severity (spec §7). RF-06 adds the control taxonomy
(specs §6–§16) and the control status machine.
"""

from enum import StrEnum

__all__ = [
    "CONTROL_TRANSITIONS",
    "FRAMEWORK_TRANSITIONS",
    "REQUIREMENT_TRANSITIONS",
    "VERSION_TRANSITIONS",
    "ComplianceControlFrequency",
    "ComplianceControlImplementationType",
    "ComplianceControlMappingCoverage",
    "ComplianceControlMappingType",
    "ComplianceControlStatus",
    "ComplianceControlType",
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


# --- RF-06 control management (spec §§6–16) --------------------------------


class ComplianceControlType(StrEnum):
    """What kind of control it is (spec §6)."""

    PREVENTIVE = "preventive"
    DETECTIVE = "detective"
    CORRECTIVE = "corrective"


class ComplianceControlImplementationType(StrEnum):
    """How the control is carried out (spec §7)."""

    MANUAL = "manual"
    AUTOMATED = "automated"
    HYBRID = "hybrid"


class ComplianceControlStatus(StrEnum):
    """Control lifecycle (spec §8): draft → active ⇄ inactive → retired."""

    DRAFT = "draft"
    ACTIVE = "active"
    INACTIVE = "inactive"
    RETIRED = "retired"


class ComplianceControlFrequency(StrEnum):
    """How often the control runs (spec §9)."""

    CONTINUOUS = "continuous"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUALLY = "annually"
    AD_HOC = "ad_hoc"


class ComplianceControlMappingType(StrEnum):
    """Whether a control primarily or only partly satisfies a
    requirement (spec §15)."""

    PRIMARY = "primary"
    SUPPORTING = "supporting"


class ComplianceControlMappingCoverage(StrEnum):
    """How much of a requirement one mapping covers (spec §16)."""

    FULL = "full"
    PARTIAL = "partial"


# RF-06 Ruling 6: draft activates; active and inactive are mutually
# reachable; both retire; retired is terminal (no silent reopen).
CONTROL_TRANSITIONS: dict[str, frozenset[str]] = {
    ComplianceControlStatus.DRAFT: frozenset({ComplianceControlStatus.ACTIVE}),
    ComplianceControlStatus.ACTIVE: frozenset(
        {ComplianceControlStatus.INACTIVE, ComplianceControlStatus.RETIRED}
    ),
    ComplianceControlStatus.INACTIVE: frozenset(
        {ComplianceControlStatus.ACTIVE, ComplianceControlStatus.RETIRED}
    ),
    ComplianceControlStatus.RETIRED: frozenset(),
}
