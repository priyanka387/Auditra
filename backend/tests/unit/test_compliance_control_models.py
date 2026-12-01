"""Unit tests: RF-06 control domain enums, transition map and models."""

import sqlalchemy as sa

from app.modules.audit.enums import EVENT_TYPE_PATTERN, AuditEventType
from app.modules.compliance.enums import (
    CONTROL_TRANSITIONS,
    ComplianceControlFrequency,
    ComplianceControlImplementationType,
    ComplianceControlMappingCoverage,
    ComplianceControlMappingType,
    ComplianceControlStatus,
    ComplianceControlType,
)
from app.modules.compliance.models import (
    ComplianceControl,
    ComplianceControlCategory,
    ComplianceControlRequirementMapping,
)


def test_control_enums():
    assert {value.value for value in ComplianceControlType} == {
        "preventive",
        "detective",
        "corrective",
    }
    assert {value.value for value in ComplianceControlImplementationType} == {
        "manual",
        "automated",
        "hybrid",
    }
    assert {value.value for value in ComplianceControlStatus} == {
        "draft",
        "active",
        "inactive",
        "retired",
    }
    assert {value.value for value in ComplianceControlFrequency} == {
        "continuous",
        "daily",
        "weekly",
        "monthly",
        "quarterly",
        "annually",
        "ad_hoc",
    }
    assert {value.value for value in ComplianceControlMappingType} == {"primary", "supporting"}
    assert {value.value for value in ComplianceControlMappingCoverage} == {"full", "partial"}

    for enum in (
        ComplianceControlType,
        ComplianceControlImplementationType,
        ComplianceControlStatus,
        ComplianceControlFrequency,
        ComplianceControlMappingType,
        ComplianceControlMappingCoverage,
    ):
        for member in enum:
            assert member.value == member.value.lower()


def test_control_transition_map():
    # RF-06 Ruling 6: draft → active; active ⇄ inactive; both retire;
    # retired is terminal.
    assert CONTROL_TRANSITIONS == {
        ComplianceControlStatus.DRAFT: frozenset({ComplianceControlStatus.ACTIVE}),
        ComplianceControlStatus.ACTIVE: frozenset(
            {ComplianceControlStatus.INACTIVE, ComplianceControlStatus.RETIRED}
        ),
        ComplianceControlStatus.INACTIVE: frozenset(
            {ComplianceControlStatus.ACTIVE, ComplianceControlStatus.RETIRED}
        ),
        ComplianceControlStatus.RETIRED: frozenset(),
    }
    assert CONTROL_TRANSITIONS[ComplianceControlStatus.RETIRED] == frozenset()
    assert CONTROL_TRANSITIONS[ComplianceControlStatus.DRAFT] == frozenset(
        {ComplianceControlStatus.ACTIVE}
    )


def test_control_audit_event_names_match_pattern():
    expected = {
        "COMPLIANCE_CONTROL_CREATED": "compliance.control_created",
        "COMPLIANCE_CONTROL_UPDATED": "compliance.control_updated",
        "COMPLIANCE_CONTROL_ACTIVATED": "compliance.control_activated",
        "COMPLIANCE_CONTROL_DEACTIVATED": "compliance.control_deactivated",
        "COMPLIANCE_CONTROL_RETIRED": "compliance.control_retired",
        "COMPLIANCE_CONTROL_CATEGORY_CREATED": "compliance.control_category_created",
        "COMPLIANCE_CONTROL_CATEGORY_UPDATED": "compliance.control_category_updated",
        "COMPLIANCE_CONTROL_CATEGORY_DELETED": "compliance.control_category_deleted",
        "COMPLIANCE_CONTROL_REQUIREMENT_MAPPED": "compliance.control_requirement_mapped",
        "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_UPDATED": (
            "compliance.control_requirement_mapping_updated"
        ),
        "COMPLIANCE_CONTROL_REQUIREMENT_UNMAPPED": "compliance.control_requirement_unmapped",
    }
    for member_name, value in expected.items():
        assert getattr(AuditEventType, member_name).value == value
        assert EVENT_TYPE_PATTERN.match(value)


def test_compliance_control_tables_shape():
    assert ComplianceControlCategory.__tablename__ == "compliance_control_categories"
    category_columns = {column.name for column in ComplianceControlCategory.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "code",
        "name",
        "description",
        "created_at",
        "updated_at",
    } <= category_columns
    # RF-06 spec §13: categories carry no created_by
    assert "created_by" not in category_columns

    assert ComplianceControl.__tablename__ == "compliance_controls"
    control_columns = {column.name for column in ComplianceControl.__table__.columns}
    assert {
        "id",
        "tenant_id",
        "code",
        "name",
        "description",
        "objective",
        "control_type",
        "implementation_type",
        "status",
        "owner",
        "frequency",
        "scope_description",
        "category_id",
        "created_by",
        "created_at",
        "updated_at",
    } <= control_columns
    # RF-06 ruling: the free-text field is scope_description, not scope
    assert "scope" not in control_columns

    assert (
        ComplianceControlRequirementMapping.__tablename__
        == "compliance_control_requirement_mappings"
    )
    mapping_columns = {
        column.name for column in ComplianceControlRequirementMapping.__table__.columns
    }
    assert {
        "id",
        "tenant_id",
        "control_id",
        "requirement_id",
        "mapping_type",
        "coverage",
        "rationale",
        "created_by",
        "created_at",
        "updated_at",
    } <= mapping_columns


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


def test_compliance_control_check_and_unique_constraints():
    control_checks = _checks(ComplianceControl)
    type_sql = control_checks["ck_compliance_controls_type"]
    for value in ("preventive", "detective", "corrective"):
        assert value in type_sql
    implementation_sql = control_checks["ck_compliance_controls_implementation"]
    for value in ("manual", "automated", "hybrid"):
        assert value in implementation_sql
    status_sql = control_checks["ck_compliance_controls_status"]
    for value in ("draft", "active", "inactive", "retired"):
        assert value in status_sql
    frequency_sql = control_checks["ck_compliance_controls_frequency"]
    assert "frequency IS NULL OR frequency IN" in frequency_sql
    for value in ("continuous", "daily", "weekly", "monthly", "quarterly", "annually", "ad_hoc"):
        assert value in frequency_sql

    mapping_checks = _checks(ComplianceControlRequirementMapping)
    mapping_type_sql = mapping_checks["ck_compliance_control_requirement_mappings_mapping_type"]
    for value in ("primary", "supporting"):
        assert value in mapping_type_sql
    coverage_sql = mapping_checks["ck_compliance_control_requirement_mappings_coverage"]
    for value in ("full", "partial"):
        assert value in coverage_sql

    assert _uniques(ComplianceControlCategory)["uq_compliance_control_categories_tenant_code"] == (
        "tenant_id",
        "code",
    )
    assert _uniques(ComplianceControl)["uq_compliance_controls_tenant_code"] == (
        "tenant_id",
        "code",
    )
    assert _uniques(ComplianceControlRequirementMapping)[
        "uq_compliance_control_requirement_mappings_tenant_ctrl_req"
    ] == ("tenant_id", "control_id", "requirement_id")

    expected_indexes = {
        ComplianceControlCategory: {
            "ix_compliance_control_categories_tenant",
        },
        ComplianceControl: {
            "ix_compliance_controls_tenant",
            "ix_compliance_controls_tenant_status",
            "ix_compliance_controls_tenant_type",
            "ix_compliance_controls_tenant_implementation",
            "ix_compliance_controls_tenant_owner",
            "ix_compliance_controls_category",
        },
        ComplianceControlRequirementMapping: {
            "ix_compliance_control_requirement_mappings_tenant",
            "ix_compliance_control_requirement_mappings_control",
            "ix_compliance_control_requirement_mappings_requirement",
            "ix_compliance_control_requirement_mappings_tenant_mapping_type",
            "ix_compliance_control_requirement_mappings_tenant_coverage",
        },
    }
    for model, names in expected_indexes.items():
        indexes = {index.name for index in model.__table__.indexes}
        assert names <= indexes, model.__tablename__

    # Every FK on the three RF-06 tables is RESTRICT: published history
    # is never deleted from under its children.
    for model in (
        ComplianceControlCategory,
        ComplianceControl,
        ComplianceControlRequirementMapping,
    ):
        for column in model.__table__.columns:
            if column.foreign_keys:
                for fk in column.foreign_keys:
                    assert fk.ondelete == "RESTRICT", (model.__tablename__, column.name)
