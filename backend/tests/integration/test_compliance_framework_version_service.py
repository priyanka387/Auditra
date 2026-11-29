"""Integration tests: RF-05 framework versions — CRUD, date rules, lifecycle, audit.

Covers the draft → active → retired lifecycle (Ruling 6), tenant
isolation on every read and mutation (Rulings 2/3), the per-framework
unique version label with its DB-backed race guard (spec §12), the
effective-value date rules on PATCH (Ruling 10), the dedicated audit
event per mutation, and the rule that activating a version never touches
its siblings (Ruling 6).
"""

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.enums import ComplianceFrameworkType
from app.modules.compliance.errors import (
    ComplianceError,
    ComplianceFrameworkNotFoundError,
    ComplianceFrameworkVersionNotFoundError,
    DuplicateComplianceFrameworkVersionError,
    InvalidComplianceFrameworkVersionStatusError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.models import ComplianceFrameworkVersion
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceFrameworkVersionFilter,
    ComplianceFrameworkVersionUpdate,
)
from app.modules.compliance.service import ComplianceFrameworkService

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _service(db, tenant_id: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant_id or TENANT,
        request_id="req-compliance-version-01",
        actor=None,
    )


def _framework_payload(**overrides) -> ComplianceFrameworkCreate:
    payload = {
        "name": "ISO/IEC 42001",
        "code": "ISO-42001",
        "framework_type": ComplianceFrameworkType.STANDARD,
        "publisher": "ISO",
        "description": "AI management system standard",
    }
    payload.update(overrides)
    return ComplianceFrameworkCreate(**payload)


def _framework(db, tenant_id: UUID | None = None, **overrides):
    return _service(db, tenant_id).create(_framework_payload(**overrides))


def _version_payload(**overrides) -> ComplianceFrameworkVersionCreate:
    payload = {
        "version": "2023",
        "release_date": date(2022, 6, 1),
        "effective_date": date(2023, 1, 1),
        "description": "2023 edition",
    }
    payload.update(overrides)
    return ComplianceFrameworkVersionCreate(**payload)


def _version_events(db, version_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_framework_version",
            AuditEvent.resource_id == str(version_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _version_event_types(db, version_id: UUID) -> list[str]:
    return [event.event_type for event in _version_events(db, version_id)]


# --- create ------------------------------------------------------------------


def test_create_version_persists_draft_with_audit(db):
    service = _service(db)
    framework = _framework(db)

    version = service.create_version(framework.id, _version_payload())

    assert version.status == "draft"
    assert version.version == "2023"
    assert version.release_date == date(2022, 6, 1)
    assert version.effective_date == date(2023, 1, 1)
    assert version.retirement_date is None
    assert version.description == "2023 edition"
    assert version.framework_id == framework.id
    assert version.tenant_id == TENANT
    assert version.created_by is None
    assert version.created_at.tzinfo is not None

    events = _version_events(db, version.id)
    assert [event.event_type for event in events] == ["compliance.framework_version_created"]
    event = events[0]
    assert event.resource_type == "compliance_framework_version"
    assert event.after_state["framework_id"] == str(framework.id)
    assert event.after_state["version"] == "2023"
    assert event.after_state["status"] == "draft"
    assert event.metadata_["framework_id"] == str(framework.id)


def test_create_version_duplicate_within_framework_409(db):
    service = _service(db)
    framework = _framework(db)
    service.create_version(framework.id, _version_payload())

    with pytest.raises(DuplicateComplianceFrameworkVersionError) as exc:
        service.create_version(framework.id, _version_payload())
    assert exc.value.code == "COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE"
    assert exc.value.http_status == 409


def test_create_version_same_label_other_framework_allowed(db):
    service = _service(db)
    first = _framework(db)
    second = _framework(db, name="ISO/IEC 27001", code="ISO-27001")

    service.create_version(first.id, _version_payload(version="2023"))
    version = service.create_version(second.id, _version_payload(version="2023"))

    assert version.framework_id == second.id
    assert version.version == "2023"
    assert version.status == "draft"


def test_create_version_unknown_framework_404(db):
    with pytest.raises(ComplianceFrameworkNotFoundError) as exc:
        _service(db).create_version(uuid4(), _version_payload())
    assert exc.value.http_status == 404


def test_create_version_cross_tenant_framework_404(db):
    other = _framework(db, tenant_id=OTHER_TENANT)

    with pytest.raises(ComplianceFrameworkNotFoundError) as exc:
        _service(db).create_version(other.id, _version_payload())
    assert exc.value.http_status == 404


def test_create_version_inverted_dates_422(db):
    with pytest.raises(ValidationError):
        _version_payload(release_date=date(2024, 1, 1), effective_date=date(2023, 1, 1))


# --- update ------------------------------------------------------------------


def test_update_version_effective_dates_enforced(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(
        framework.id, _version_payload(effective_date=date(2026, 1, 1))
    )

    with pytest.raises(ComplianceError) as exc:
        service.update_version(
            version.id, ComplianceFrameworkVersionUpdate(retirement_date=date(2025, 6, 1))
        )
    assert exc.value.http_status == 400
    assert "effective_date" in str(exc.value)
    assert "retirement_date" in str(exc.value)

    db.refresh(version)
    assert version.effective_date == date(2026, 1, 1)
    assert version.retirement_date is None
    assert _version_event_types(db, version.id) == ["compliance.framework_version_created"]


def test_update_version_changes_dates_with_audit(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(framework.id, _version_payload())

    updated = service.update_version(
        version.id, ComplianceFrameworkVersionUpdate(retirement_date=date(2027, 1, 1))
    )
    assert updated.retirement_date == date(2027, 1, 1)

    events = _version_events(db, version.id)
    assert [event.event_type for event in events] == [
        "compliance.framework_version_created",
        "compliance.framework_version_updated",
    ]
    event = events[-1]
    assert event.changed_fields == ["retirement_date"]
    assert event.before_state["retirement_date"] is None
    assert event.after_state["retirement_date"] == date(2027, 1, 1).isoformat()


def test_update_version_clears_date_with_explicit_null(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(framework.id, _version_payload())

    service.update_version(
        version.id, ComplianceFrameworkVersionUpdate(retirement_date=date(2027, 1, 1))
    )
    db.refresh(version)
    assert version.retirement_date == date(2027, 1, 1)

    cleared = service.update_version(
        version.id, ComplianceFrameworkVersionUpdate(retirement_date=None)
    )
    assert cleared.retirement_date is None

    db.refresh(version)
    assert version.retirement_date is None

    events = _version_events(db, version.id)
    assert [event.event_type for event in events] == [
        "compliance.framework_version_created",
        "compliance.framework_version_updated",
        "compliance.framework_version_updated",
    ]
    assert events[-1].changed_fields == ["retirement_date"]
    assert events[-1].before_state["retirement_date"] == date(2027, 1, 1).isoformat()
    assert events[-1].after_state["retirement_date"] is None


def test_update_version_cleared_date_still_validates_remaining_pair(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(
        framework.id,
        _version_payload(release_date=date(2022, 6, 1), effective_date=date(2023, 1, 1)),
    )

    # Clearing release_date does not exempt the remaining
    # effective_date/retirement_date pair from the inequality rule.
    with pytest.raises(ComplianceError) as exc:
        service.update_version(
            version.id,
            ComplianceFrameworkVersionUpdate(
                release_date=None, retirement_date=date(2022, 12, 1)
            ),
        )
    assert exc.value.http_status == 400
    assert "effective_date" in str(exc.value)
    assert "retirement_date" in str(exc.value)

    db.refresh(version)
    assert version.release_date == date(2022, 6, 1)
    assert version.effective_date == date(2023, 1, 1)
    assert version.retirement_date is None
    assert _version_event_types(db, version.id) == ["compliance.framework_version_created"]


def test_update_version_rejects_label_change(db):
    with pytest.raises(ValidationError):
        ComplianceFrameworkVersionUpdate(version="2024")


# --- lifecycle ---------------------------------------------------------------


def test_version_lifecycle_activate_retire(db):
    service = _service(db)
    framework = _framework(db)
    first = service.create_version(framework.id, _version_payload(version="v1"))
    second = service.create_version(framework.id, _version_payload(version="v2"))

    activated = service.activate_version(first.id)
    assert activated.status == "active"

    # Ruling 6: activating a sibling leaves the already-active version alone.
    service.activate_version(second.id)
    db.refresh(first)
    db.refresh(second)
    assert first.status == "active"
    assert second.status == "active"

    # Ruling 6 note: retire changes status only; the PATCH-set date stays.
    service.update_version(
        first.id, ComplianceFrameworkVersionUpdate(retirement_date=date(2026, 6, 1))
    )
    retired = service.retire_version(first.id)
    assert retired.status == "retired"
    assert retired.retirement_date == date(2026, 6, 1)

    assert _version_event_types(db, first.id) == [
        "compliance.framework_version_created",
        "compliance.framework_version_activated",
        "compliance.framework_version_updated",
        "compliance.framework_version_retired",
    ]
    events = _version_events(db, first.id)
    assert events[1].after_state["status"] == "active"
    assert events[-1].after_state["status"] == "retired"

    db.refresh(second)
    assert second.status == "active"
    assert _version_event_types(db, second.id) == [
        "compliance.framework_version_created",
        "compliance.framework_version_activated",
    ]


def test_activate_retired_version_409(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(framework.id, _version_payload())
    service.activate_version(version.id)
    service.retire_version(version.id)

    with pytest.raises(InvalidComplianceFrameworkVersionStatusError) as exc:
        service.activate_version(version.id)
    assert exc.value.code == "COMPLIANCE_FRAMEWORK_VERSION_STATUS_INVALID"
    assert exc.value.http_status == 409
    db.refresh(version)
    assert version.status == "retired"


def test_retire_draft_version_409(db):
    service = _service(db)
    framework = _framework(db)
    version = service.create_version(framework.id, _version_payload())

    with pytest.raises(InvalidComplianceFrameworkVersionStatusError) as exc:
        service.retire_version(version.id)
    assert exc.value.http_status == 409
    db.refresh(version)
    assert version.status == "draft"


# --- list --------------------------------------------------------------------


def test_list_versions_tenant_scoped_sorted(db):
    service = _service(db)
    framework = _framework(db)
    first = service.create_version(
        framework.id, _version_payload(version="v1", effective_date=date(2023, 1, 1))
    )
    second = service.create_version(
        framework.id, _version_payload(version="v2", effective_date=date(2023, 2, 1))
    )
    third = service.create_version(
        framework.id, _version_payload(version="v3", effective_date=date(2023, 3, 1))
    )

    # Pin created_at so the default sort assertion is deterministic.
    for offset, version in enumerate((first, second, third), start=1):
        db.execute(
            sa.update(ComplianceFrameworkVersion)
            .where(ComplianceFrameworkVersion.id == version.id)
            .values(created_at=datetime(2024, 1, offset, tzinfo=UTC))
        )
    db.commit()

    other_framework = _framework(db, tenant_id=OTHER_TENANT)
    _service(db, OTHER_TENANT).create_version(
        other_framework.id, _version_payload(version="other")
    )

    items, total = service.list_versions(framework.id, ComplianceFrameworkVersionFilter())
    assert total == 3
    assert [item.version for item in items] == ["v3", "v2", "v1"]

    items, total = service.list_versions(
        framework.id, ComplianceFrameworkVersionFilter(sort_by="effective_date", sort_order="asc")
    )
    assert total == 3
    assert [item.version for item in items] == ["v1", "v2", "v3"]

    items, total = service.list_versions(
        framework.id, ComplianceFrameworkVersionFilter(status="draft", page_size=2)
    )
    assert total == 3
    assert len(items) == 2

    with pytest.raises(InvalidComplianceQueryError) as exc:
        service.list_versions(
            framework.id, ComplianceFrameworkVersionFilter.model_construct(sort_by="bogus")
        )
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400

    with pytest.raises(ComplianceFrameworkNotFoundError):
        service.list_versions(other_framework.id, ComplianceFrameworkVersionFilter())


# --- tenant isolation --------------------------------------------------------


def test_version_mutations_cross_tenant_404(db):
    other_service = _service(db, OTHER_TENANT)
    other_framework = other_service.create(_framework_payload())
    other_version = other_service.create_version(other_framework.id, _version_payload())

    service = _service(db)
    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        service.get_version(other_version.id)
    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        service.update_version(
            other_version.id, ComplianceFrameworkVersionUpdate(description="Hijacked")
        )
    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        service.activate_version(other_version.id)
    with pytest.raises(ComplianceFrameworkVersionNotFoundError):
        service.retire_version(other_version.id)

    db.refresh(other_version)
    assert other_version.description == "2023 edition"
    assert other_version.status == "draft"
