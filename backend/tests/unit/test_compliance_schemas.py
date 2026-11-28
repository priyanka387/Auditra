"""Unit tests: RF-05 compliance framework/version/section/requirement schemas."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.compliance.enums import (
    ComplianceFrameworkType,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
)
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkFilter,
    ComplianceFrameworkResponse,
    ComplianceFrameworkUpdate,
    ComplianceFrameworkVersionCreate,
    ComplianceFrameworkVersionFilter,
    ComplianceFrameworkVersionUpdate,
    ComplianceOverviewResponse,
    ComplianceRequirementApplicabilityUpdate,
    ComplianceRequirementCreate,
    ComplianceRequirementFilter,
    ComplianceRequirementResponse,
    ComplianceRequirementSectionCreate,
    ComplianceRequirementSectionFilter,
    ComplianceRequirementUpdate,
)


def _framework_payload(**overrides):
    payload = {
        "name": "ISO/IEC 42001",
        "code": "iso-42001",
        "framework_type": "standard",
    }
    payload.update(overrides)
    return payload


def test_framework_create_requires_name_and_code():
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(code="iso-42001", framework_type="standard")
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(name="ISO/IEC 42001", framework_type="standard")
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(name="   ", code="iso-42001", framework_type="standard")
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(name="ISO/IEC 42001", code="   ", framework_type="standard")


def test_framework_create_normalizes_code():
    spaced = ComplianceFrameworkCreate(**_framework_payload(code="  iso-42001 "))
    assert spaced.code == "ISO-42001"
    dotted = ComplianceFrameworkCreate(**_framework_payload(code="a.5.1"))
    assert dotted.code == "A.5.1"


def test_framework_create_rejects_extra_and_status_fields():
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(**_framework_payload(status="active"))
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(**_framework_payload(tenant_id=str(uuid4())))


def test_framework_create_rejects_bogus_type():
    with pytest.raises(ValidationError):
        ComplianceFrameworkCreate(**_framework_payload(framework_type="regulation"))
    upper = ComplianceFrameworkCreate(**_framework_payload(framework_type="STANDARD"))
    assert upper.framework_type == ComplianceFrameworkType.STANDARD
    assert upper.framework_type == "standard"


def test_framework_update_is_partial_and_rejects_status():
    payload = ComplianceFrameworkUpdate(name="  ISO/IEC 42001  ")
    assert payload.name == "ISO/IEC 42001"
    assert payload.code is None
    assert payload.framework_type is None
    with pytest.raises(ValidationError):
        ComplianceFrameworkUpdate(status="active")


def test_version_create_rejects_inverted_dates():
    with pytest.raises(ValidationError):
        ComplianceFrameworkVersionCreate(
            version="2022",
            release_date=date(2027, 1, 15),
            effective_date=date(2026, 12, 1),
        )


def test_version_create_rejects_retirement_before_effective():
    with pytest.raises(ValidationError):
        ComplianceFrameworkVersionCreate(
            version="2022",
            effective_date=date(2026, 6, 1),
            retirement_date=date(2026, 1, 1),
        )


def test_version_create_accepts_single_dates():
    only_effective = ComplianceFrameworkVersionCreate(
        version="2022", effective_date=date(2026, 6, 1)
    )
    assert only_effective.effective_date == date(2026, 6, 1)
    assert only_effective.release_date is None
    only_release = ComplianceFrameworkVersionCreate(version="2022", release_date=date(2026, 1, 1))
    assert only_release.release_date == date(2026, 1, 1)
    assert only_release.effective_date is None


def test_version_update_rejects_version_label_and_status():
    with pytest.raises(ValidationError):
        ComplianceFrameworkVersionUpdate(version="v2.0")
    with pytest.raises(ValidationError):
        ComplianceFrameworkVersionUpdate(status="active")


def test_section_create_requires_code_and_name():
    with pytest.raises(ValidationError):
        ComplianceRequirementSectionCreate(name="Governance")
    with pytest.raises(ValidationError):
        ComplianceRequirementSectionCreate(code="a.5")
    with pytest.raises(ValidationError):
        ComplianceRequirementSectionCreate(code="   ", name="Governance")
    with pytest.raises(ValidationError):
        ComplianceRequirementSectionCreate(code="a.5", name="   ")


def test_section_create_normalizes_code_and_defaults_sort_order():
    payload = ComplianceRequirementSectionCreate(code=" a.5 ", name="Governance")
    assert payload.code == "A.5"
    assert payload.sort_order == 0
    assert payload.parent_section_id is None


def test_requirement_create_requires_code_title_requirement_text():
    base = {
        "code": "a.5.1",
        "title": "AI policy",
        "requirement_text": "The organization shall define an AI policy.",
    }
    for field in ("code", "title", "requirement_text"):
        missing = dict(base)
        missing.pop(field)
        with pytest.raises(ValidationError):
            ComplianceRequirementCreate(**missing)
        blank = dict(base)
        blank[field] = "   "
        with pytest.raises(ValidationError):
            ComplianceRequirementCreate(**blank)


def test_requirement_create_has_no_applicability_or_status_field():
    base = {
        "code": "a.5.1",
        "title": "AI policy",
        "requirement_text": "The organization shall define an AI policy.",
    }
    with pytest.raises(ValidationError):
        ComplianceRequirementCreate(**base, applicability="applicable")
    with pytest.raises(ValidationError):
        ComplianceRequirementCreate(**base, status="active")
    assert "applicability" not in ComplianceRequirementCreate.model_fields
    assert "status" not in ComplianceRequirementCreate.model_fields
    payload = ComplianceRequirementCreate(**base)
    assert payload.priority == ComplianceRequirementPriority.MEDIUM
    assert payload.priority == "medium"
    assert payload.section_id is None


def test_requirement_update_rejects_status_and_applicability():
    with pytest.raises(ValidationError):
        ComplianceRequirementUpdate(status="active")
    with pytest.raises(ValidationError):
        ComplianceRequirementUpdate(applicability="applicable")
    with pytest.raises(ValidationError):
        ComplianceRequirementUpdate(applicability_reason="because")


def test_applicability_not_applicable_requires_reason():
    for reason in (None, "", "   "):
        with pytest.raises(ValidationError):
            ComplianceRequirementApplicabilityUpdate(
                applicability="not_applicable", applicability_reason=reason
            )
    payload = ComplianceRequirementApplicabilityUpdate(
        applicability="not_applicable", applicability_reason="  Not in scope.  "
    )
    assert payload.applicability == ComplianceRequirementApplicability.NOT_APPLICABLE
    assert payload.applicability_reason == "Not in scope."


def test_applicability_applicable_and_under_review_accept_missing_reason():
    applicable = ComplianceRequirementApplicabilityUpdate(applicability="applicable")
    assert applicable.applicability == ComplianceRequirementApplicability.APPLICABLE
    assert applicable.applicability_reason is None
    under_review = ComplianceRequirementApplicabilityUpdate(applicability="under_review")
    assert under_review.applicability == ComplianceRequirementApplicability.UNDER_REVIEW
    assert under_review.applicability_reason is None


def test_filter_defaults():
    frameworks = ComplianceFrameworkFilter()
    assert frameworks.page == 1
    assert frameworks.page_size == 25
    assert frameworks.sort_by == "created_at"
    assert frameworks.sort_order == "desc"

    versions = ComplianceFrameworkVersionFilter()
    assert versions.page == 1
    assert versions.page_size == 25
    assert versions.sort_by == "created_at"
    assert versions.sort_order == "desc"

    requirements = ComplianceRequirementFilter()
    assert requirements.page == 1
    assert requirements.page_size == 25
    assert requirements.sort_by == "code"
    assert requirements.sort_order == "asc"

    sections = ComplianceRequirementSectionFilter()
    assert sections.page == 1
    assert sections.page_size == 25
    assert "sort_by" not in ComplianceRequirementSectionFilter.model_fields


def test_filter_accepts_unknown_sort_by():
    # The repository whitelist owns the 400 COMPLIANCE_QUERY_INVALID; the
    # schema must not reject unknown sort fields with a 422.
    assert ComplianceFrameworkFilter(sort_by="nope").sort_by == "nope"
    assert ComplianceFrameworkVersionFilter(sort_by="nope").sort_by == "nope"
    assert ComplianceRequirementFilter(sort_by="nope").sort_by == "nope"


def test_requirement_filter_normalizes_code():
    filters = ComplianceRequirementFilter(code="a.5.1")
    assert filters.code == "A.5.1"


def test_requirement_filter_rejects_blank_code():
    with pytest.raises(ValidationError):
        ComplianceRequirementFilter(code="   ")


def test_response_requires_timezone_aware_timestamps():
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    payload = {
        "id": uuid4(),
        "tenant_id": uuid4(),
        "framework_version_id": uuid4(),
        "section_id": None,
        "code": "A.5.1",
        "title": "AI policy",
        "requirement_text": "The organization shall define an AI policy.",
        "priority": "medium",
        "status": "draft",
        "applicability": "applicable",
        "created_at": aware,
        "updated_at": aware,
    }
    # deliberately naive to prove the response rejects timezone-naive timestamps
    naive = datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    with pytest.raises(ValidationError):
        ComplianceRequirementResponse(**{**payload, "created_at": naive})
    # a missing timestamp is a validation error, never an AttributeError
    with pytest.raises(ValidationError):
        ComplianceRequirementResponse(**{**payload, "created_at": None})
    response = ComplianceRequirementResponse(**payload)
    assert response.created_at == aware
    assert response.framework_name is None


def test_overview_response_defaults_to_zeroes():
    overview = ComplianceOverviewResponse()
    assert overview.active_frameworks == 0
    assert overview.active_framework_versions == 0
    assert overview.total_requirements == 0
    assert overview.applicable_requirements == 0
    assert overview.under_review_requirements == 0
    assert overview.not_applicable_requirements == 0


def test_framework_response_versions_default_empty():
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    response = ComplianceFrameworkResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        name="ISO/IEC 42001",
        code="ISO-42001",
        framework_type="standard",
        status="draft",
        created_at=aware,
        updated_at=aware,
    )
    assert response.versions == []
    assert response.current_version is None
    assert response.requirement_count == 0
