"""Integration tests: RF-05 requirements — CRUD, lifecycle, applicability, filters.

Covers Ruling 8's birth state (``draft`` / ``under_review``, applicability
set only through the dedicated workflow), the forward-only lifecycle
(Ruling 6, retired rows stay readable), Ruling 16's explicit-null section
detach, spec §21 filters/sort/search, tenant isolation on every read and
mutation, the per-version unique code (spec §9), Ruling 9's scoped section
resolution (cross-tenant, cross-version and nonexistent are one 400), and
the spec §19 DB backstop for ``not_applicable`` without a reason.
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.enums import (
    ComplianceFrameworkType,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
)
from app.modules.compliance.errors import (
    ComplianceFrameworkVersionNotFoundError,
    ComplianceRequirementNotFoundError,
    DuplicateComplianceRequirementError,
    InvalidComplianceQueryError,
    InvalidComplianceRequirementSectionError,
    InvalidComplianceRequirementStatusError,
)
from app.modules.compliance.models import ComplianceRequirement
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementApplicabilityUpdate,
    ComplianceRequirementCreate,
    ComplianceRequirementFilter,
    ComplianceRequirementSectionCreate,
    ComplianceRequirementUpdate,
)
from app.modules.compliance.service import (
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _svc(db, tenant: UUID | None = None) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-compliance-requirement-01",
        actor=None,
    )


def _framework_svc(db, tenant: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-compliance-requirement-01",
        actor=None,
    )


def _framework(db, tenant: UUID | None = None, code: str = "ISO-42001"):
    return _framework_svc(db, tenant).create(
        ComplianceFrameworkCreate(
            name="ISO/IEC 42001",
            code=code,
            framework_type=ComplianceFrameworkType.STANDARD,
        )
    )


def _version(db, framework, label: str = "1.0"):
    return _framework_svc(db, framework.tenant_id).create_version(
        framework.id, ComplianceFrameworkVersionCreate(version=label)
    )


def _section_payload(code: str, name: str, **overrides) -> ComplianceRequirementSectionCreate:
    payload = {"code": code, "name": name}
    payload.update(overrides)
    return ComplianceRequirementSectionCreate(**payload)


def _payload(
    code: str,
    title: str,
    requirement_text: str,
    **overrides,
) -> ComplianceRequirementCreate:
    payload = {"code": code, "title": title, "requirement_text": requirement_text}
    payload.update(overrides)
    return ComplianceRequirementCreate(**payload)


def _requirement_events(db, requirement_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_requirement",
            AuditEvent.resource_id == str(requirement_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _requirement_event_types(db, requirement_id: UUID) -> list[str]:
    return [event.event_type for event in _requirement_events(db, requirement_id)]


def _retire(service: ComplianceRequirementService, requirement: ComplianceRequirement):
    service.activate_requirement(requirement.id)
    return service.retire_requirement(requirement.id)


@pytest.fixture
def framework(db):
    return _framework(db)


@pytest.fixture
def version(db, framework):
    """An active version — the normal context requirements are authored in."""
    version = _version(db, framework)
    return _framework_svc(db).activate_version(version.id)


@pytest.fixture
def sections(db, version):
    service = _svc(db)
    return (
        service.create_section(version.id, _section_payload("a.5", "Scope")),
        service.create_section(version.id, _section_payload("a.6", "Governance")),
    )


@pytest.fixture
def other_version(db):
    framework = _framework(db, tenant=OTHER_TENANT, code="OTHER-42001")
    return _version(db, framework)


# --- create ------------------------------------------------------------------


def test_create_requirement_birth_state_with_audit(db, version, sections):
    section_a5, _ = sections

    requirement = _svc(db).create_requirement(
        version.id,
        _payload(
            "a.5.1",
            "AI policy",
            "The organization shall establish an AI policy.",
            section_id=section_a5.id,
        ),
    )

    assert requirement.status == "draft"
    assert requirement.applicability == "under_review"
    assert requirement.applicability_reason is None
    assert requirement.priority == "medium"
    assert requirement.code == "A.5.1"
    assert requirement.section_id == section_a5.id
    assert requirement.framework_version_id == version.id
    assert requirement.tenant_id == TENANT
    assert requirement.created_by is None
    assert requirement.created_at.tzinfo is not None

    events = _requirement_events(db, requirement.id)
    assert [event.event_type for event in events] == ["compliance.requirement_created"]
    event = events[0]
    assert event.resource_type == "compliance_requirement"
    assert event.metadata_["framework_version_id"] == str(version.id)
    assert event.metadata_["section_id"] == str(section_a5.id)
    assert event.after_state["status"] == "draft"
    assert event.after_state["applicability"] == "under_review"


def test_create_requirement_required_fields(db, version):
    with pytest.raises(ValidationError):
        ComplianceRequirementCreate(code="a.5.1", title="   ", requirement_text="Text")
    with pytest.raises(ValidationError):
        ComplianceRequirementCreate(code="a.5.1", title="Title", requirement_text="   ")

    requirement = _svc(db).create_requirement(
        version.id,
        _payload(" a.5.1 ", "AI policy", "The organization shall establish an AI policy."),
    )
    assert requirement.code == "A.5.1"


def test_create_requirement_duplicate_code_within_version_409(db, version):
    service = _svc(db)
    service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )

    with pytest.raises(DuplicateComplianceRequirementError) as exc:
        service.create_requirement(
            version.id, _payload("A.5.1", "AI policy again", "A second statement.")
        )
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_DUPLICATE"
    assert exc.value.http_status == 409


def test_create_requirement_same_code_other_version_allowed(db, framework, version):
    second = _version(db, framework, "2.0")
    service = _svc(db)

    service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    requirement = service.create_requirement(
        second.id, _payload("a.5.1", "AI policy 2.0", "The organization shall establish an AI policy.")
    )

    assert requirement.framework_version_id == second.id
    assert requirement.code == "A.5.1"


def test_create_requirement_section_must_match_version_400(db, framework, version, other_version):
    second = _version(db, framework, "2.0")
    foreign_section = _svc(db).create_section(
        second.id, _section_payload("a.5", "Scope 2.0")
    )
    cross_tenant_section = _svc(db, OTHER_TENANT).create_section(
        other_version.id, _section_payload("a.5", "Other tenant scope")
    )
    service = _svc(db)

    errors = []
    for section_id in (foreign_section.id, cross_tenant_section.id, uuid4()):
        with pytest.raises(InvalidComplianceRequirementSectionError) as exc:
            service.create_requirement(
                version.id,
                _payload(
                    "a.5.1",
                    "AI policy",
                    "The organization shall establish an AI policy.",
                    section_id=section_id,
                ),
            )
        errors.append(exc.value)

    # Ruling 9: same code and message — the response cannot leak existence.
    assert {error.code for error in errors} == {"COMPLIANCE_REQUIREMENT_SECTION_INVALID"}
    assert {str(error) for error in errors} == {str(errors[0])}
    assert all(error.http_status == 400 for error in errors)

    _, total = service.list_requirements(version.id, ComplianceRequirementFilter())
    assert total == 0


def test_create_requirement_without_section_allowed(db, version):
    requirement = _svc(db).create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )

    assert requirement.section_id is None
    assert _requirement_events(db, requirement.id)[0].metadata_["section_id"] is None


def test_create_requirement_unknown_version_404(db):
    with pytest.raises(ComplianceFrameworkVersionNotFoundError) as exc:
        _svc(db).create_requirement(
            uuid4(), _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
        )
    assert exc.value.http_status == 404


def test_create_requirement_cross_tenant_version_404(db, other_version):
    with pytest.raises(ComplianceFrameworkVersionNotFoundError) as exc:
        _svc(db).create_requirement(
            other_version.id,
            _payload("a.5.1", "AI policy", "The organization shall establish an AI policy."),
        )
    assert exc.value.http_status == 404

    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        _svc(db).list_requirements(other_version.id, ComplianceRequirementFilter())


# --- list --------------------------------------------------------------------


def test_list_requirements_filters_and_search(db, version, sections):
    section_a5, section_a6 = sections
    service = _svc(db)

    draft = service.create_requirement(
        version.id,
        _payload(
            "a.5.1",
            "AI policy",
            "The organization shall establish an AI policy.",
            priority=ComplianceRequirementPriority.HIGH,
            section_id=section_a5.id,
        ),
    )
    applicable = service.create_requirement(
        version.id,
        _payload(
            "a.5.2",
            "AI risk assessment",
            "The organization shall assess AI risks.",
            priority=ComplianceRequirementPriority.MEDIUM,
            section_id=section_a5.id,
        ),
    )
    not_applicable = service.create_requirement(
        version.id,
        _payload(
            "a.6.1",
            "Human oversight",
            "AI systems shall remain under human oversight.",
            priority=ComplianceRequirementPriority.CRITICAL,
            section_id=section_a6.id,
        ),
    )
    service.activate_requirement(applicable.id)
    service.set_applicability(
        applicable.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.APPLICABLE
        ),
    )
    service.activate_requirement(not_applicable.id)
    service.set_applicability(
        not_applicable.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.NOT_APPLICABLE,
            applicability_reason="No high-risk AI systems in scope.",
        ),
    )

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(status="active")
    )
    assert total == 2
    assert {item.id for item in items} == {applicable.id, not_applicable.id}

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(priority="high")
    )
    assert total == 1
    assert items[0].id == draft.id

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(applicability="not_applicable")
    )
    assert total == 1
    assert items[0].id == not_applicable.id

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(code="a.5.1")
    )
    assert total == 1
    assert items[0].id == draft.id

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(search="AI policy")
    )
    assert total == 1
    assert items[0].id == draft.id

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(search="shall establish")
    )
    assert total == 1
    assert items[0].id == draft.id

    items, total = service.list_requirements(version.id, ComplianceRequirementFilter())
    assert total == 3
    assert [item.code for item in items] == ["A.5.1", "A.5.2", "A.6.1"]

    items, total = service.list_requirements(
        version.id, ComplianceRequirementFilter(section_id=section_a5.id)
    )
    assert total == 2
    assert {item.id for item in items} == {draft.id, applicable.id}

    with pytest.raises(InvalidComplianceQueryError) as exc:
        service.list_requirements(
            version.id, ComplianceRequirementFilter.model_construct(sort_by="bogus")
        )
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400


# --- lifecycle ---------------------------------------------------------------


def test_requirement_lifecycle_activate_retire_with_audit(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )

    activated = service.activate_requirement(requirement.id)
    assert activated.status == "active"

    retired = service.retire_requirement(requirement.id)
    assert retired.status == "retired"

    # Retired rows stay readable (spec §18).
    assert service.get_requirement(requirement.id).status == "retired"
    items, total = service.list_requirements(version.id, ComplianceRequirementFilter())
    assert total == 1
    assert items[0].id == requirement.id

    events = _requirement_events(db, requirement.id)
    assert [event.event_type for event in events] == [
        "compliance.requirement_created",
        "compliance.requirement_activated",
        "compliance.requirement_retired",
    ]
    activation = events[1]
    assert activation.before_state["status"] == "draft"
    assert activation.after_state["status"] == "active"
    assert activation.changed_fields == ["status"]
    retirement = events[2]
    assert retirement.before_state["status"] == "active"
    assert retirement.after_state["status"] == "retired"
    assert retirement.changed_fields == ["status"]


def test_activate_retired_requirement_409(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    _retire(service, requirement)
    events_before = len(_requirement_events(db, requirement.id))

    with pytest.raises(InvalidComplianceRequirementStatusError) as exc:
        service.activate_requirement(requirement.id)
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    assert exc.value.http_status == 409

    db.refresh(requirement)
    assert requirement.status == "retired"
    assert len(_requirement_events(db, requirement.id)) == events_before


def test_retire_draft_requirement_409(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    events_before = len(_requirement_events(db, requirement.id))

    with pytest.raises(InvalidComplianceRequirementStatusError) as exc:
        service.retire_requirement(requirement.id)
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    assert exc.value.http_status == 409

    db.refresh(requirement)
    assert requirement.status == "draft"
    assert len(_requirement_events(db, requirement.id)) == events_before


def test_patch_retired_requirement_409(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    _retire(service, requirement)
    events_before = len(_requirement_events(db, requirement.id))

    with pytest.raises(InvalidComplianceRequirementStatusError) as exc:
        service.update_requirement(
            requirement.id, ComplianceRequirementUpdate(title="Hijacked")
        )
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    assert exc.value.http_status == 409

    db.refresh(requirement)
    assert requirement.title == "AI policy"
    assert requirement.status == "retired"
    assert len(_requirement_events(db, requirement.id)) == events_before


# --- applicability -----------------------------------------------------------


def test_set_applicability_not_applicable_requires_reason(db, version):
    with pytest.raises(ValidationError):
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.NOT_APPLICABLE
        )

    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    updated = service.set_applicability(
        requirement.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.NOT_APPLICABLE,
            applicability_reason="No high-risk AI systems in scope.",
        ),
    )

    assert updated.applicability == "not_applicable"
    assert updated.applicability_reason == "No high-risk AI systems in scope."


def test_set_applicability_not_applicable_persists_reason(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    reason = "Not applicable: no customer-facing AI."

    updated = service.set_applicability(
        requirement.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.NOT_APPLICABLE,
            applicability_reason=reason,
        ),
    )

    assert updated.applicability == "not_applicable"
    assert updated.applicability_reason == reason
    db.refresh(requirement)
    assert requirement.applicability_reason == reason

    events = _requirement_events(db, requirement.id)
    assert [event.event_type for event in events] == [
        "compliance.requirement_created",
        "compliance.requirement_applicability_changed",
    ]
    event = events[-1]
    assert "compliance.requirement_updated" not in [
        item.event_type for item in events
    ]
    assert event.changed_fields == ["applicability", "applicability_reason"]
    assert event.before_state["applicability"] == "under_review"
    assert event.before_state["applicability_reason"] is None
    assert event.after_state["applicability"] == "not_applicable"
    assert event.after_state["applicability_reason"] == reason


def test_set_applicability_clears_reason_on_applicable(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    service.set_applicability(
        requirement.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.NOT_APPLICABLE,
            applicability_reason="Out of scope.",
        ),
    )

    cleared = service.set_applicability(
        requirement.id,
        ComplianceRequirementApplicabilityUpdate(
            applicability=ComplianceRequirementApplicability.APPLICABLE
        ),
    )

    assert cleared.applicability == "applicable"
    assert cleared.applicability_reason is None
    db.refresh(requirement)
    assert requirement.applicability == "applicable"
    assert requirement.applicability_reason is None


def test_set_applicability_on_retired_requirement_409(db, version):
    service = _svc(db)
    requirement = service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    _retire(service, requirement)
    events_before = len(_requirement_events(db, requirement.id))

    with pytest.raises(InvalidComplianceRequirementStatusError) as exc:
        service.set_applicability(
            requirement.id,
            ComplianceRequirementApplicabilityUpdate(
                applicability=ComplianceRequirementApplicability.APPLICABLE
            ),
        )
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    assert exc.value.http_status == 409

    db.refresh(requirement)
    assert requirement.applicability == "under_review"
    assert len(_requirement_events(db, requirement.id)) == events_before


def test_db_check_rejects_null_reason(db, version):
    db.add(
        ComplianceRequirement(
            tenant_id=TENANT,
            framework_version_id=version.id,
            code="DB-CHECK",
            title="Bad row",
            requirement_text="A direct insert bypasses the schema.",
            applicability="not_applicable",
            applicability_reason=None,
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# --- update ------------------------------------------------------------------


def test_update_requirement_code_change_duplicate_409(db, version):
    service = _svc(db)
    service.create_requirement(
        version.id, _payload("a.5.1", "AI policy", "The organization shall establish an AI policy.")
    )
    other = service.create_requirement(
        version.id, _payload("a.5.2", "AI risk assessment", "The organization shall assess AI risks.")
    )

    with pytest.raises(DuplicateComplianceRequirementError) as exc:
        service.update_requirement(other.id, ComplianceRequirementUpdate(code="a.5.1"))
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_DUPLICATE"
    assert exc.value.http_status == 409

    db.refresh(other)
    assert other.code == "A.5.2"


def test_requirement_detach_from_section(db, version, sections):
    section_a5, _ = sections
    service = _svc(db)
    requirement = service.create_requirement(
        version.id,
        _payload(
            "a.5.1",
            "AI policy",
            "The organization shall establish an AI policy.",
            section_id=section_a5.id,
        ),
    )

    # Omission leaves the stored section untouched.
    unchanged = service.update_requirement(
        requirement.id, ComplianceRequirementUpdate(title="AI policy (revised)")
    )
    assert unchanged.section_id == section_a5.id

    # An explicit null detaches the requirement (Ruling 16, spec §11).
    detached = service.update_requirement(
        requirement.id, ComplianceRequirementUpdate(section_id=None)
    )
    assert detached.section_id is None
    db.refresh(requirement)
    assert requirement.section_id is None

    event = _requirement_events(db, requirement.id)[-1]
    assert event.changed_fields == ["section_id"]
    assert event.before_state["section_id"] == str(section_a5.id)
    assert event.after_state["section_id"] is None


# --- tenant isolation --------------------------------------------------------


def test_requirement_mutations_cross_tenant_404(db, other_version):
    other = _svc(db, OTHER_TENANT).create_requirement(
        other_version.id,
        _payload("a.5.1", "Other tenant policy", "The other tenant shall establish a policy."),
    )
    service = _svc(db)

    with pytest.raises(ComplianceRequirementNotFoundError):
        service.get_requirement(other.id)
    with pytest.raises(ComplianceRequirementNotFoundError):
        service.update_requirement(other.id, ComplianceRequirementUpdate(title="Hijacked"))
    with pytest.raises(ComplianceRequirementNotFoundError):
        service.activate_requirement(other.id)
    with pytest.raises(ComplianceRequirementNotFoundError):
        service.retire_requirement(other.id)
    with pytest.raises(ComplianceRequirementNotFoundError):
        service.set_applicability(
            other.id,
            ComplianceRequirementApplicabilityUpdate(
                applicability=ComplianceRequirementApplicability.APPLICABLE
            ),
        )

    db.refresh(other)
    assert other.title == "Other tenant policy"
    assert other.status == "draft"
    assert other.applicability == "under_review"
    assert _requirement_event_types(db, other.id) == ["compliance.requirement_created"]
