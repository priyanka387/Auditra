"""Integration tests: RF-06 controls — CRUD, lifecycle, filters, audit.

Covers the draft start (Ruling 8), the free-text ``owner`` (Ruling 4),
payload category references scoped to the tenant (Ruling 11's sibling —
the same 400 for unknown and cross-tenant ids), the draft → active ⇄
inactive → retired state machine (Ruling 6 / spec §41), explicit-null
updates (Ruling 9), every list filter (spec §32) including the
``framework_id`` EXISTS (Ruling 17), and tenant isolation on every read
and mutation.
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.errors import (
    ComplianceControlNotFoundError,
    DuplicateComplianceControlError,
    InvalidComplianceControlCategoryError,
    InvalidComplianceControlStatusError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import (
    ComplianceControl,
    ComplianceControlCategory,
    ComplianceControlRequirementMapping,
)
from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCreate,
    ComplianceControlFilter,
    ComplianceControlUpdate,
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementCreate,
)
from app.modules.compliance.service import (
    ComplianceControlService,
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _svc(db, tenant: UUID | None = None) -> ComplianceControlService:
    return ComplianceControlService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-control-01",
        actor=None,
    )


def _payload(**overrides) -> ComplianceControlCreate:
    payload = {
        "code": "AI-CTRL-001",
        "name": "AI Governance Policy Control",
        "objective": "Ensure AI systems operate under an approved governance policy.",
    }
    payload.update(overrides)
    return ComplianceControlCreate(**payload)


def _category(db, code: str = "AI-GOV", tenant: UUID | None = None) -> ComplianceControlCategory:
    return _svc(db, tenant).create_category(
        ComplianceControlCategoryCreate(code=code, name=f"{code} category")
    )


def _framework_svc(db, tenant: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-control-01",
        actor=None,
    )


def _requirement_svc(db, tenant: UUID | None = None) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-control-01",
        actor=None,
    )


def _framework_with_requirement(db) -> tuple[UUID, UUID]:
    """A framework, an active version and one requirement — the join
    target for the ``framework_id`` filter test (Ruling 17)."""
    framework = _framework_svc(db).create(
        ComplianceFrameworkCreate(name="ISO/IEC 42001", code="ISO-42001", framework_type="standard")
    )
    version = _framework_svc(db).create_version(
        framework.id, ComplianceFrameworkVersionCreate(version="1.0")
    )
    _framework_svc(db).activate_version(version.id)
    requirement = _requirement_svc(db).create_requirement(
        version.id,
        ComplianceRequirementCreate(
            code="A.5.1", title="AI policy", requirement_text="Maintain an AI policy."
        ),
    )
    return framework.id, requirement.id


def _control_events(db, control_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_control",
            AuditEvent.resource_id == str(control_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _control_event_types(db, control_id: UUID) -> list[str]:
    return [event.event_type for event in _control_events(db, control_id)]


def _control_in_state(db, service: ComplianceControlService, state: str) -> ComplianceControl:
    control = service.create_control(_payload())
    if state == "draft":
        return control
    service.activate_control(control.id)
    if state == "active":
        return control
    service.deactivate_control(control.id)
    if state == "inactive":
        return control
    service.retire_control(control.id)
    assert state == "retired"
    return control


# --- create ------------------------------------------------------------------


def test_create_control_persists_draft_with_audit(db):
    category = _category(db)

    control = _svc(db).create_control(_payload(category_id=category.id))

    assert control.status == "draft"
    assert control.code == "AI-CTRL-001"
    assert control.objective == "Ensure AI systems operate under an approved governance policy."
    assert control.frequency is None
    assert control.control_type == "preventive"
    assert control.implementation_type == "manual"
    assert control.category_id == category.id
    assert control.created_by is None
    assert control.tenant_id == TENANT
    assert control.created_at.tzinfo is not None
    assert control.updated_at.tzinfo is not None

    events = _control_events(db, control.id)
    assert [event.event_type for event in events] == ["compliance.control_created"]
    event = events[0]
    assert event.resource_type == "compliance_control"
    assert event.resource_id == str(control.id)
    assert event.metadata_["category_id"] == str(category.id)
    assert event.after_state["status"] == "draft"


def test_create_control_duplicate_code_409(db):
    service = _svc(db)
    service.create_control(_payload())

    with pytest.raises(DuplicateComplianceControlError) as exc:
        service.create_control(_payload(code=" ai-ctrl-001 ", name="Duplicate"))
    assert exc.value.code == "COMPLIANCE_CONTROL_DUPLICATE"
    assert exc.value.http_status == 409


def test_create_control_unknown_category_400(db):
    with pytest.raises(InvalidComplianceControlCategoryError) as exc:
        _svc(db).create_control(_payload(category_id=uuid4()))
    assert exc.value.code == "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    assert exc.value.http_status == 400
    unknown_message = str(exc.value)

    other_category = _category(db, code="OTHER-GOV", tenant=OTHER_TENANT)
    with pytest.raises(InvalidComplianceControlCategoryError) as cross:
        _svc(db).create_control(_payload(category_id=other_category.id))
    # Ruling 11's sibling: same code, same message — no existence leak.
    assert cross.value.code == "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    assert str(cross.value) == unknown_message


def test_create_control_accepts_any_owner_string(db):
    control = _svc(db).create_control(_payload(owner="AI Governance Team"))

    # Ruling 4: owner is free text, not a user reference.
    assert control.owner == "AI Governance Team"


def test_get_control_tenant_scoped(db):
    other = _svc(db, OTHER_TENANT).create_control(_payload(code="OTHER-CTRL"))

    with pytest.raises(ComplianceControlNotFoundError) as exc:
        _svc(db).get_control(other.id)
    assert exc.value.code == "COMPLIANCE_CONTROL_NOT_FOUND"
    assert exc.value.http_status == 404


# --- list --------------------------------------------------------------------


def test_list_controls_filters_and_pagination(db):
    service = _svc(db)
    category = _category(db)
    a = service.create_control(
        _payload(
            code="AI-CTRL-001",
            control_type="preventive",
            implementation_type="manual",
            frequency="ANNUALLY",
            owner="AI Team",
            category_id=category.id,
        )
    )
    service.create_control(
        _payload(
            code="AI-CTRL-002",
            control_type="detective",
            implementation_type="automated",
            frequency="QUARTERLY",
            owner="Sec Team",
            description="Scans logs for PII leakage alerts.",
        )
    )
    service.create_control(
        _payload(
            code="AI-CTRL-003",
            control_type="corrective",
            implementation_type="manual",
            frequency="AD_HOC",
            owner="AI Team",
            category_id=category.id,
        )
    )
    # another tenant's control never leaks into the page
    _svc(db, OTHER_TENANT).create_control(_payload(code="LEAK-CTRL"))

    def _list(**overrides):
        return service.list_controls(ComplianceControlFilter(**overrides))

    items, total = _list()
    assert total == 3

    items, total = _list(status="draft")
    assert total == 3

    items, total = _list(control_type="detective")
    assert total == 1
    assert items[0].code == "AI-CTRL-002"

    items, total = _list(implementation_type="manual")
    assert total == 2

    # owner is an exact-match filter, not a fuzzy one
    items, total = _list(owner="AI Team")
    assert total == 2
    items, total = _list(owner="ai team")
    assert total == 0

    items, total = _list(frequency="quarterly")
    assert total == 1
    assert items[0].code == "AI-CTRL-002"

    items, total = _list(category_id=category.id)
    assert total == 2
    assert {item.code for item in items} == {"AI-CTRL-001", "AI-CTRL-003"}

    items, total = _list(search="PII")
    assert total == 1
    assert items[0].code == "AI-CTRL-002"

    items, total = _list(search="ai-ctrl")
    assert total == 3

    with pytest.raises(InvalidComplianceQueryError) as exc:
        _list(sort_by="bogus")
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400

    items, total = _list(page_size=2)
    assert total == 3
    assert len(items) == 2
    assert -(-total // 2) == 2  # total_pages as the route computes it

    # default order: newest first, so the oldest control lands last
    default_items, _ = _list()
    assert [item.code for item in default_items] == [
        "AI-CTRL-003",
        "AI-CTRL-002",
        "AI-CTRL-001",
    ]
    assert default_items[-1].id == a.id


def test_list_controls_framework_filter(db):
    framework_id, requirement_id = _framework_with_requirement(db)
    service = _svc(db)
    mapped = service.create_control(_payload(code="AI-CTRL-M"))
    unmapped = service.create_control(_payload(code="AI-CTRL-U"))
    db.add(
        ComplianceControlRequirementMapping(
            tenant_id=TENANT,
            control_id=mapped.id,
            requirement_id=requirement_id,
            mapping_type="primary",
            coverage="full",
        )
    )
    db.flush()

    items, total = service.list_controls(ComplianceControlFilter(framework_id=framework_id))
    assert total == 1
    assert [item.id for item in items] == [mapped.id]
    assert unmapped.id not in {item.id for item in items}


# --- update ------------------------------------------------------------------


def test_update_control_changes_fields_with_audit(db):
    service = _svc(db)
    control = service.create_control(_payload())

    updated = service.update_control(
        control.id,
        ComplianceControlUpdate(
            name="AI Governance Policy Control v2",
            objective="Updated objective.",
            owner="AI Governance Team",
        ),
    )

    assert updated.name == "AI Governance Policy Control v2"
    assert updated.objective == "Updated objective."
    assert updated.owner == "AI Governance Team"

    events = _control_events(db, control.id)
    assert [event.event_type for event in events] == [
        "compliance.control_created",
        "compliance.control_updated",
    ]
    event = events[-1]
    assert event.changed_fields == ["name", "objective", "owner"]
    assert event.before_state["name"] == "AI Governance Policy Control"
    assert event.after_state["name"] == "AI Governance Policy Control v2"
    assert event.after_state["owner"] == "AI Governance Team"


def test_update_control_duplicate_code_409(db):
    service = _svc(db)
    service.create_control(_payload(code="AI-CTRL-001"))
    other = service.create_control(_payload(code="AI-CTRL-002"))

    with pytest.raises(DuplicateComplianceControlError) as exc:
        service.update_control(other.id, ComplianceControlUpdate(code="ai-ctrl-001"))
    assert exc.value.http_status == 409

    db.refresh(other)
    assert other.code == "AI-CTRL-002"


def test_update_control_explicit_null_clears_frequency_and_category(db):
    service = _svc(db)
    category = _category(db)
    control = service.create_control(_payload(frequency="ANNUALLY", category_id=category.id))

    # Omission leaves the stored values untouched (Ruling 9).
    renamed = service.update_control(control.id, ComplianceControlUpdate(name="Renamed"))
    assert renamed.frequency == "annually"
    assert renamed.category_id == category.id
    assert renamed.name == "Renamed"

    # An explicit null is a real value that clears the field.
    cleared = service.update_control(control.id, ComplianceControlUpdate(frequency=None))
    assert cleared.frequency is None
    assert cleared.category_id == category.id

    detached = service.update_control(control.id, ComplianceControlUpdate(category_id=None))
    assert detached.category_id is None


def test_update_control_ignores_no_op(db):
    service = _svc(db)
    control = service.create_control(_payload(owner="AI Team"))

    same = service.update_control(
        control.id,
        ComplianceControlUpdate(
            name=control.name,
            objective=control.objective,
            owner="AI Team",
        ),
    )

    assert same.name == control.name
    # A no-op PATCH commits but stages no further event (RF-04 behavior).
    assert _control_event_types(db, control.id) == ["compliance.control_created"]


# --- lifecycle ---------------------------------------------------------------


def test_control_lifecycle_activate_deactivate_retire(db):
    service = _svc(db)
    control = service.create_control(_payload())

    activated = service.activate_control(control.id)
    assert activated.status == "active"

    deactivated = service.deactivate_control(control.id)
    assert deactivated.status == "inactive"

    reactivated = service.activate_control(control.id)
    assert reactivated.status == "active"

    retired = service.retire_control(control.id)
    assert retired.status == "retired"

    assert _control_event_types(db, control.id) == [
        "compliance.control_created",
        "compliance.control_activated",
        "compliance.control_deactivated",
        "compliance.control_activated",
        "compliance.control_retired",
    ]


def test_retire_from_inactive_allowed(db):
    service = _svc(db)
    control = _control_in_state(db, service, "inactive")

    retired = service.retire_control(control.id)

    assert retired.status == "retired"
    assert _control_event_types(db, control.id) == [
        "compliance.control_created",
        "compliance.control_activated",
        "compliance.control_deactivated",
        "compliance.control_retired",
    ]


@pytest.mark.parametrize(
    ("method", "state"),
    [
        ("deactivate_control", "draft"),
        ("retire_control", "draft"),
        ("activate_control", "retired"),
        ("deactivate_control", "inactive"),
    ],
)
def test_invalid_transitions_409(db, method, state):
    service = _svc(db)
    control = _control_in_state(db, service, state)
    events_before = len(_control_events(db, control.id))

    with pytest.raises(InvalidComplianceControlStatusError) as exc:
        getattr(service, method)(control.id)

    assert exc.value.code == "COMPLIANCE_CONTROL_STATUS_INVALID"
    assert exc.value.http_status == 409

    db.refresh(control)
    assert control.status == state
    assert len(_control_events(db, control.id)) == events_before


def test_retired_control_stays_queryable(db):
    service = _svc(db)
    control = service.create_control(_payload())
    service.activate_control(control.id)
    service.retire_control(control.id)

    fetched = service.get_control(control.id)
    assert fetched.status == "retired"

    items, total = service.list_controls(ComplianceControlFilter(status="retired"))
    assert total == 1
    assert [item.id for item in items] == [control.id]


# --- tenant isolation --------------------------------------------------------


def test_control_mutations_cross_tenant_404(db):
    other = _svc(db, OTHER_TENANT).create_control(_payload(code="OTHER-CTRL"))

    service = _svc(db)
    with pytest.raises(ComplianceControlNotFoundError):
        service.get_control(other.id)
    with pytest.raises(ComplianceControlNotFoundError):
        service.update_control(other.id, ComplianceControlUpdate(name="Hijacked"))
    with pytest.raises(ComplianceControlNotFoundError):
        service.activate_control(other.id)
    with pytest.raises(ComplianceControlNotFoundError):
        service.deactivate_control(other.id)
    with pytest.raises(ComplianceControlNotFoundError):
        service.retire_control(other.id)

    db.refresh(other)
    assert other.name == "AI Governance Policy Control"
    assert other.status == "draft"
    assert _control_event_types(db, other.id) == ["compliance.control_created"]


def test_list_controls_excludes_foreign_category_filter(db):
    # a category filter pointing at another tenant's category matches
    # nothing — the count is tenant-scoped, not just category-scoped
    other_category = _category(db, code="LEAK-GOV", tenant=OTHER_TENANT)

    items, total = _svc(db).list_controls(ComplianceControlFilter(category_id=other_category.id))
    assert total == 0
    assert items == []
