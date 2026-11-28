"""Integration tests: RF-05 ComplianceFrameworkService — CRUD, lifecycle, counts, audit.

Covers the draft → active → archived lifecycle (Ruling 6), tenant
isolation on every read and mutation (Rulings 2/3), the duplicate-code
409 with its DB-backed race guard, the no-op PATCH rule (RF-04
behavior), the dedicated audit event per mutation, and Ruling 11's
count scoping: framework counts describe requirements under **active**
versions only, and ``current_version`` is selected deterministically.
"""

from datetime import date
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance import repository
from app.modules.compliance.enums import ComplianceFrameworkType
from app.modules.compliance.errors import (
    ComplianceFrameworkNotFoundError,
    DuplicateComplianceFrameworkError,
    InvalidComplianceFrameworkStatusError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import ComplianceFrameworkVersion, ComplianceRequirement
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkFilter,
    ComplianceFrameworkUpdate,
)
from app.modules.compliance.service import ComplianceFrameworkService

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _service(db, tenant_id: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant_id or TENANT,
        request_id="req-compliance-01",
        actor=None,
    )


def _payload(**overrides) -> ComplianceFrameworkCreate:
    payload = {
        "name": "ISO/IEC 42001",
        "code": "ISO-42001",
        "framework_type": ComplianceFrameworkType.STANDARD,
        "publisher": "ISO",
        "description": "AI management system standard",
        "website_url": "https://www.iso.org/standard/81230.html",
    }
    payload.update(overrides)
    return ComplianceFrameworkCreate(**payload)


def _events(db, framework_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_framework",
            AuditEvent.resource_id == str(framework_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _event_types(db, framework_id: UUID) -> list[str]:
    return [event.event_type for event in _events(db, framework_id)]


def _add_version(
    db,
    framework,
    *,
    version: str,
    status: str,
    effective_date: date | None = None,
) -> ComplianceFrameworkVersion:
    row = ComplianceFrameworkVersion(
        id=uuid4(),
        tenant_id=framework.tenant_id,
        framework_id=framework.id,
        version=version,
        status=status,
        effective_date=effective_date,
    )
    db.add(row)
    return row


def _add_requirement(
    db,
    version: ComplianceFrameworkVersion,
    *,
    code: str,
    applicability: str,
    status: str = "active",
    applicability_reason: str | None = None,
) -> ComplianceRequirement:
    row = ComplianceRequirement(
        id=uuid4(),
        tenant_id=version.tenant_id,
        framework_version_id=version.id,
        code=code,
        title=f"Requirement {code}",
        requirement_text=f"Requirement text for {code}",
        applicability=applicability,
        applicability_reason=applicability_reason,
        status=status,
    )
    db.add(row)
    return row


# --- create ------------------------------------------------------------------


def test_create_framework_persists_draft_with_audit(db):
    framework = _service(db).create(_payload(code="  iso-42001 "))

    assert framework.status == "draft"
    assert framework.code == "ISO-42001"
    assert framework.framework_type == "standard"
    assert framework.name == "ISO/IEC 42001"
    assert framework.tenant_id == TENANT
    assert framework.created_by is None
    assert framework.created_at.tzinfo is not None
    assert framework.updated_at.tzinfo is not None

    events = _events(db, framework.id)
    assert [event.event_type for event in events] == ["compliance.framework_created"]
    event = events[0]
    assert event.resource_type == "compliance_framework"
    assert event.after_state["code"] == "ISO-42001"
    assert event.after_state["status"] == "draft"
    assert event.metadata_ in (None, {})


def test_create_framework_duplicate_code_409(db):
    service = _service(db)
    service.create(_payload())

    with pytest.raises(DuplicateComplianceFrameworkError) as exc:
        service.create(_payload(code="iso-42001"))
    assert exc.value.code == "COMPLIANCE_FRAMEWORK_DUPLICATE"
    assert exc.value.http_status == 409


# --- read --------------------------------------------------------------------


def test_get_framework_tenant_scoped(db):
    other = _service(db, OTHER_TENANT).create(_payload())

    with pytest.raises(ComplianceFrameworkNotFoundError):
        _service(db).get(other.id)
    assert _service(db, OTHER_TENANT).get(other.id).id == other.id


def test_list_frameworks_filters_and_pagination(db):
    service = _service(db)
    service.create(_payload())
    service.create(_payload(name="ISO/IEC 27001", code="ISO-27001", publisher="ISO"))
    service.create(
        _payload(
            name="AI Governance Framework",
            code="AI-GOV",
            framework_type=ComplianceFrameworkType.INTERNAL,
            publisher="Auditra",
        )
    )

    items, total = service.list(ComplianceFrameworkFilter(framework_type="internal"))
    assert total == 1
    assert items[0].code == "AI-GOV"

    items, total = service.list(ComplianceFrameworkFilter(status="draft"))
    assert total == 3
    assert len(items) == 3

    items, total = service.list(ComplianceFrameworkFilter(publisher="iso"))
    assert total == 2
    assert {item.code for item in items} == {"ISO-42001", "ISO-27001"}

    items, total = service.list(ComplianceFrameworkFilter(search="42001"))
    assert total == 1
    assert items[0].code == "ISO-42001"

    items, total = service.list(ComplianceFrameworkFilter(page=1, page_size=1))
    assert total == 3
    assert len(items) == 1
    total_pages = -(-total // 1)
    assert total_pages == 3

    items, total = service.list(ComplianceFrameworkFilter(page=2, page_size=2))
    assert total == 3
    assert len(items) == 1
    total_pages = -(-total // 2)
    assert total_pages == 2

    with pytest.raises(InvalidComplianceQueryError) as exc:
        service.list(ComplianceFrameworkFilter.model_construct(sort_by="bogus"))
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400


# --- update ------------------------------------------------------------------


def test_update_framework_changes_fields_with_audit(db):
    service = _service(db)
    framework = service.create(_payload())

    updated = service.update(
        framework.id,
        ComplianceFrameworkUpdate(name="ISO/IEC 42001:2023", publisher="ISO/IEC"),
    )
    assert updated.name == "ISO/IEC 42001:2023"
    assert updated.publisher == "ISO/IEC"

    events = _events(db, framework.id)
    assert [event.event_type for event in events] == [
        "compliance.framework_created",
        "compliance.framework_updated",
    ]
    event = events[-1]
    assert event.changed_fields == ["name", "publisher"]
    assert event.before_state["name"] == "ISO/IEC 42001"
    assert event.after_state["name"] == "ISO/IEC 42001:2023"
    assert event.before_state["publisher"] == "ISO"
    assert event.after_state["publisher"] == "ISO/IEC"


def test_update_framework_duplicate_code_409(db):
    service = _service(db)
    service.create(_payload())
    second = service.create(_payload(name="ISO/IEC 27001", code="ISO-27001"))

    with pytest.raises(DuplicateComplianceFrameworkError) as exc:
        service.update(second.id, ComplianceFrameworkUpdate(code="iso-42001"))
    assert exc.value.code == "COMPLIANCE_FRAMEWORK_DUPLICATE"
    assert second.code == "ISO-27001"


def test_update_framework_ignores_no_op(db):
    service = _service(db)
    framework = service.create(_payload())

    service.update(
        framework.id,
        ComplianceFrameworkUpdate(name=framework.name, publisher=framework.publisher),
    )

    assert _event_types(db, framework.id) == ["compliance.framework_created"]


# --- lifecycle ---------------------------------------------------------------


def test_framework_lifecycle_activate_archive(db):
    service = _service(db)
    framework = service.create(_payload())

    activated = service.activate(framework.id)
    assert activated.status == "active"
    archived = service.archive(framework.id)
    assert archived.status == "archived"

    events = _events(db, framework.id)
    assert [event.event_type for event in events] == [
        "compliance.framework_created",
        "compliance.framework_activated",
        "compliance.framework_archived",
    ]
    assert events[1].after_state["status"] == "active"
    assert events[2].after_state["status"] == "archived"


def test_activate_archived_framework_409(db):
    service = _service(db)
    framework = service.create(_payload())
    service.activate(framework.id)
    service.archive(framework.id)

    with pytest.raises(InvalidComplianceFrameworkStatusError) as exc:
        service.activate(framework.id)
    assert exc.value.code == "COMPLIANCE_FRAMEWORK_STATUS_INVALID"
    assert exc.value.http_status == 409
    db.refresh(framework)
    assert framework.status == "archived"


def test_activate_active_framework_409(db):
    service = _service(db)
    framework = service.create(_payload())
    service.activate(framework.id)

    with pytest.raises(InvalidComplianceFrameworkStatusError):
        service.activate(framework.id)
    db.refresh(framework)
    assert framework.status == "active"


def test_archive_draft_framework_409(db):
    service = _service(db)
    framework = service.create(_payload())

    with pytest.raises(InvalidComplianceFrameworkStatusError):
        service.archive(framework.id)
    db.refresh(framework)
    assert framework.status == "draft"


def test_framework_mutations_cross_tenant_404(db):
    other = _service(db, OTHER_TENANT).create(_payload())
    service = _service(db)

    with pytest.raises(ComplianceFrameworkNotFoundError):
        service.update(other.id, ComplianceFrameworkUpdate(name="Hijacked"))
    with pytest.raises(ComplianceFrameworkNotFoundError):
        service.activate(other.id)
    with pytest.raises(ComplianceFrameworkNotFoundError):
        service.archive(other.id)

    db.refresh(other)
    assert other.name == "ISO/IEC 42001"
    assert other.status == "draft"


# --- counts (Ruling 11) ------------------------------------------------------


def test_framework_requirement_counts_scoped_to_active_versions(db):
    framework = _service(db).create(_payload())
    active = _add_version(
        db, framework, version="v1", status="active", effective_date=date(2026, 1, 1)
    )
    retired = _add_version(
        db, framework, version="v2", status="retired", effective_date=date(2027, 1, 1)
    )
    _add_requirement(db, active, code="A.1", applicability="applicable", status="active")
    _add_requirement(db, active, code="A.2", applicability="applicable", status="retired")
    _add_requirement(db, active, code="A.3", applicability="under_review", status="draft")
    _add_requirement(
        db,
        retired,
        code="B.1",
        applicability="not_applicable",
        status="active",
        applicability_reason="Out of scope",
    )
    _add_requirement(db, retired, code="B.2", applicability="applicable", status="active")
    db.commit()

    counts = repository.framework_requirement_counts(db, TENANT, [framework.id])
    assert counts[framework.id] == {
        "total": 3,
        "applicable": 2,
        "under_review": 1,
        "not_applicable": 0,
        "retired": 1,
    }
    assert repository.framework_requirement_counts(db, TENANT, [uuid4()]) == {}

    versions = repository.framework_versions_for(db, TENANT, [framework.id])[framework.id]
    assert [version.version for version in versions] == ["v1", "v2"]
    current = repository.select_current_version(versions)
    assert current is not None
    assert current.version == "v1"
    assert repository.select_current_version([retired]) is None

    # Ruling 11 tie-break: same effective date → greatest version string.
    tie_a = _add_version(
        db, framework, version="2023", status="active", effective_date=date(2026, 1, 1)
    )
    tie_b = _add_version(
        db, framework, version="2024", status="active", effective_date=date(2026, 1, 1)
    )
    tie = repository.select_current_version([tie_a, tie_b])
    assert tie is not None
    assert tie.version == "2024"
