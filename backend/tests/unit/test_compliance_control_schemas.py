"""Unit tests: RF-06 control, category, mapping and coverage schemas."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.compliance.enums import (
    ComplianceControlFrequency,
    ComplianceControlImplementationType,
    ComplianceControlMappingCoverage,
    ComplianceControlMappingType,
    ComplianceControlStatus,
    ComplianceControlType,
)
from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCategoryResponse,
    ComplianceControlCategoryUpdate,
    ComplianceControlCreate,
    ComplianceControlFilter,
    ComplianceControlRequirementMappingCreate,
    ComplianceControlRequirementMappingFilter,
    ComplianceControlRequirementMappingResponse,
    ComplianceControlRequirementMappingUpdate,
    ComplianceControlResponse,
    ComplianceControlUpdate,
    ComplianceFrameworkResponse,
    ComplianceOverviewResponse,
    ComplianceRequirementControlFilter,
    ComplianceRequirementCoverageFilter,
    ComplianceRequirementCoverageItem,
    ComplianceRequirementResponse,
)


def _control_payload(**overrides):
    payload = {
        "code": "ai-ctrl-001",
        "name": "Prompt review gate",
        "objective": "Every production prompt is reviewed before release.",
    }
    payload.update(overrides)
    return payload


def test_control_create_requires_code_name_objective():
    with pytest.raises(ValidationError):
        ComplianceControlCreate(name="Gate", objective="Reviewed.")
    with pytest.raises(ValidationError):
        ComplianceControlCreate(code="AI-CTRL-001", objective="Reviewed.")
    with pytest.raises(ValidationError):
        ComplianceControlCreate(code="AI-CTRL-001", name="Gate")
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(code="   "))
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(name="   "))
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(objective="   "))


def test_control_create_normalizes_code():
    spaced = ComplianceControlCreate(**_control_payload(code=" ai-ctrl-001 "))
    assert spaced.code == "AI-CTRL-001"
    lower = ComplianceControlCreate(**_control_payload(code="gov-ctrl-002"))
    assert lower.code == "GOV-CTRL-002"


def test_control_create_rejects_extra_and_status_fields():
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(status="active"))
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(tenant_id=str(uuid4())))
    # Ruling 4: the field is `owner` (free text), never `owner_id`
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(owner_id=str(uuid4())))


def test_control_create_defaults():
    control = ComplianceControlCreate(**_control_payload())
    assert control.control_type == ComplianceControlType.PREVENTIVE
    assert control.control_type == "preventive"
    assert control.implementation_type == ComplianceControlImplementationType.MANUAL
    assert control.frequency is None
    assert control.owner is None
    assert control.scope_description is None
    assert control.category_id is None
    assert control.description is None


def test_control_create_rejects_bogus_enum_values():
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(control_type="technical"))
    with pytest.raises(ValidationError):
        ComplianceControlCreate(**_control_payload(frequency="sometimes"))
    upper_type = ComplianceControlCreate(**_control_payload(control_type="PREVENTIVE"))
    assert upper_type.control_type == ComplianceControlType.PREVENTIVE
    upper_frequency = ComplianceControlCreate(**_control_payload(frequency="QUARTERLY"))
    assert upper_frequency.frequency == ComplianceControlFrequency.QUARTERLY
    assert upper_frequency.frequency == "quarterly"


def test_control_update_is_partial_and_rejects_status():
    payload = ComplianceControlUpdate(name="  Prompt review gate  ")
    assert payload.name == "Prompt review gate"
    assert payload.code is None
    assert payload.objective is None
    with pytest.raises(ValidationError):
        ComplianceControlUpdate(status="active")


def test_control_update_permits_explicit_nulls():
    # Ruling 9: explicit nulls are real values applied with fields-set
    # semantics, distinct from "field absent".
    assert ComplianceControlUpdate(frequency=None).frequency is None
    assert ComplianceControlUpdate(owner=None).owner is None
    assert ComplianceControlUpdate(category_id=None).category_id is None


def test_category_create_requires_code_and_name():
    with pytest.raises(ValidationError):
        ComplianceControlCategoryCreate(name="Governance")
    with pytest.raises(ValidationError):
        ComplianceControlCategoryCreate(code="AI-GOV")
    with pytest.raises(ValidationError):
        ComplianceControlCategoryCreate(code="   ", name="Governance")
    with pytest.raises(ValidationError):
        ComplianceControlCategoryCreate(code="AI-GOV", name="   ")


def test_category_create_normalizes_code():
    category = ComplianceControlCategoryCreate(code=" ai-gov ", name="Governance")
    assert category.code == "AI-GOV"


def test_category_update_is_partial_and_rejects_extra():
    payload = ComplianceControlCategoryUpdate(name="  Governance  ")
    assert payload.name == "Governance"
    assert payload.code is None
    with pytest.raises(ValidationError):
        ComplianceControlCategoryUpdate(control_count=3)


def test_mapping_create_requires_requirement_id():
    with pytest.raises(ValidationError):
        ComplianceControlRequirementMappingCreate()
    mapping = ComplianceControlRequirementMappingCreate(requirement_id=uuid4())
    assert mapping.mapping_type == ComplianceControlMappingType.PRIMARY
    assert mapping.coverage == ComplianceControlMappingCoverage.FULL
    assert mapping.rationale is None


def test_mapping_create_rejects_bogus_enum_values():
    with pytest.raises(ValidationError):
        ComplianceControlRequirementMappingCreate(requirement_id=uuid4(), mapping_type="definitive")
    with pytest.raises(ValidationError):
        ComplianceControlRequirementMappingCreate(requirement_id=uuid4(), coverage="total")
    upper = ComplianceControlRequirementMappingCreate(
        requirement_id=uuid4(), mapping_type="PRIMARY", coverage="PARTIAL"
    )
    assert upper.mapping_type == ComplianceControlMappingType.PRIMARY
    assert upper.coverage == ComplianceControlMappingCoverage.PARTIAL


def test_mapping_update_only_accepts_type_coverage_rationale():
    with pytest.raises(ValidationError):
        ComplianceControlRequirementMappingUpdate(control_id=uuid4())
    with pytest.raises(ValidationError):
        ComplianceControlRequirementMappingUpdate(requirement_id=uuid4())
    partial = ComplianceControlRequirementMappingUpdate(coverage="partial")
    assert partial.coverage == ComplianceControlMappingCoverage.PARTIAL
    assert partial.mapping_type is None


def test_control_filter_defaults():
    filters = ComplianceControlFilter()
    assert filters.page == 1
    assert filters.page_size == 25
    assert filters.category_id is None
    assert filters.status is None
    assert filters.control_type is None
    assert filters.implementation_type is None
    assert filters.frequency is None
    assert filters.owner is None
    assert filters.framework_id is None
    assert filters.search is None
    assert filters.sort_by == "created_at"
    assert filters.sort_order == "desc"


def test_coverage_filter_defaults():
    filters = ComplianceRequirementCoverageFilter()
    assert filters.coverage is None
    assert filters.framework_id is None
    assert filters.framework_version_id is None
    assert filters.sort_by == "code"
    assert filters.sort_order == "asc"
    with pytest.raises(ValidationError):
        ComplianceRequirementCoverageFilter(coverage="everything")


def test_mapping_filter_defaults():
    control_centric = ComplianceControlRequirementMappingFilter()
    assert control_centric.page == 1
    assert control_centric.page_size == 25
    assert control_centric.framework_id is None
    assert control_centric.framework_version_id is None
    assert control_centric.mapping_type is None
    assert control_centric.coverage is None
    assert control_centric.sort_by == "created_at"
    assert control_centric.sort_order == "desc"

    # Ruling 17: a requirement belongs to exactly one framework version,
    # so the requirement-centric filter never carries framework fields.
    requirement_fields = set(ComplianceRequirementControlFilter.model_fields)
    assert "framework_id" not in requirement_fields
    assert "framework_version_id" not in requirement_fields
    requirement_centric = ComplianceRequirementControlFilter()
    assert requirement_centric.page == 1
    assert requirement_centric.page_size == 25
    assert requirement_centric.sort_by == "created_at"
    assert requirement_centric.sort_order == "desc"


def test_response_requires_timezone_aware_timestamps():
    naive = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC).replace(tzinfo=None)
    aware = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    with pytest.raises(ValidationError):
        ComplianceControlResponse(
            id=uuid4(),
            tenant_id=uuid4(),
            code="AI-CTRL-001",
            name="Gate",
            objective="Reviewed.",
            control_type=ComplianceControlType.PREVENTIVE,
            implementation_type=ComplianceControlImplementationType.MANUAL,
            status=ComplianceControlStatus.DRAFT,
            created_at=naive,
            updated_at=aware,
        )


def test_coverage_and_overview_defaults_to_zeroes():
    item = ComplianceRequirementCoverageItem(
        requirement_id=uuid4(),
        requirement_code="ISO-42001-A.5.1",
        requirement_title="AI policy",
        requirement_status="active",
        framework_id=uuid4(),
    )
    assert item.mapped_controls == 0
    assert item.primary_controls == 0
    assert item.supporting_controls == 0
    assert item.coverage == "unmapped"

    overview = ComplianceOverviewResponse()
    assert overview.total_controls == 0
    assert overview.active_controls == 0
    assert overview.mapped_requirements == 0
    assert overview.unmapped_requirements == 0
    assert overview.partially_covered_requirements == 0
    assert overview.controls_without_mappings == 0

    requirement = ComplianceRequirementResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        framework_version_id=uuid4(),
        section_id=None,
        code="A.5.1",
        title="AI policy",
        requirement_text="The org shall maintain an AI policy.",
        priority="high",
        status="active",
        applicability="applicable",
        created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
    )
    assert requirement.mapped_control_count == 0
    assert requirement.primary_control_count == 0
    assert requirement.supporting_control_count == 0
    assert requirement.full_coverage_count == 0
    assert requirement.partial_coverage_count == 0
    assert requirement.coverage == "unmapped"

    control = ComplianceControlResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        code="AI-CTRL-001",
        name="Gate",
        objective="Reviewed.",
        control_type=ComplianceControlType.PREVENTIVE,
        implementation_type=ComplianceControlImplementationType.MANUAL,
        status=ComplianceControlStatus.DRAFT,
        created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
    )
    assert control.category_code is None
    assert control.category_name is None
    assert control.mapped_requirements == 0
    assert control.primary_mappings == 0
    assert control.supporting_mappings == 0
    assert control.frameworks_covered == 0

    category = ComplianceControlCategoryResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        code="AI-GOV",
        name="Governance",
        created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
    )
    assert category.control_count == 0

    mapping = ComplianceControlRequirementMappingResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        control_id=uuid4(),
        requirement_id=uuid4(),
        mapping_type=ComplianceControlMappingType.PRIMARY,
        coverage=ComplianceControlMappingCoverage.FULL,
        created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
    )
    # direction-dependent labels default to None (route builder fills them)
    assert mapping.requirement_code is None
    assert mapping.framework_name is None
    assert mapping.control_code is None
    assert mapping.control_owner is None

    framework = ComplianceFrameworkResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        name="ISO/IEC 42001",
        code="ISO-42001",
        framework_type="standard",
        status="active",
        created_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
    )
    assert framework.mapped_requirement_count == 0
    assert framework.unmapped_requirement_count == 0
