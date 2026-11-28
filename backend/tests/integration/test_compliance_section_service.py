"""Integration tests: RF-05 requirement sections — CRUD, hierarchy, audit.

Covers the per-version unique section code (spec §6/§12), Ruling 9's
scoped parent resolution (cross-tenant, cross-version and nonexistent
parents are the same 400 with no existence leak), the cycle guard
(self-parent and A↔B), Ruling 16's explicit-null detach, tenant
isolation on every read and mutation, deterministic
``sort_order asc, code asc`` ordering (Ruling 15), and the delete guard
that only empty leaf sections can be removed (spec §40).
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.enums import ComplianceFrameworkType
from app.modules.compliance.errors import (
    ComplianceFrameworkVersionNotFoundError,
    ComplianceRequirementSectionNotEmptyError,
    ComplianceRequirementSectionNotFoundError,
    DuplicateComplianceRequirementSectionError,
    InvalidComplianceRequirementSectionError,
)
from app.modules.compliance.models import ComplianceRequirement, ComplianceRequirementSection
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementSectionCreate,
    ComplianceRequirementSectionFilter,
    ComplianceRequirementSectionUpdate,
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
        request_id="req-compliance-section-01",
        actor=None,
    )


def _framework_svc(db, tenant: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-compliance-section-01",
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


def _payload(code: str, name: str, **overrides) -> ComplianceRequirementSectionCreate:
    payload = {"code": code, "name": name}
    payload.update(overrides)
    return ComplianceRequirementSectionCreate(**payload)


def _requirement(db, section, code: str = "R-1") -> ComplianceRequirement:
    requirement = ComplianceRequirement(
        tenant_id=section.tenant_id,
        framework_version_id=section.framework_version_id,
        section_id=section.id,
        code=code,
        title="Policy requirement",
        requirement_text="The organization shall establish an AI policy.",
    )
    db.add(requirement)
    db.commit()
    return requirement


def _section_events(db, section_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_requirement_section",
            AuditEvent.resource_id == str(section_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _section_event_types(db, section_id: UUID) -> list[str]:
    return [event.event_type for event in _section_events(db, section_id)]


# --- create ------------------------------------------------------------------


def test_create_section_persists_with_audit(db):
    version = _version(db, _framework(db))

    section = _svc(db).create_section(version.id, _payload("a.5", "Scope"))

    assert section.code == "A.5"
    assert section.name == "Scope"
    assert section.sort_order == 0
    assert section.parent_section_id is None
    assert section.framework_version_id == version.id
    assert section.tenant_id == TENANT
    assert section.created_at.tzinfo is not None

    events = _section_events(db, section.id)
    assert [event.event_type for event in events] == ["compliance.requirement_section_created"]
    event = events[0]
    assert event.resource_type == "compliance_requirement_section"
    assert event.metadata_["framework_version_id"] == str(version.id)
    assert event.metadata_["parent_section_id"] is None
    assert event.after_state["code"] == "A.5"
    assert event.after_state["sort_order"] == 0


def test_create_nested_sections(db):
    version = _version(db, _framework(db))
    service = _svc(db)

    root = service.create_section(version.id, _payload("a.5", "Scope"))
    child = service.create_section(
        version.id, _payload("a.5.1", "AI policy", parent_section_id=root.id)
    )
    grandchild = service.create_section(
        version.id, _payload("a.5.1.1", "Policy objectives", parent_section_id=child.id)
    )

    db.refresh(child)
    db.refresh(grandchild)
    assert child.parent_section_id == root.id
    assert grandchild.parent_section_id == child.id
    assert grandchild.framework_version_id == version.id
    assert _section_event_types(db, grandchild.id) == ["compliance.requirement_section_created"]
    assert (
        _section_events(db, grandchild.id)[0].metadata_["parent_section_id"] == str(child.id)
    )


def test_create_section_duplicate_code_within_version_409(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    service.create_section(version.id, _payload("a.5", "Scope"))

    with pytest.raises(DuplicateComplianceRequirementSectionError) as exc:
        service.create_section(version.id, _payload("A.5", "Scope again"))
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE"
    assert exc.value.http_status == 409


def test_create_section_same_code_other_version_allowed(db):
    framework = _framework(db)
    first = _version(db, framework, "1.0")
    second = _version(db, framework, "2.0")
    service = _svc(db)

    service.create_section(first.id, _payload("a.5", "Scope 1.0"))
    section = service.create_section(second.id, _payload("a.5", "Scope 2.0"))

    assert section.framework_version_id == second.id
    assert section.code == "A.5"


def test_create_section_parent_from_other_version_400(db):
    framework = _framework(db)
    first = _version(db, framework, "1.0")
    second = _version(db, framework, "2.0")
    service = _svc(db)
    parent = service.create_section(second.id, _payload("a.5", "Scope 2.0"))

    with pytest.raises(InvalidComplianceRequirementSectionError) as exc:
        service.create_section(first.id, _payload("a.5.1", "Child", parent_section_id=parent.id))
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"
    assert exc.value.http_status == 400

    _, total = service.list_sections(first.id, ComplianceRequirementSectionFilter())
    assert total == 0


def test_create_section_parent_cross_tenant_400_and_unknown_parent_400(db):
    version = _version(db, _framework(db))
    other_version = _version(db, _framework(db, tenant=OTHER_TENANT, code="OTHER-42001"))
    other_parent = _svc(db, OTHER_TENANT).create_section(
        other_version.id, _payload("a.5", "Other tenant scope")
    )
    service = _svc(db)

    with pytest.raises(InvalidComplianceRequirementSectionError) as cross_tenant:
        service.create_section(
            version.id, _payload("a.5.1", "Child", parent_section_id=other_parent.id)
        )
    with pytest.raises(InvalidComplianceRequirementSectionError) as unknown:
        service.create_section(
            version.id, _payload("a.5.1", "Child", parent_section_id=uuid4())
        )

    # Ruling 9: same code and message — the response cannot leak existence.
    assert cross_tenant.value.code == unknown.value.code
    assert str(cross_tenant.value) == str(unknown.value)
    assert cross_tenant.value.http_status == 400

    _, total = service.list_sections(version.id, ComplianceRequirementSectionFilter())
    assert total == 0


def test_create_section_unknown_version_404(db):
    with pytest.raises(ComplianceFrameworkVersionNotFoundError) as exc:
        _svc(db).create_section(uuid4(), _payload("a.5", "Scope"))
    assert exc.value.http_status == 404


def test_create_section_cross_tenant_version_404(db):
    other_version = _version(db, _framework(db, tenant=OTHER_TENANT, code="OTHER-42001"))

    with pytest.raises(ComplianceFrameworkVersionNotFoundError) as exc:
        _svc(db).create_section(other_version.id, _payload("a.5", "Scope"))
    assert exc.value.http_status == 404

    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        _svc(db).list_sections(other_version.id, ComplianceRequirementSectionFilter())


# --- list --------------------------------------------------------------------


def test_list_sections_ordered_by_sort_order_then_code(db):
    version = _version(db, _framework(db))
    service = _svc(db)

    root_five = service.create_section(version.id, _payload("a.5", "Late", sort_order=5))
    root_one = service.create_section(version.id, _payload("a.1", "First", sort_order=1))
    service.create_section(version.id, _payload("a.3", "Second", sort_order=1))
    child = service.create_section(
        version.id, _payload("a.1.1", "Child", sort_order=0, parent_section_id=root_one.id)
    )

    other_version = _version(db, _framework(db, tenant=OTHER_TENANT, code="OTHER-42001"))
    _svc(db, OTHER_TENANT).create_section(other_version.id, _payload("z.9", "Other"))

    items, total = service.list_sections(version.id, ComplianceRequirementSectionFilter())
    assert total == 4
    assert [item.code for item in items] == ["A.1.1", "A.1", "A.3", "A.5"]

    items, total = service.list_sections(
        version.id, ComplianceRequirementSectionFilter(parent_section_id=root_one.id)
    )
    assert total == 1
    assert [item.id for item in items] == [child.id]

    items, total = service.list_sections(
        version.id, ComplianceRequirementSectionFilter(page_size=2)
    )
    assert total == 4
    assert [item.code for item in items] == ["A.1.1", "A.1"]

    assert root_five.sort_order == 5


# --- update ------------------------------------------------------------------


def test_update_section_reparents_with_audit(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    root = service.create_section(version.id, _payload("a.5", "Scope"))
    other_root = service.create_section(version.id, _payload("a.6", "Governance"))
    child = service.create_section(
        version.id, _payload("a.5.1", "AI policy", parent_section_id=root.id)
    )

    updated = service.update_section(
        child.id,
        ComplianceRequirementSectionUpdate(
            name="AI policy (moved)", parent_section_id=other_root.id
        ),
    )

    assert updated.parent_section_id == other_root.id
    assert updated.name == "AI policy (moved)"

    events = _section_events(db, child.id)
    assert [event.event_type for event in events] == [
        "compliance.requirement_section_created",
        "compliance.requirement_section_updated",
    ]
    event = events[-1]
    assert "parent_section_id" in event.changed_fields
    assert event.changed_fields == ["name", "parent_section_id"]
    assert event.before_state["parent_section_id"] == str(root.id)
    assert event.after_state["parent_section_id"] == str(other_root.id)


def test_update_section_rejects_self_parent(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    root = service.create_section(version.id, _payload("a.5", "Scope"))

    with pytest.raises(InvalidComplianceRequirementSectionError) as exc:
        service.update_section(
            root.id, ComplianceRequirementSectionUpdate(parent_section_id=root.id)
        )
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"
    assert exc.value.http_status == 400

    db.refresh(root)
    assert root.parent_section_id is None
    assert _section_event_types(db, root.id) == ["compliance.requirement_section_created"]


def test_update_section_rejects_cycle(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    section_a = service.create_section(version.id, _payload("a", "A"))
    section_b = service.create_section(version.id, _payload("b", "B"))

    service.update_section(
        section_a.id, ComplianceRequirementSectionUpdate(parent_section_id=section_b.id)
    )

    with pytest.raises(InvalidComplianceRequirementSectionError) as exc:
        service.update_section(
            section_b.id, ComplianceRequirementSectionUpdate(parent_section_id=section_a.id)
        )
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"
    assert exc.value.http_status == 400

    db.refresh(section_a)
    db.refresh(section_b)
    assert section_a.parent_section_id == section_b.id
    assert section_b.parent_section_id is None
    assert _section_event_types(db, section_b.id) == ["compliance.requirement_section_created"]


def test_update_section_explicit_null_parent_detaches(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    root = service.create_section(version.id, _payload("a.5", "Scope"))
    child = service.create_section(
        version.id, _payload("a.5.1", "AI policy", parent_section_id=root.id)
    )

    detached = service.update_section(
        child.id, ComplianceRequirementSectionUpdate(parent_section_id=None)
    )

    assert detached.parent_section_id is None
    db.refresh(child)
    assert child.parent_section_id is None

    # Omission leaves the stored parent untouched.
    reattached = service.update_section(
        child.id, ComplianceRequirementSectionUpdate(parent_section_id=root.id)
    )
    assert reattached.parent_section_id == root.id
    events_before = len(_section_events(db, child.id))
    unchanged = service.update_section(
        child.id, ComplianceRequirementSectionUpdate(name="AI policy")
    )
    assert unchanged.parent_section_id == root.id
    # The no-op PATCH commits but stages no further event.
    assert len(_section_events(db, child.id)) == events_before
    assert _section_events(db, child.id)[-1].changed_fields == ["parent_section_id"]


def test_update_section_code_change_duplicate_409(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    service.create_section(version.id, _payload("a.5", "Scope"))
    other = service.create_section(version.id, _payload("a.6", "Governance"))

    with pytest.raises(DuplicateComplianceRequirementSectionError) as exc:
        service.update_section(other.id, ComplianceRequirementSectionUpdate(code="a.5"))
    assert exc.value.http_status == 409

    db.refresh(other)
    assert other.code == "A.6"


# --- delete ------------------------------------------------------------------


def test_delete_empty_leaf_section_succeeds(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    section = service.create_section(version.id, _payload("a.5", "Scope"))

    result = service.delete_section(section.id)

    assert result is None
    assert db.get(ComplianceRequirementSection, section.id) is None

    events = _section_events(db, section.id)
    assert [event.event_type for event in events] == [
        "compliance.requirement_section_created",
        "compliance.requirement_section_deleted",
    ]
    deleted = events[-1]
    assert deleted.resource_type == "compliance_requirement_section"
    assert deleted.before_state["code"] == "A.5"
    assert deleted.after_state is None


def test_delete_section_with_requirement_409(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    section = service.create_section(version.id, _payload("a.5", "Scope"))
    _requirement(db, section)

    with pytest.raises(ComplianceRequirementSectionNotEmptyError) as exc:
        service.delete_section(section.id)
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY"
    assert exc.value.http_status == 409
    assert "requirement" in str(exc.value)

    db.refresh(section)
    assert section.id is not None
    assert _section_event_types(db, section.id) == ["compliance.requirement_section_created"]


def test_delete_section_with_child_409(db):
    version = _version(db, _framework(db))
    service = _svc(db)
    parent = service.create_section(version.id, _payload("a.5", "Scope"))
    child = service.create_section(
        version.id, _payload("a.5.1", "AI policy", parent_section_id=parent.id)
    )

    with pytest.raises(ComplianceRequirementSectionNotEmptyError) as exc:
        service.delete_section(parent.id)
    assert exc.value.code == "COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY"
    assert exc.value.http_status == 409
    assert "child" in str(exc.value)

    db.refresh(parent)
    assert parent.id is not None
    assert db.get(ComplianceRequirementSection, child.id) is not None


# --- tenant isolation --------------------------------------------------------


def test_section_mutations_cross_tenant_404(db):
    other_version = _version(db, _framework(db, tenant=OTHER_TENANT, code="OTHER-42001"))
    other_section = _svc(db, OTHER_TENANT).create_section(
        other_version.id, _payload("a.5", "Other tenant scope")
    )

    service = _svc(db)
    with pytest.raises(ComplianceRequirementSectionNotFoundError):
        service.get_section(other_section.id)
    with pytest.raises(ComplianceRequirementSectionNotFoundError):
        service.update_section(
            other_section.id, ComplianceRequirementSectionUpdate(name="Hijacked")
        )
    with pytest.raises(ComplianceRequirementSectionNotFoundError):
        service.delete_section(other_section.id)

    db.refresh(other_section)
    assert other_section.name == "Other tenant scope"
    assert _section_event_types(db, other_section.id) == [
        "compliance.requirement_section_created"
    ]
