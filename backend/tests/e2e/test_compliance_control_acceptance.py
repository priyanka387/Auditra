"""End-to-end acceptance scenario: RF-06 control management & mapping.

Walks the spec §49 journey end to end: build the RF-05 spine (framework →
version → requirement), categorize and create a control with its full
authored shape, map it PRIMARY + FULL with a rationale, view the mapping
from both the requirement and the control perspective, prove the unmapped
sibling shows up in the coverage view and the §26 framework counts, grow
to N:N across two frameworks, update the mapping through its lifecycle,
drive the control state machine (including the terminal retired state),
remove a mapping, and check that the overview matches the constructed
state and that every mutation lands on the per-entity audit trail in
order (spec §45 / DoD 22). It closes by proving a category stays blocked
while any control references it — even a retired one (§44 / DoD 2).

Then proves the spec §38 security matrix: tenant B's control, category
and mapping are indistinguishable 404s from tenant A on every read and
mutation, tenant A cannot reference tenant B's requirement or category,
and unknown vs cross-tenant answers are byte-identical for every entity
(DoD 24).

Then proves retirement preserves history (spec §43): the mapping stays
visible from both directions with ``control_status == "retired"``,
requirement coverage keeps counting it, the control stays queryable, and
a *new* mapping to the retired control is refused (DoD 25).

Finally proves an unmapped requirement never reads as a verdict (spec
§25/§26/§37): ``coverage == "unmapped"`` is a structural count that
increments the overview's ``unmapped_requirements`` — with no
"compliant"/"score" vocabulary anywhere in the payloads (DoD 18–19).
"""

from uuid import UUID, uuid4

from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCreate,
    ComplianceControlRequirementMappingCreate,
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementCreate,
)
from app.modules.compliance.service import (
    ComplianceControlMappingService,
    ComplianceControlService,
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

OTHER_TENANT = UUID("00000000-0000-4000-8000-00000000e0e0")

API = "/api/v1"
COMPLIANCE = f"{API}/compliance"
FRAMEWORKS = f"{COMPLIANCE}/frameworks"
VERSIONS = f"{COMPLIANCE}/framework-versions"
REQUIREMENTS = f"{COMPLIANCE}/requirements"
CONTROLS = f"{COMPLIANCE}/controls"
CATEGORIES = f"{COMPLIANCE}/control-categories"
MAPPINGS = f"{COMPLIANCE}/control-mappings"
COVERAGE = f"{COMPLIANCE}/requirement-coverage"
OVERVIEW = f"{COMPLIANCE}/overview"
AUDIT = f"{API}/audit/events"


# --- helpers -----------------------------------------------------------------


def _error(response) -> dict:
    return response.json()["error"]


def _anon(error: dict, ref) -> str:
    """Messages embed the id; normalize before comparing the unknown-id
    and cross-tenant 404s (they must be identical)."""
    return error["message"].replace(str(ref), "<id>")


def _activate(client, path: str) -> dict:
    response = client.post(path)
    assert response.status_code == 200, response.text
    return response.json()


def _events(client, resource_id: str) -> list[dict]:
    response = client.get(AUDIT, params={"resource_id": resource_id, "page_size": 200})
    assert response.status_code == 200, response.text
    return sorted(response.json()["items"], key=lambda event: event["sequence_no"])


def _trail(client, resource_id: str) -> list[str]:
    return [event["event_type"] for event in _events(client, resource_id)]


def _activated_framework(client, *, version: str = "2023", **overrides) -> tuple[dict, dict]:
    """RF-05 spine: framework and version both activated, so their
    requirements count in the active-version scopes (Ruling 14)."""
    payload = {
        "name": "ISO/IEC 42001 (synthetic acceptance)",
        "code": "ISO-42001",
        "framework_type": "standard",
    }
    payload.update(overrides)
    created = client.post(FRAMEWORKS, json=payload)
    assert created.status_code == 201, created.text
    framework = created.json()
    _activate(client, f"{FRAMEWORKS}/{framework['id']}/activate")

    versioned = client.post(f"{FRAMEWORKS}/{framework['id']}/versions", json={"version": version})
    assert versioned.status_code == 201, versioned.text
    version_response = versioned.json()
    _activate(client, f"{VERSIONS}/{version_response['id']}/activate")
    return framework, version_response


def _requirement(client, version_id: str, **overrides) -> dict:
    payload = {
        "code": "A.5.1",
        "title": "AI policy",
        "requirement_text": "The organization shall maintain this requirement.",
    }
    payload.update(overrides)
    response = client.post(f"{VERSIONS}/{version_id}/requirements", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _category(client, **overrides) -> dict:
    payload = {"code": "AI-GOV", "name": "AI Governance"}
    payload.update(overrides)
    response = client.post(CATEGORIES, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _control_payload(**overrides) -> dict:
    payload = {
        "code": "AI-CTRL-001",
        "name": "AI Governance Policy Control",
        "objective": "Ensure AI systems operate under an approved governance policy.",
    }
    payload.update(overrides)
    return payload


def _control(client, **overrides) -> dict:
    response = client.post(CONTROLS, json=_control_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _mapping(client, control_id: str, requirement_id: str, **overrides) -> dict:
    payload = {"requirement_id": requirement_id}
    payload.update(overrides)
    response = client.post(f"{CONTROLS}/{control_id}/requirements", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --- the journey (spec §49 / §51 DoD) ----------------------------------------


def test_full_control_management_journey(client):
    # 1. the RF-05 spine: framework -> version -> requirement, activated
    framework, version = _activated_framework(client, code="ISO-42001", name="ISO/IEC 42001")
    first = _requirement(client, version["id"], code="A.5.1", title="AI policy")
    assert _activate(client, f"{REQUIREMENTS}/{first['id']}/activate")["status"] == "active"

    # 2. categorize and create the control (DoD 1-7): born draft with its
    #    full authored shape — type, implementation, frequency, owner, scope
    category = _category(client, code="AI-GOV", name="AI Governance")
    control = _control(
        client,
        code="AI-CTRL-001",
        name="AI Governance Policy Control",
        objective="Ensure AI systems operate under an approved governance policy.",
        description="The policy is reviewed at least annually.",
        control_type="PREVENTIVE",
        implementation_type="MANUAL",
        frequency="ANNUALLY",
        owner="AI Governance Team",
        scope_description="All production AI systems",
        category_id=category["id"],
    )
    assert control["status"] == "draft"
    assert control["control_type"] == "preventive"
    assert control["implementation_type"] == "manual"
    assert control["frequency"] == "annually"
    assert control["owner"] == "AI Governance Team"
    assert control["scope_description"] == "All production AI systems"
    assert control["description"] == "The policy is reviewed at least annually."
    assert control["category_id"] == category["id"]

    # 3. map control -> requirement PRIMARY + FULL + rationale (DoD 10,
    #    13-15), then reassign the owner (DoD 22: the update is audited
    #    with its changed_fields)
    mapping = _mapping(
        client,
        control["id"],
        first["id"],
        mapping_type="primary",
        coverage="full",
        rationale="The policy control directly satisfies A.5.1.",
    )
    assert mapping["mapping_type"] == "primary"
    assert mapping["coverage"] == "full"
    assert mapping["rationale"] == "The policy control directly satisfies A.5.1."
    assert mapping["requirement_code"] == "A.5.1"

    patched = client.patch(f"{CONTROLS}/{control['id']}", json={"owner": "AI Governance Lead"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["owner"] == "AI Governance Lead"
    updates = [
        event
        for event in _events(client, control["id"])
        if event["event_type"] == "compliance.control_updated"
    ]
    assert updates, "the owner change must be audited"
    assert updates[-1]["changed_fields"] == ["owner"]
    # the update event points at the control's category, like the create event
    assert updates[-1]["metadata"] == {"category_id": category["id"]}

    # 4. the requirement perspective (DoD 21, §33): the mapped control with
    #    its labels, and the §25 coverage fields rolled up
    requirement_controls = client.get(f"{REQUIREMENTS}/{first['id']}/controls")
    assert requirement_controls.status_code == 200, requirement_controls.text
    rows = requirement_controls.json()
    assert rows["total"] == 1
    assert rows["items"][0]["control_code"] == "AI-CTRL-001"
    assert rows["items"][0]["control_name"] == "AI Governance Policy Control"
    assert rows["items"][0]["control_status"] == "draft"
    detail = client.get(f"{REQUIREMENTS}/{first['id']}").json()
    assert detail["mapped_control_count"] == 1
    assert detail["primary_control_count"] == 1
    assert detail["supporting_control_count"] == 0
    assert detail["coverage"] == "full"

    # 5. the control perspective (DoD 20-21): §27 coverage summary, the
    #    §35 category labels, and the requirement row with its framework
    control_detail = client.get(f"{CONTROLS}/{control['id']}").json()
    assert control_detail["mapped_requirements"] == 1
    assert control_detail["primary_mappings"] == 1
    assert control_detail["supporting_mappings"] == 0
    assert control_detail["frameworks_covered"] == 1
    assert control_detail["category_code"] == "AI-GOV"
    assert control_detail["category_name"] == "AI Governance"
    control_rows = client.get(f"{CONTROLS}/{control['id']}/requirements").json()
    assert control_rows["total"] == 1
    assert control_rows["items"][0]["requirement_code"] == "A.5.1"
    assert control_rows["items"][0]["framework_code"] == "ISO-42001"
    assert control_rows["items"][0]["framework_version"] == "2023"

    # 6. an unmapped sibling: visible under coverage=unmapped (and only
    #    there), counted by the framework's §26 mapped/unmapped split
    second = _requirement(client, version["id"], code="A.5.2", title="AI inventory")
    unmapped_rows = client.get(COVERAGE, params={"coverage": "unmapped"}).json()
    unmapped_codes = [row["requirement_code"] for row in unmapped_rows["items"]]
    assert "A.5.2" in unmapped_codes
    assert "A.5.1" not in unmapped_codes
    assert second["id"] in {row["requirement_id"] for row in unmapped_rows["items"]}
    framework_detail = client.get(f"{FRAMEWORKS}/{framework['id']}").json()
    assert framework_detail["mapped_requirement_count"] == 1
    assert framework_detail["unmapped_requirement_count"] == 1

    # 7. N:N both ways (DoD 11-12): the same control reaches into a second
    #    framework, and a second control joins the first requirement
    _, second_version = _activated_framework(
        client, code="SOC2", name="SOC 2 (synthetic)", version="1.0"
    )
    third = _requirement(client, second_version["id"], code="CC1.1", title="Access control")
    _mapping(client, control["id"], third["id"], mapping_type="primary", coverage="full")
    second_control = _control(
        client,
        code="AI-CTRL-002",
        name="AI access review control",
        objective="Review AI system access quarterly.",
        owner="Security Team",
    )
    to_first = _mapping(
        client,
        second_control["id"],
        first["id"],
        mapping_type="supporting",
        coverage="partial",
        rationale="Only partially covers A.5.1.",
    )

    both = client.get(f"{CONTROLS}/{control['id']}/requirements").json()
    assert {row["requirement_code"] for row in both["items"]} == {"A.5.1", "CC1.1"}
    first_controls = client.get(f"{REQUIREMENTS}/{first['id']}/controls").json()
    assert {row["control_code"] for row in first_controls["items"]} == {
        "AI-CTRL-001",
        "AI-CTRL-002",
    }

    # Ruling 12 rollups: any partial -> partial; primary + no partial -> full
    assert client.get(f"{REQUIREMENTS}/{first['id']}").json()["coverage"] == "partial"
    assert client.get(f"{REQUIREMENTS}/{third['id']}").json()["coverage"] == "full"

    # control coverage now spans two frameworks (DoD 20)
    control_detail = client.get(f"{CONTROLS}/{control['id']}").json()
    assert control_detail["mapped_requirements"] == 2
    assert control_detail["primary_mappings"] == 2
    assert control_detail["supporting_mappings"] == 0
    assert control_detail["frameworks_covered"] == 2
    second_detail = client.get(f"{CONTROLS}/{second_control['id']}").json()
    assert second_detail["mapped_requirements"] == 1
    assert second_detail["supporting_mappings"] == 1

    # 8. update the mapping (DoD 15-16) — audited with its changed_fields
    updated = client.patch(
        f"{MAPPINGS}/{mapping['id']}",
        json={
            "mapping_type": "supporting",
            "coverage": "partial",
            "rationale": "Scope narrowed after review.",
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["mapping_type"] == "supporting"
    assert body["coverage"] == "partial"
    assert body["rationale"] == "Scope narrowed after review."
    mapping_updates = [
        event
        for event in _events(client, mapping["id"])
        if event["event_type"] == "compliance.control_requirement_mapping_updated"
    ]
    assert mapping_updates, "the mapping update must be audited"
    assert mapping_updates[-1]["changed_fields"] == ["coverage", "mapping_type", "rationale"]

    # 9. lifecycle (DoD 8): strict transitions; retired is terminal —
    #    and each write echoes the live §27 counters (both mappings)
    activated = _activate(client, f"{CONTROLS}/{control['id']}/activate")
    assert activated["status"] == "active"
    assert activated["mapped_requirements"] == 2
    # step 8 demoted A.5.1 to supporting, so CC1.1 is the only primary
    assert activated["primary_mappings"] == 1
    assert activated["supporting_mappings"] == 1
    assert activated["frameworks_covered"] == 2
    assert _activate(client, f"{CONTROLS}/{control['id']}/deactivate")["status"] == "inactive"
    assert _activate(client, f"{CONTROLS}/{control['id']}/activate")["status"] == "active"
    assert _activate(client, f"{CONTROLS}/{second_control['id']}/activate")["status"] == "active"
    assert _activate(client, f"{CONTROLS}/{second_control['id']}/retire")["status"] == "retired"
    blocked = client.post(f"{CONTROLS}/{second_control['id']}/activate")
    assert blocked.status_code == 409
    assert _error(blocked)["code"] == "COMPLIANCE_CONTROL_STATUS_INVALID"

    # 10. remove a mapping (DoD 17) — audited as unmapped, gone on read
    removed = client.delete(f"{MAPPINGS}/{to_first['id']}")
    assert removed.status_code == 204
    assert client.get(f"{MAPPINGS}/{to_first['id']}").status_code == 404
    unmapped_events = [
        event
        for event in _events(client, to_first["id"])
        if event["event_type"] == "compliance.control_requirement_unmapped"
    ]
    assert unmapped_events, "the removal must be audited"

    # 11. the dashboard matches the constructed state exactly (DoD 19-20,
    #     §37): A.5.1 partial, CC1.1 full, A.5.2 unmapped; only the
    #     surviving control is active; the retired one lost its mapping
    overview = client.get(OVERVIEW).json()
    assert overview == {
        "active_frameworks": 2,
        "active_framework_versions": 2,
        "total_requirements": 3,
        "applicable_requirements": 0,
        "under_review_requirements": 3,
        "not_applicable_requirements": 0,
        "total_controls": 2,
        "active_controls": 1,
        "mapped_requirements": 2,
        "unmapped_requirements": 1,
        "partially_covered_requirements": 1,
        "controls_without_mappings": 1,
    }

    # 12. per-entity audit history in sequence order (DoD 22, §45)
    assert _trail(client, category["id"]) == ["compliance.control_category_created"]
    assert _trail(client, control["id"]) == [
        "compliance.control_created",
        "compliance.control_updated",
        "compliance.control_activated",
        "compliance.control_deactivated",
        "compliance.control_activated",
    ]
    assert _trail(client, second_control["id"]) == [
        "compliance.control_created",
        "compliance.control_activated",
        "compliance.control_retired",
    ]
    assert _trail(client, mapping["id"]) == [
        "compliance.control_requirement_mapped",
        "compliance.control_requirement_mapping_updated",
    ]
    assert _trail(client, to_first["id"]) == [
        "compliance.control_requirement_mapped",
        "compliance.control_requirement_unmapped",
    ]

    # 13. the category stays blocked while a control references it (DoD 2,
    #     §44): retiring the referencing control does not release the FK
    first_delete = client.delete(f"{CATEGORIES}/{category['id']}")
    assert first_delete.status_code == 409
    assert _error(first_delete)["code"] == "COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY"
    assert _activate(client, f"{CONTROLS}/{control['id']}/retire")["status"] == "retired"
    second_delete = client.delete(f"{CATEGORIES}/{category['id']}")
    assert second_delete.status_code == 409
    assert client.get(f"{CATEGORIES}/{category['id']}").status_code == 200


# --- tenant isolation (spec §38 security matrix, DoD 24) ---------------------


def test_cross_tenant_control_isolation(db, client):
    # tenant B stands up a category, control, framework, requirement and
    # mapping through the services bound to its own tenant
    controls_b = ComplianceControlService(db, OTHER_TENANT, request_id="req-e2e-rf06-tenant-b")
    mappings_b = ComplianceControlMappingService(
        db, OTHER_TENANT, request_id="req-e2e-rf06-tenant-b"
    )
    frameworks_b = ComplianceFrameworkService(db, OTHER_TENANT, request_id="req-e2e-rf06-tenant-b")
    requirements_b = ComplianceRequirementService(
        db, OTHER_TENANT, request_id="req-e2e-rf06-tenant-b"
    )

    b_category = controls_b.create_category(
        ComplianceControlCategoryCreate(code="B-GOV", name="Tenant B's category")
    )
    b_control = controls_b.create_control(
        ComplianceControlCreate(
            code="B-CTRL", name="Tenant B's control", objective="Tenant B objective."
        )
    )
    b_framework = frameworks_b.create(
        ComplianceFrameworkCreate(
            name="Tenant B's framework", code="B-ISO", framework_type="standard"
        )
    )
    frameworks_b.activate(b_framework.id)
    b_version = frameworks_b.create_version(
        b_framework.id, ComplianceFrameworkVersionCreate(version="1.0")
    )
    frameworks_b.activate_version(b_version.id)
    b_requirement = requirements_b.create_requirement(
        b_version.id,
        ComplianceRequirementCreate(
            code="B-REQ",
            title="Tenant B's requirement",
            requirement_text="Tenant B keeps this requirement private.",
        ),
    )
    b_mapping = mappings_b.create_mapping(
        b_control.id,
        ComplianceControlRequirementMappingCreate(requirement_id=b_requirement.id),
    )

    # tenant A mirrors that world through the API — its own category,
    # control, framework/version/requirement (activated) and mapping
    a_category = _category(client, code="A-GOV", name="Tenant A's category")
    a_control = _control(
        client,
        code="A-CTRL",
        name="Tenant A's control",
        objective="Tenant A objective.",
        category_id=a_category["id"],
    )
    _, a_version = _activated_framework(
        client, code="A-ISO", name="Tenant A's framework", version="1.0"
    )
    a_requirement = _requirement(
        client, a_version["id"], code="A-REQ", title="Tenant A's requirement"
    )
    _mapping(client, a_control["id"], a_requirement["id"])

    # every read and mutation of tenant B's entities is a tenant-scoped 404
    cases = [
        ("get", f"{CONTROLS}/{b_control.id}", None, "COMPLIANCE_CONTROL_NOT_FOUND"),
        (
            "patch",
            f"{CONTROLS}/{b_control.id}",
            {"name": "hijack"},
            "COMPLIANCE_CONTROL_NOT_FOUND",
        ),
        (
            "post",
            f"{CONTROLS}/{b_control.id}/activate",
            None,
            "COMPLIANCE_CONTROL_NOT_FOUND",
        ),
        (
            "post",
            f"{CONTROLS}/{b_control.id}/deactivate",
            None,
            "COMPLIANCE_CONTROL_NOT_FOUND",
        ),
        (
            "post",
            f"{CONTROLS}/{b_control.id}/retire",
            None,
            "COMPLIANCE_CONTROL_NOT_FOUND",
        ),
        ("get", f"{CATEGORIES}/{b_category.id}", None, "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"),
        (
            "patch",
            f"{CATEGORIES}/{b_category.id}",
            {"name": "hijack"},
            "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND",
        ),
        (
            "delete",
            f"{CATEGORIES}/{b_category.id}",
            None,
            "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND",
        ),
        (
            "get",
            f"{MAPPINGS}/{b_mapping.id}",
            None,
            "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND",
        ),
        (
            "patch",
            f"{MAPPINGS}/{b_mapping.id}",
            {"rationale": "hijack"},
            "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND",
        ),
        (
            "delete",
            f"{MAPPINGS}/{b_mapping.id}",
            None,
            "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND",
        ),
    ]
    for method, path, payload, code in cases:
        if method in {"get", "delete"}:
            response = getattr(client, method)(path)
        else:
            response = getattr(client, method)(path, json=payload)
        assert response.status_code == 404, f"{method} {path}: {response.text}"
        assert _error(response)["code"] == code, f"{method} {path}: {response.text}"

    # tenant A cannot hang its control off tenant B's requirement (404)
    bad_requirement_ref = client.post(
        f"{CONTROLS}/{a_control['id']}/requirements",
        json={"requirement_id": str(b_requirement.id)},
    )
    assert bad_requirement_ref.status_code == 404
    assert _error(bad_requirement_ref)["code"] == "COMPLIANCE_REQUIREMENT_NOT_FOUND"

    # ...nor create a control under tenant B's category (400) — and that
    # answer is byte-identical to a category that never existed
    cross_category = client.post(
        CONTROLS, json=_control_payload(code="A-CTRL-X", category_id=str(b_category.id))
    )
    unknown_category = client.post(
        CONTROLS, json=_control_payload(code="A-CTRL-Y", category_id=str(uuid4()))
    )
    assert cross_category.status_code == unknown_category.status_code == 400
    assert _error(cross_category)["code"] == "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    assert _error(unknown_category)["code"] == "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    assert _error(cross_category)["message"] == _error(unknown_category)["message"]

    # an id that exists nowhere is answered exactly like another tenant's
    # id — same status, same code, same message modulo the id itself
    unknown_id = uuid4()
    unknown_cases = [
        (
            "control",
            f"{CONTROLS}/{unknown_id}",
            f"{CONTROLS}/{b_control.id}",
            unknown_id,
            b_control.id,
            "COMPLIANCE_CONTROL_NOT_FOUND",
        ),
        (
            "category",
            f"{CATEGORIES}/{unknown_id}",
            f"{CATEGORIES}/{b_category.id}",
            unknown_id,
            b_category.id,
            "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND",
        ),
        (
            "mapping",
            f"{MAPPINGS}/{unknown_id}",
            f"{MAPPINGS}/{b_mapping.id}",
            unknown_id,
            b_mapping.id,
            "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND",
        ),
    ]
    for entity, unknown_path, cross_path, unknown_ref, cross_ref, code in unknown_cases:
        unknown = client.get(unknown_path)
        cross = client.get(cross_path)
        assert unknown.status_code == cross.status_code == 404, entity
        assert _error(unknown)["code"] == _error(cross)["code"] == code, entity
        assert _anon(_error(unknown), unknown_ref) == _anon(_error(cross), cross_ref), entity

    # tenant A's reads never see tenant B's world — even though B's
    # framework/version are active, so only tenant scope keeps them out
    listed = client.get(CONTROLS).json()
    assert [item["code"] for item in listed["items"]] == ["A-CTRL"]
    assert listed["total"] == 1
    own_mappings = client.get(f"{CONTROLS}/{a_control['id']}/requirements").json()
    assert [row["requirement_code"] for row in own_mappings["items"]] == ["A-REQ"]
    assert b_mapping.id not in {row["id"] for row in own_mappings["items"]}
    coverage_codes = [row["requirement_code"] for row in client.get(COVERAGE).json()["items"]]
    assert coverage_codes == ["A-REQ"]
    overview = client.get(OVERVIEW).json()
    assert overview["total_controls"] == 1
    assert overview["total_requirements"] == 1

    # ...while tenant B's rows stay intact and untouched by every attempt
    assert controls_b.get_control(b_control.id).status == "draft"
    assert controls_b.get_category(b_category.id).code == "B-GOV"
    assert mappings_b.get_mapping(b_mapping.id).mapping_type == "primary"
    assert requirements_b.get_requirement(b_requirement.id).status == "draft"
    assert frameworks_b.get(b_framework.id).status == "active"


# --- retirement preserves history (spec §43, DoD 25) --------------------------


def test_retired_control_preserves_history(client):
    _, version = _activated_framework(client, code="RET-ISO", name="Retirement framework")
    first = _requirement(client, version["id"], code="R-1", title="First requirement")
    second = _requirement(client, version["id"], code="R-2", title="Second requirement")
    control = _control(
        client, code="RET-CTRL", name="Retiring control", objective="Retire me cleanly."
    )
    mapping = _mapping(client, control["id"], first["id"])
    assert _activate(client, f"{CONTROLS}/{control['id']}/activate")["status"] == "active"
    assert _activate(client, f"{CONTROLS}/{control['id']}/retire")["status"] == "retired"

    # the mapping is still returned from both directions, carrying the
    # retired control status rather than disappearing with it
    # the mapping is still returned from both directions: the control's
    # own list carries the requirement labels (control-side labels ride
    # the requirement direction), which is where the retired status shows
    control_rows = client.get(f"{CONTROLS}/{control['id']}/requirements").json()
    assert control_rows["total"] == 1
    assert control_rows["items"][0]["requirement_code"] == "R-1"
    assert control_rows["items"][0]["coverage"] == "full"
    requirement_rows = client.get(f"{REQUIREMENTS}/{first['id']}/controls").json()
    assert requirement_rows["total"] == 1
    assert requirement_rows["items"][0]["control_code"] == "RET-CTRL"
    assert requirement_rows["items"][0]["control_status"] == "retired"
    mapping_detail = client.get(f"{MAPPINGS}/{mapping['id']}").json()
    assert mapping_detail["control_status"] == "retired"

    # requirement coverage still counts the retired control's mapping
    detail = client.get(f"{REQUIREMENTS}/{first['id']}").json()
    assert detail["mapped_control_count"] == 1
    assert detail["coverage"] == "full"
    coverage_row = next(
        row for row in client.get(COVERAGE).json()["items"] if row["requirement_code"] == "R-1"
    )
    assert coverage_row["mapped_controls"] == 1

    # the control itself stays queryable as a historical record
    fetched = client.get(f"{CONTROLS}/{control['id']}").json()
    assert fetched["status"] == "retired"
    assert fetched["mapped_requirements"] == 1

    # but a *new* mapping to the retired control is refused
    blocked = client.post(
        f"{CONTROLS}/{control['id']}/requirements",
        json={"requirement_id": second["id"]},
    )
    assert blocked.status_code == 409
    assert _error(blocked)["code"] == "COMPLIANCE_CONTROL_STATUS_INVALID"


# --- unmapped never means non-compliant (spec §25/§26/§37, DoD 18-19) --------


def test_unmapped_requirement_never_means_non_compliant(client):
    before = client.get(OVERVIEW).json()
    assert before["unmapped_requirements"] == 0

    _, version = _activated_framework(client, code="ISO-42001", name="ISO/IEC 42001")
    requirement = _requirement(client, version["id"], code="A.5.1", title="AI policy")

    # zero mappings reads as the structural state "unmapped" — on the
    # requirement detail and in the coverage view (default and filtered)
    detail = client.get(f"{REQUIREMENTS}/{requirement['id']}").json()
    assert detail["mapped_control_count"] == 0
    assert detail["coverage"] == "unmapped"
    coverage = client.get(COVERAGE).json()
    coverage_row = next(row for row in coverage["items"] if row["requirement_code"] == "A.5.1")
    assert coverage_row["coverage"] == "unmapped"
    assert coverage_row["mapped_controls"] == 0
    unmapped = client.get(COVERAGE, params={"coverage": "unmapped"}).json()
    assert [row["requirement_code"] for row in unmapped["items"]] == ["A.5.1"]

    # the overview increments its unmapped bucket and nothing else moves
    overview = client.get(OVERVIEW).json()
    assert overview["unmapped_requirements"] == 1
    assert overview["mapped_requirements"] == 0
    assert overview["total_controls"] == 0

    # structural counts only: no verdict vocabulary anywhere in the
    # overview, coverage or requirement payloads (spec §25/§37)
    for payload in (overview, coverage, detail, *coverage["items"]):
        for key in payload:
            assert "compliant" not in key.lower(), key
            assert "score" not in key.lower(), key
