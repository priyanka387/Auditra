"""Unit tests: RF-05 compliance framework domain models and enums."""

import sqlalchemy as sa

from app.modules.audit.enums import EVENT_TYPE_PATTERN, AuditEventType
from app.modules.compliance.enums import (
    FRAMEWORK_TRANSITIONS,
    REQUIREMENT_TRANSITIONS,
    VERSION_TRANSITIONS,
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
    ComplianceRequirementSection,
)


def test_framework_enums():
    assert {value.value for value in ComplianceFrameworkType} == {
        "regulatory",
        "standard",
        "certification",
        "internal",
        "contractual",
        "other",
    }
    assert {value.value for value in ComplianceFrameworkStatus} == {
        "draft",
        "active",
        "archived",
    }
    assert {value.value for value in ComplianceFrameworkVersionStatus} == {
        "draft",
        "active",
        "retired",
    }
    assert {value.value for value in ComplianceRequirementStatus} == {
        "draft",
        "active",
        "retired",
    }
    assert {value.value for value in ComplianceRequirementApplicability} == {
        "applicable",
        "not_applicable",
        "under_review",
    }
    assert {value.value for value in ComplianceRequirementPriority} == {
        "low",
        "medium",
        "high",
        "critical",
    }

    for enum in (
        ComplianceFrameworkType,
        ComplianceFrameworkStatus,
        ComplianceFrameworkVersionStatus,
        ComplianceRequirementStatus,
        ComplianceRequirementApplicability,
        ComplianceRequirementPriority,
    ):
        for member in enum:
            assert member.value == member.value.lower()


def test_transition_maps():
    assert FRAMEWORK_TRANSITIONS == {
        ComplianceFrameworkStatus.DRAFT: frozenset({ComplianceFrameworkStatus.ACTIVE}),
        ComplianceFrameworkStatus.ACTIVE: frozenset({ComplianceFrameworkStatus.ARCHIVED}),
        ComplianceFrameworkStatus.ARCHIVED: frozenset(),
    }
    assert VERSION_TRANSITIONS == {
        ComplianceFrameworkVersionStatus.DRAFT: frozenset(
            {ComplianceFrameworkVersionStatus.ACTIVE}
        ),
        ComplianceFrameworkVersionStatus.ACTIVE: frozenset(
            {ComplianceFrameworkVersionStatus.RETIRED}
        ),
        ComplianceFrameworkVersionStatus.RETIRED: frozenset(),
    }
    assert REQUIREMENT_TRANSITIONS == {
        ComplianceRequirementStatus.DRAFT: frozenset({ComplianceRequirementStatus.ACTIVE}),
        ComplianceRequirementStatus.ACTIVE: frozenset({ComplianceRequirementStatus.RETIRED}),
        ComplianceRequirementStatus.RETIRED: frozenset(),
    }


def test_compliance_audit_event_names_match_pattern():
    expected = {
        "COMPLIANCE_FRAMEWORK_CREATED": "compliance.framework_created",
        "COMPLIANCE_FRAMEWORK_UPDATED": "compliance.framework_updated",
        "COMPLIANCE_FRAMEWORK_ACTIVATED": "compliance.framework_activated",
        "COMPLIANCE_FRAMEWORK_ARCHIVED": "compliance.framework_archived",
        "COMPLIANCE_FRAMEWORK_VERSION_CREATED": "compliance.framework_version_created",
        "COMPLIANCE_FRAMEWORK_VERSION_UPDATED": "compliance.framework_version_updated",
        "COMPLIANCE_FRAMEWORK_VERSION_ACTIVATED": "compliance.framework_version_activated",
        "COMPLIANCE_FRAMEWORK_VERSION_RETIRED": "compliance.framework_version_retired",
        "COMPLIANCE_REQUIREMENT_SECTION_CREATED": "compliance.requirement_section_created",
        "COMPLIANCE_REQUIREMENT_SECTION_UPDATED": "compliance.requirement_section_updated",
        "COMPLIANCE_REQUIREMENT_SECTION_DELETED": "compliance.requirement_section_deleted",
        "COMPLIANCE_REQUIREMENT_CREATED": "compliance.requirement_created",
        "COMPLIANCE_REQUIREMENT_UPDATED": "compliance.requirement_updated",
        "COMPLIANCE_REQUIREMENT_ACTIVATED": "compliance.requirement_activated",
        "COMPLIANCE_REQUIREMENT_RETIRED": "compliance.requirement_retired",
        "COMPLIANCE_REQUIREMENT_APPLICABILITY_CHANGED": (
            "compliance.requirement_applicability_changed"
        ),
    }
    for member_name, value in expected.items():
        assert getattr(AuditEventType, member_name).value == value
        assert EVENT_TYPE_PATTERN.match(value)


def test_compliance_tables_shape():
    assert ComplianceFramework.__tablename__ == "compliance_frameworks"
    framework_columns = {column.name for column in ComplianceFramework.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "name",
        "code",
        "description",
        "publisher",
        "framework_type",
        "status",
        "website_url",
        "created_by",
        "created_at",
        "updated_at",
    } <= framework_columns

    assert ComplianceFrameworkVersion.__tablename__ == "compliance_framework_versions"
    version_columns = {column.name for column in ComplianceFrameworkVersion.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "framework_id",
        "version",
        "release_date",
        "effective_date",
        "retirement_date",
        "status",
        "description",
        "created_by",
        "created_at",
        "updated_at",
    } <= version_columns

    assert ComplianceRequirementSection.__tablename__ == "compliance_requirement_sections"
    section_columns = {column.name for column in ComplianceRequirementSection.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "framework_version_id",
        "parent_section_id",
        "code",
        "name",
        "description",
        "sort_order",
        "created_at",
        "updated_at",
    } <= section_columns
    # RF-05 spec §6: sections carry no created_by
    assert "created_by" not in section_columns

    assert ComplianceRequirement.__tablename__ == "compliance_requirements"
    requirement_columns = {column.name for column in ComplianceRequirement.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "framework_version_id",
        "section_id",
        "code",
        "title",
        "description",
        "requirement_text",
        "guidance",
        "priority",
        "status",
        "applicability",
        "applicability_reason",
        "created_by",
        "created_at",
        "updated_at",
    } <= requirement_columns


def _sql_of(constraint: sa.CheckConstraint) -> str:
    return constraint.sqltext if isinstance(constraint.sqltext, str) else constraint.sqltext.text


def _checks(model: type) -> dict[str, str]:
    return {
        constraint.name: _sql_of(constraint)
        for constraint in model.__table__.constraints
        if isinstance(constraint, sa.CheckConstraint)
    }


def _uniques(model: type) -> dict[str, tuple[str, ...]]:
    return {
        constraint.name: tuple(constraint.columns.keys())
        for constraint in model.__table__.constraints
        if isinstance(constraint, sa.UniqueConstraint)
    }


def test_compliance_check_and_unique_constraints():
    framework_checks = _checks(ComplianceFramework)
    type_sql = framework_checks["ck_compliance_frameworks_type"]
    for value in ("regulatory", "standard", "certification", "internal", "contractual", "other"):
        assert value in type_sql
    status_sql = framework_checks["ck_compliance_frameworks_status"]
    for value in ("draft", "active", "archived"):
        assert value in status_sql

    version_checks = _checks(ComplianceFrameworkVersion)
    version_status_sql = version_checks["ck_compliance_framework_versions_status"]
    for value in ("draft", "active", "retired"):
        assert value in version_status_sql
    dates_sql = version_checks["ck_compliance_framework_versions_dates"]
    for column in ("release_date", "effective_date", "retirement_date"):
        assert column in dates_sql
    assert "<=" in dates_sql

    requirement_checks = _checks(ComplianceRequirement)
    priority_sql = requirement_checks["ck_compliance_requirements_priority"]
    for value in ("low", "medium", "high", "critical"):
        assert value in priority_sql
    requirement_status_sql = requirement_checks["ck_compliance_requirements_status"]
    for value in ("draft", "active", "retired"):
        assert value in requirement_status_sql
    applicability_sql = requirement_checks["ck_compliance_requirements_applicability"]
    for value in ("applicable", "not_applicable", "under_review"):
        assert value in applicability_sql
    # RF-05 spec §19 DB backstop: a not-applicable requirement keeps why
    assert requirement_checks["ck_compliance_requirements_applicability_reason"] == (
        "applicability <> 'not_applicable' OR applicability_reason IS NOT NULL"
    )

    assert _uniques(ComplianceFramework)["uq_compliance_frameworks_tenant_code"] == (
        "tenant_id",
        "code",
    )
    assert _uniques(ComplianceFrameworkVersion)[
        "uq_compliance_framework_versions_framework_version"
    ] == ("framework_id", "version")
    assert _uniques(ComplianceRequirementSection)[
        "uq_compliance_requirement_sections_version_code"
    ] == ("framework_version_id", "code")
    assert _uniques(ComplianceRequirement)["uq_compliance_requirements_version_code"] == (
        "framework_version_id",
        "code",
    )

    expected_indexes = {
        ComplianceFramework: {
            "ix_compliance_frameworks_tenant",
            "ix_compliance_frameworks_tenant_status",
            "ix_compliance_frameworks_tenant_type",
            "ix_compliance_frameworks_tenant_publisher",
        },
        ComplianceFrameworkVersion: {
            "ix_compliance_framework_versions_tenant",
            "ix_compliance_framework_versions_tenant_framework",
            "ix_compliance_framework_versions_tenant_status",
            "ix_compliance_framework_versions_tenant_effective",
        },
        ComplianceRequirementSection: {
            "ix_compliance_requirement_sections_tenant",
            "ix_compliance_requirement_sections_version",
            "ix_compliance_requirement_sections_parent",
        },
        ComplianceRequirement: {
            "ix_compliance_requirements_tenant",
            "ix_compliance_requirements_version",
            "ix_compliance_requirements_section",
            "ix_compliance_requirements_tenant_status",
            "ix_compliance_requirements_tenant_applicability",
            "ix_compliance_requirements_tenant_priority",
        },
    }
    for model, names in expected_indexes.items():
        indexes = {index.name for index in model.__table__.indexes}
        assert names <= indexes, model.__tablename__
