"""Integration tests: RF-06 control ↔ requirement mapping (spec §17, §30–32).

Covers the many-to-many pair in both directions (§14), tenant-scoped 404s
that are indistinguishable from unknown ids (§38), the retired control
(Ruling 11) and retired requirement (§42.4) guards, mapping a draft
control first (§49 create→map→activate order), the label-joined list rows
with their filters and whitelisted sort (Ruling 17), explicit-null
rationale updates (Ruling 9), no-op PATCHes staging no event, and the
mapped / updated / unmapped audit triple with §40 metadata.
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.modules.audit.models import AuditEvent
from app.modules.compliance.errors import (
    ComplianceControlNotFoundError,
    ComplianceControlRequirementMappingNotFoundError,
    ComplianceRequirementNotFoundError,
    DuplicateComplianceControlRequirementMappingError,
    InvalidComplianceControlStatusError,
    InvalidComplianceQueryError,
    InvalidComplianceRequirementStatusError,
)
from app.modules.compliance.models import ComplianceControlRequirementMapping
from app.modules.compliance.schemas import (
    ComplianceControlCreate,
    ComplianceControlRequirementMappingCreate,
    ComplianceControlRequirementMappingFilter,
    ComplianceControlRequirementMappingUpdate,
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementControlFilter,
    ComplianceRequirementCreate,
)
from app.modules.compliance.service import (
    ComplianceControlMappingService,
    ComplianceControlService,
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

TENANT = settings.default_tenant_id
OTHER_TENANT = uuid4()


# --- fixtures & helpers ------------------------------------------------------


def _svc(db, tenant: UUID | None = None) -> ComplianceControlMappingService:
    return ComplianceControlMappingService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-map-01",
        actor=None,
    )


def _control_svc(db, tenant: UUID | None = None) -> ComplianceControlService:
    return ComplianceControlService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-map-01",
        actor=None,
    )


def _framework_svc(db, tenant: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-map-01",
        actor=None,
    )


def _requirement_svc(db, tenant: UUID | None = None) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-map-01",
        actor=None,
    )


def _framework(
    db,
    *,
    code: str = "ISO-42001",
    name: str = "ISO/IEC 42001",
    tenant: UUID | None = None,
):
    """A framework with one activated version — the join target for the
    label assertions and the framework filters."""
    framework = _framework_svc(db, tenant).create(
        ComplianceFrameworkCreate(name=name, code=code, framework_type="standard")
    )
    version = _framework_svc(db, tenant).create_version(
        framework.id, ComplianceFrameworkVersionCreate(version="1.0")
    )
    _framework_svc(db, tenant).activate_version(version.id)
    return framework, version


def _requirement(
    db,
    version_id: UUID,
    *,
    code: str,
    title: str,
    tenant: UUID | None = None,
):
    return _requirement_svc(db, tenant).create_requirement(
        version_id,
        ComplianceRequirementCreate(
            code=code,
            title=title,
            requirement_text=f"{title} must be maintained.",
        ),
    )


def _control(db, code: str, *, tenant: UUID | None = None):
    return _control_svc(db, tenant).create_control(
        ComplianceControlCreate(
            code=code,
            name=f"{code} control",
            objective=f"Objective of {code}.",
        )
    )


def _seed(db):
    """Framework + active version + two draft requirements (R1, R2) and
    two draft controls (C1, C2) — the base pair for every test."""
    framework, version = _framework(db)
    r1 = _requirement(db, version.id, code="A.5.1", title="AI policy")
    r2 = _requirement(db, version.id, code="A.5.2", title="AI roles")
    c1 = _control(db, "AI-CTRL-001")
    c2 = _control(db, "AI-CTRL-002")
    return framework, version, r1, r2, c1, c2


def _other_pair(db):
    """Another tenant's control and requirement — never visible to TENANT."""
    _, other_version = _framework(db, code="SOC2", name="SOC 2", tenant=OTHER_TENANT)
    other_r = _requirement(
        db, other_version.id, code="CC1.1", title="Access control", tenant=OTHER_TENANT
    )
    other_c = _control(db, "OTHER-CTRL", tenant=OTHER_TENANT)
    return other_c, other_r


def _payload(
    requirement_id: UUID, **overrides
) -> ComplianceControlRequirementMappingCreate:
    payload: dict = {"requirement_id": requirement_id}
    payload.update(overrides)
    return ComplianceControlRequirementMappingCreate(**payload)


def _mapping_events(db, mapping_id: UUID) -> list[AuditEvent]:
    stmt = (
        sa.select(AuditEvent)
        .where(
            AuditEvent.resource_type == "compliance_control_requirement_mapping",
            AuditEvent.resource_id == str(mapping_id),
        )
        .order_by(AuditEvent.sequence_no)
    )
    return list(db.scalars(stmt))


def _mapping_count(db, control_id: UUID) -> int:
    stmt = (
        sa.select(sa.func.count())
        .select_from(ComplianceControlRequirementMapping)
        .where(ComplianceControlRequirementMapping.control_id == control_id)
    )
    return int(db.scalar(stmt))


# --- create ------------------------------------------------------------------


def test_create_mapping_persists_with_audit(db):
    _, _, r1, _, c1, _ = _seed(db)

    mapping = _svc(db).create_mapping(
        c1.id, _payload(r1.id, mapping_type="primary", coverage="full")
    )

    assert mapping.tenant_id == TENANT
    assert mapping.control_id == c1.id
    assert mapping.requirement_id == r1.id
    assert mapping.mapping_type == "primary"
    assert mapping.coverage == "full"
    assert mapping.rationale is None
    assert mapping.created_by is None
    assert mapping.created_at.tzinfo is not None
    assert mapping.updated_at.tzinfo is not None

    events = _mapping_events(db, mapping.id)
    assert [event.event_type for event in events] == [
        "compliance.control_requirement_mapped"
    ]
    event = events[0]
    assert event.resource_type == "compliance_control_requirement_mapping"
    assert event.resource_id == str(mapping.id)
    assert event.metadata_ == {
        "control_id": str(c1.id),
        "requirement_id": str(r1.id),
        "mapping_type": "primary",
        "coverage": "full",
    }


def test_create_mapping_defaults_primary_full(db):
    _, _, r1, _, c1, _ = _seed(db)

    mapping = _svc(db).create_mapping(c1.id, _payload(r1.id))

    assert mapping.mapping_type == "primary"
    assert mapping.coverage == "full"
    assert mapping.rationale is None


def test_create_mapping_duplicate_pair_409(db):
    _, _, r1, _, c1, _ = _seed(db)
    service = _svc(db)
    service.create_mapping(c1.id, _payload(r1.id))

    with pytest.raises(DuplicateComplianceControlRequirementMappingError) as exc:
        service.create_mapping(c1.id, _payload(r1.id))

    assert exc.value.code == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE"
    assert exc.value.http_status == 409
    assert _mapping_count(db, c1.id) == 1


def test_create_mapping_n_n_relationship(db):
    _, _, r1, r2, c1, c2 = _seed(db)
    service = _svc(db)

    # spec §14: one control covers many requirements…
    service.create_mapping(c1.id, _payload(r1.id))
    service.create_mapping(c1.id, _payload(r2.id))
    # …and one requirement is satisfied by many controls.
    service.create_mapping(c2.id, _payload(r1.id))

    _, c1_total = service.list_control_mappings(
        c1.id, ComplianceControlRequirementMappingFilter()
    )
    _, c2_total = service.list_control_mappings(
        c2.id, ComplianceControlRequirementMappingFilter()
    )
    _, r1_total = service.list_requirement_mappings(
        r1.id, ComplianceRequirementControlFilter()
    )
    assert c1_total == 2
    assert c2_total == 1
    assert r1_total == 2


def test_create_mapping_unknown_control_404(db):
    _, _, r1, _, _, _ = _seed(db)

    with pytest.raises(ComplianceControlNotFoundError) as exc:
        _svc(db).create_mapping(uuid4(), _payload(r1.id))

    assert exc.value.code == "COMPLIANCE_CONTROL_NOT_FOUND"
    assert exc.value.http_status == 404


def test_create_mapping_unknown_requirement_404(db):
    _, _, _, _, c1, _ = _seed(db)

    with pytest.raises(ComplianceRequirementNotFoundError) as exc:
        _svc(db).create_mapping(c1.id, _payload(uuid4()))

    assert exc.value.code == "COMPLIANCE_REQUIREMENT_NOT_FOUND"
    assert exc.value.http_status == 404


def test_create_mapping_cross_tenant_control_404_and_requirement_404(db):
    _, _, r1, _, c1, _ = _seed(db)
    other_c, other_r = _other_pair(db)
    service = _svc(db)

    def _anonymized(exc: pytest.ExceptionInfo, ref: UUID) -> str:
        # Same message modulo the id itself — a cross-tenant row must not
        # be distinguishable from an unknown one (spec §38).
        return str(exc.value).replace(str(ref), "<id>")

    # spec §38: cross-tenant and unknown ids are indistinguishable.
    unknown_control_id = uuid4()
    with pytest.raises(ComplianceControlNotFoundError) as cross_control:
        service.create_mapping(other_c.id, _payload(r1.id))
    with pytest.raises(ComplianceControlNotFoundError) as unknown_control:
        service.create_mapping(unknown_control_id, _payload(r1.id))
    assert cross_control.value.code == unknown_control.value.code
    assert cross_control.value.http_status == unknown_control.value.http_status
    assert _anonymized(cross_control, other_c.id) == _anonymized(
        unknown_control, unknown_control_id
    )

    unknown_requirement_id = uuid4()
    with pytest.raises(ComplianceRequirementNotFoundError) as cross_requirement:
        service.create_mapping(c1.id, _payload(other_r.id))
    with pytest.raises(ComplianceRequirementNotFoundError) as unknown_requirement:
        service.create_mapping(c1.id, _payload(unknown_requirement_id))
    assert cross_requirement.value.code == unknown_requirement.value.code
    assert cross_requirement.value.http_status == unknown_requirement.value.http_status
    assert _anonymized(cross_requirement, other_r.id) == _anonymized(
        unknown_requirement, unknown_requirement_id
    )


def test_create_mapping_retired_requirement_409(db):
    _, _, r1, _, c1, _ = _seed(db)
    requirements = _requirement_svc(db)
    requirements.activate_requirement(r1.id)
    requirements.retire_requirement(r1.id)

    with pytest.raises(InvalidComplianceRequirementStatusError) as exc:
        _svc(db).create_mapping(c1.id, _payload(r1.id))

    assert exc.value.code == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    assert exc.value.http_status == 409
    assert _mapping_count(db, c1.id) == 0


def test_create_mapping_retired_control_409(db):
    _, _, r1, _, c1, _ = _seed(db)
    controls = _control_svc(db)
    controls.activate_control(c1.id)
    controls.retire_control(c1.id)

    with pytest.raises(InvalidComplianceControlStatusError) as exc:
        _svc(db).create_mapping(c1.id, _payload(r1.id))

    assert exc.value.code == "COMPLIANCE_CONTROL_STATUS_INVALID"
    assert exc.value.http_status == 409
    assert _mapping_count(db, c1.id) == 0


def test_create_mapping_draft_control_allowed(db):
    _, _, r1, _, c1, _ = _seed(db)

    mapping = _svc(db).create_mapping(c1.id, _payload(r1.id))

    # §49: create → map → activate order means a draft control maps fine.
    assert mapping.control_id == c1.id
    assert _control_svc(db).get_control(c1.id).status == "draft"


# --- read --------------------------------------------------------------------


def test_get_mapping_tenant_scoped(db):
    other_c, other_r = _other_pair(db)
    other_mapping = _svc(db, OTHER_TENANT).create_mapping(
        other_c.id, _payload(other_r.id)
    )

    with pytest.raises(ComplianceControlRequirementMappingNotFoundError) as exc:
        _svc(db).get_mapping(other_mapping.id)

    assert exc.value.code == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND"
    assert exc.value.http_status == 404


def test_list_control_mappings_labels_and_filters(db):
    framework, _version, r1, r2, c1, _ = _seed(db)
    other_framework, other_version = _framework(db, code="SOC2", name="SOC 2")
    r3 = _requirement(
        db, other_version.id, code="CC1.1", title="Access control"
    )
    service = _svc(db)
    service.create_mapping(
        c1.id, _payload(r1.id, mapping_type="primary", coverage="full")
    )
    service.create_mapping(
        c1.id, _payload(r2.id, mapping_type="supporting", coverage="partial")
    )
    service.create_mapping(
        c1.id, _payload(r3.id, mapping_type="primary", coverage="partial")
    )

    def _list(**overrides):
        return service.list_control_mappings(
            c1.id, ComplianceControlRequirementMappingFilter(**overrides)
        )

    items, total = _list()
    assert total == 3
    # default order: created_at desc — the newest mapping lands first
    assert [item.requirement_id for item in items] == [r3.id, r2.id, r1.id]

    labels = next(item for item in items if item.requirement_id == r1.id)
    assert labels.requirement_code == "A.5.1"
    assert labels.requirement_title == "AI policy"
    assert labels.framework_code == "ISO-42001"
    assert labels.framework_version == "1.0"

    items, total = _list(mapping_type="primary")
    assert total == 2
    assert {item.requirement_id for item in items} == {r1.id, r3.id}

    items, total = _list(coverage="full")
    assert total == 1
    assert items[0].requirement_id == r1.id

    items, total = _list(framework_id=other_framework.id)
    assert total == 1
    assert items[0].requirement_id == r3.id

    items, total = _list(framework_id=framework.id)
    assert total == 2
    assert {item.requirement_id for item in items} == {r1.id, r2.id}

    items, total = _list(framework_version_id=other_version.id)
    assert total == 1
    assert items[0].requirement_id == r3.id

    with pytest.raises(InvalidComplianceQueryError) as exc:
        _list(sort_by="bogus")
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400

    with pytest.raises(ComplianceControlNotFoundError):
        service.list_control_mappings(
            uuid4(), ComplianceControlRequirementMappingFilter()
        )


def test_list_requirement_mappings_labels_and_filters(db):
    _, _, r1, _, c1, c2 = _seed(db)
    service = _svc(db)
    service.create_mapping(
        c1.id, _payload(r1.id, mapping_type="primary", coverage="full")
    )
    service.create_mapping(
        c2.id, _payload(r1.id, mapping_type="supporting", coverage="partial")
    )

    def _list(**overrides):
        return service.list_requirement_mappings(
            r1.id, ComplianceRequirementControlFilter(**overrides)
        )

    items, total = _list()
    assert total == 2
    # default order: created_at desc — the newest mapping lands first
    assert [item.control_id for item in items] == [c2.id, c1.id]

    labels = next(item for item in items if item.control_id == c1.id)
    assert labels.control_code == "AI-CTRL-001"
    assert labels.control_name == "AI-CTRL-001 control"
    assert labels.control_status == "draft"

    items, total = _list(mapping_type="supporting")
    assert total == 1
    assert items[0].control_id == c2.id

    items, total = _list(coverage="full")
    assert total == 1
    assert items[0].control_id == c1.id

    items, total = _list(coverage="partial")
    assert total == 1
    assert items[0].control_id == c2.id

    with pytest.raises(InvalidComplianceQueryError) as exc:
        _list(sort_by="bogus")
    assert exc.value.code == "COMPLIANCE_QUERY_INVALID"
    assert exc.value.http_status == 400

    with pytest.raises(ComplianceRequirementNotFoundError):
        service.list_requirement_mappings(
            uuid4(), ComplianceRequirementControlFilter()
        )

    # Ruling 17: the requirement side has no framework narrowing at all.
    assert "framework_id" not in ComplianceRequirementControlFilter.model_fields
    assert "framework_version_id" not in ComplianceRequirementControlFilter.model_fields


# --- update ------------------------------------------------------------------


def test_update_mapping_changes_type_coverage_rationale_with_audit(db):
    _, _, r1, _, c1, _ = _seed(db)
    service = _svc(db)
    mapping = service.create_mapping(c1.id, _payload(r1.id))

    updated = service.update_mapping(
        mapping.id,
        ComplianceControlRequirementMappingUpdate(
            mapping_type="supporting",
            coverage="partial",
            rationale="Only partially satisfies the requirement.",
        ),
    )

    assert updated.mapping_type == "supporting"
    assert updated.coverage == "partial"
    assert updated.rationale == "Only partially satisfies the requirement."

    events = _mapping_events(db, mapping.id)
    assert [event.event_type for event in events] == [
        "compliance.control_requirement_mapped",
        "compliance.control_requirement_mapping_updated",
    ]
    event = events[-1]
    assert event.changed_fields == ["coverage", "mapping_type", "rationale"]
    assert event.before_state["mapping_type"] == "primary"
    assert event.before_state["coverage"] == "full"
    assert event.after_state["mapping_type"] == "supporting"
    assert event.after_state["coverage"] == "partial"
    assert event.after_state["rationale"] == "Only partially satisfies the requirement."
    assert event.metadata_ == {
        "control_id": str(c1.id),
        "requirement_id": str(r1.id),
        "mapping_type": "supporting",
        "coverage": "partial",
    }


def test_update_mapping_explicit_null_rationale_clears(db):
    _, _, r1, _, c1, _ = _seed(db)
    service = _svc(db)
    mapping = service.create_mapping(c1.id, _payload(r1.id, rationale="Initial reason."))

    cleared = service.update_mapping(
        mapping.id, ComplianceControlRequirementMappingUpdate(rationale=None)
    )

    # Ruling 9: an explicit null clears the rationale…
    assert cleared.rationale is None
    # …while omitted fields stay untouched.
    assert cleared.mapping_type == "primary"
    assert cleared.coverage == "full"


def test_update_mapping_ignores_no_op(db):
    _, _, r1, _, c1, _ = _seed(db)
    service = _svc(db)
    mapping = service.create_mapping(c1.id, _payload(r1.id))

    service.update_mapping(
        mapping.id,
        ComplianceControlRequirementMappingUpdate(
            mapping_type="primary", coverage="full"
        ),
    )

    # A no-op PATCH commits but stages no further event (RF-04 behavior).
    assert [event.event_type for event in _mapping_events(db, mapping.id)] == [
        "compliance.control_requirement_mapped"
    ]


# --- delete ------------------------------------------------------------------


def test_delete_mapping_emits_unmapped_audit_and_removes(db):
    _, _, r1, _, c1, _ = _seed(db)
    service = _svc(db)
    mapping = service.create_mapping(
        c1.id, _payload(r1.id, mapping_type="supporting", coverage="partial")
    )

    service.delete_mapping(mapping.id)

    with pytest.raises(ComplianceControlRequirementMappingNotFoundError):
        service.get_mapping(mapping.id)
    assert _mapping_count(db, c1.id) == 0

    events = _mapping_events(db, mapping.id)
    assert [event.event_type for event in events] == [
        "compliance.control_requirement_mapped",
        "compliance.control_requirement_unmapped",
    ]
    event = events[-1]
    # §45: the state is staged before the row disappears.
    assert event.before_state["mapping_type"] == "supporting"
    assert event.before_state["coverage"] == "partial"
    assert event.metadata_ == {
        "control_id": str(c1.id),
        "requirement_id": str(r1.id),
        "mapping_type": "supporting",
        "coverage": "partial",
    }

    with pytest.raises(ComplianceControlRequirementMappingNotFoundError):
        service.delete_mapping(mapping.id)


# --- tenant isolation --------------------------------------------------------


def test_mapping_mutations_cross_tenant_404(db):
    other_c, other_r = _other_pair(db)
    other_mapping = _svc(db, OTHER_TENANT).create_mapping(
        other_c.id, _payload(other_r.id)
    )

    service = _svc(db)
    with pytest.raises(ComplianceControlRequirementMappingNotFoundError):
        service.get_mapping(other_mapping.id)
    with pytest.raises(ComplianceControlRequirementMappingNotFoundError):
        service.update_mapping(
            other_mapping.id,
            ComplianceControlRequirementMappingUpdate(rationale="Hijacked."),
        )
    with pytest.raises(ComplianceControlRequirementMappingNotFoundError):
        service.delete_mapping(other_mapping.id)

    db.refresh(other_mapping)
    assert other_mapping.rationale is None
    assert [_mapping_events(db, other_mapping.id)[0].event_type] == [
        "compliance.control_requirement_mapped"
    ]
