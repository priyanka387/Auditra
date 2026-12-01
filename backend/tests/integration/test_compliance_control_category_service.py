"""Integration tests: RF-06 control categories — CRUD, audit, guarded deletion.

Categories are tenant-scoped structure (spec §12): unique code per
tenant, no ``created_by`` (spec §13), and deletion only while empty
(spec §13 / Ruling 10 — the 409 message names the blocker). Unknown and
cross-tenant ids are indistinguishable 404s, and every mutation stages
its governance event in the same transaction (spec §46).
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.errors import (
    ComplianceControlCategoryNotEmptyError,
    ComplianceControlCategoryNotFoundError,
    DuplicateComplianceControlCategoryError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import ComplianceControl, ComplianceControlCategory
from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCategoryFilter,
    ComplianceControlCategoryUpdate,
)
from app.modules.compliance.service import ComplianceControlService

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _svc(db, tenant: UUID | None = None) -> ComplianceControlService:
    return ComplianceControlService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-control-category-01",
        actor=None,
    )


def _payload(**overrides) -> ComplianceControlCategoryCreate:
    payload = {
        "code": "AI-GOV",
        "name": "AI Governance",
        "description": "AI governance controls",
    }
    payload.update(overrides)
    return ComplianceControlCategoryCreate(**payload)


def _category_events(db, category_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_control_category",
            AuditEvent.resource_id == str(category_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _category_event_types(db, category_id: UUID) -> list[str]:
    return [event.event_type for event in _category_events(db, category_id)]


# --- create ------------------------------------------------------------------


def test_create_category_persists_with_audit(db):
    category = _svc(db).create_category(_payload())

    assert category.code == "AI-GOV"
    assert category.name == "AI Governance"
    assert category.description == "AI governance controls"
    assert category.tenant_id == TENANT
    assert category.created_at.tzinfo is not None
    assert category.updated_at.tzinfo is not None

    events = _category_events(db, category.id)
    assert [event.event_type for event in events] == ["compliance.control_category_created"]
    event = events[0]
    assert event.resource_type == "compliance_control_category"
    assert event.resource_id == str(category.id)
    assert event.after_state["code"] == "AI-GOV"
    # spec §13: categories carry no created_by
    assert "created_by" not in event.after_state


def test_create_category_duplicate_code_409(db):
    service = _svc(db)
    service.create_category(_payload(code="SECURITY"))

    with pytest.raises(DuplicateComplianceControlCategoryError) as exc:
        service.create_category(_payload(code="security", name="Security controls"))
    assert exc.value.code == "COMPLIANCE_CONTROL_CATEGORY_DUPLICATE"
    assert exc.value.http_status == 409


# --- read --------------------------------------------------------------------


def test_get_category_tenant_scoped(db):
    other = _svc(db, OTHER_TENANT).create_category(_payload(code="OTHER-GOV"))

    with pytest.raises(ComplianceControlCategoryNotFoundError) as exc:
        _svc(db).get_category(other.id)
    assert exc.value.code == "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"
    assert exc.value.http_status == 404


def test_list_categories_sorted_and_paginated(db):
    service = _svc(db)
    first = service.create_category(_payload(code="ALPHA", name="Zeta"))
    second = service.create_category(_payload(code="BETA", name="Yankee"))
    third = service.create_category(_payload(code="GAMMA", name="Xray"))
    # another tenant's category never leaks into the page
    _svc(db, OTHER_TENANT).create_category(_payload(code="LEAK", name="Leak"))

    items, total = service.list_categories(ComplianceControlCategoryFilter())
    assert total == 3
    assert [item.code for item in items] == ["GAMMA", "BETA", "ALPHA"]

    items, total = service.list_categories(
        ComplianceControlCategoryFilter(sort_by="name", sort_order="asc")
    )
    assert total == 3
    assert [item.name for item in items] == ["Xray", "Yankee", "Zeta"]

    with pytest.raises(InvalidComplianceQueryError) as exc:
        service.list_categories(ComplianceControlCategoryFilter(sort_by="bogus"))
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400

    items, total = service.list_categories(ComplianceControlCategoryFilter(page_size=1))
    assert total == 3
    assert len(items) == 1
    assert -(-total // 1) == 3  # total_pages as the route computes it

    assert first.id != second.id != third.id


# --- update ------------------------------------------------------------------


def test_update_category_changes_fields_with_audit(db):
    service = _svc(db)
    category = service.create_category(_payload())

    updated = service.update_category(
        category.id,
        ComplianceControlCategoryUpdate(name="AI Governance v2", description="Renamed"),
    )

    assert updated.name == "AI Governance v2"
    assert updated.description == "Renamed"

    events = _category_events(db, category.id)
    assert [event.event_type for event in events] == [
        "compliance.control_category_created",
        "compliance.control_category_updated",
    ]
    event = events[-1]
    assert event.changed_fields == ["description", "name"]
    assert event.before_state["name"] == "AI Governance"
    assert event.after_state["name"] == "AI Governance v2"
    assert event.after_state["description"] == "Renamed"


def test_update_category_duplicate_code_409(db):
    service = _svc(db)
    service.create_category(_payload(code="ALPHA"))
    other = service.create_category(_payload(code="BETA"))

    with pytest.raises(DuplicateComplianceControlCategoryError) as exc:
        service.update_category(other.id, ComplianceControlCategoryUpdate(code="alpha"))
    assert exc.value.http_status == 409

    db.refresh(other)
    assert other.code == "BETA"


def test_update_category_ignores_no_op(db):
    service = _svc(db)
    category = service.create_category(_payload())

    same = service.update_category(
        category.id,
        ComplianceControlCategoryUpdate(
            code="AI-GOV", name="AI Governance", description="AI governance controls"
        ),
    )

    assert same.code == "AI-GOV"
    # A no-op PATCH commits but stages no further event (RF-04 behavior).
    assert _category_event_types(db, category.id) == ["compliance.control_category_created"]


# --- delete ------------------------------------------------------------------


def test_delete_empty_category_succeeds(db):
    service = _svc(db)
    category = service.create_category(_payload())

    result = service.delete_category(category.id)

    assert result is None
    assert db.get(ComplianceControlCategory, category.id) is None

    events = _category_events(db, category.id)
    assert [event.event_type for event in events] == [
        "compliance.control_category_created",
        "compliance.control_category_deleted",
    ]
    deleted = events[-1]
    assert deleted.resource_type == "compliance_control_category"
    assert deleted.before_state["code"] == "AI-GOV"
    assert deleted.after_state is None

    # a second delete of the same id is a plain 404
    with pytest.raises(ComplianceControlCategoryNotFoundError):
        service.delete_category(category.id)


def test_delete_category_with_controls_409(db):
    service = _svc(db)
    category = service.create_category(_payload())
    control = ComplianceControl(
        tenant_id=category.tenant_id,
        code="AI-CTRL-001",
        name="Prompt review gate",
        objective="Every production prompt is reviewed before release.",
        category_id=category.id,
    )
    db.add(control)
    db.flush()

    with pytest.raises(ComplianceControlCategoryNotEmptyError) as exc:
        service.delete_category(category.id)
    assert exc.value.code == "COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY"
    assert exc.value.http_status == 409
    # Ruling 10: the message names the blocker
    assert "control" in str(exc.value)

    db.refresh(category)
    assert category.id is not None
    assert _category_event_types(db, category.id) == ["compliance.control_category_created"]


# --- tenant isolation --------------------------------------------------------


def test_category_mutations_cross_tenant_404(db):
    other = _svc(db, OTHER_TENANT).create_category(_payload(code="OTHER-GOV"))

    service = _svc(db)
    with pytest.raises(ComplianceControlCategoryNotFoundError):
        service.get_category(other.id)
    with pytest.raises(ComplianceControlCategoryNotFoundError):
        service.update_category(other.id, ComplianceControlCategoryUpdate(name="Hijacked"))
    with pytest.raises(ComplianceControlCategoryNotFoundError):
        service.delete_category(other.id)

    db.refresh(other)
    assert other.name == "AI Governance"
    assert _category_event_types(db, other.id) == ["compliance.control_category_created"]
