"""End-to-end acceptance scenario: RF-05 compliance framework & requirements.

Walks the acceptance journey from spec §43 Step 14 / §44: create a synthetic
framework, activate it, create and activate a dated version, add a second
(draft, then active, undated) edition, build a section tree, create a
requirement, prove the ``NOT_APPLICABLE``-needs-a-reason guard, drive the
requirement lifecycle to retirement, read framework/version/requirement
details with counts and context labels, exercise search/filter/pagination,
verify the six overview metrics, the duplicate/cycle/lifecycle error
envelopes, the ordered audit trail, and the idempotent synthetic seed.

Then proves the spec §28/§38 security matrix: every tenant-B entity is an
indistinguishable 404 from tenant A on every read and mutation, tenant A
cannot hang children under tenant B's parents, and cross-tenant section
references are the same 400 as cross-version ones.

Finally proves that retirement preserves history (spec §18/§40): retired
requirement rows stay queryable, keep blocking section deletion, and move
counts without ever shrinking the total.
"""

from datetime import date
from uuid import UUID, uuid4

import sqlalchemy as sa

from app.core.config import settings
from app.modules.compliance.enums import ComplianceFrameworkType
from app.modules.compliance.models import ComplianceRequirement
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementCreate,
    ComplianceRequirementSectionCreate,
)
from app.modules.compliance.seed import (
    AI_GOVERNANCE_FRAMEWORK_CODE,
    AI_GOVERNANCE_FRAMEWORK_NAME,
    seed_compliance_framework,
)
from app.modules.compliance.service import (
    ComplianceFrameworkService,
    ComplianceRequirementService,
)

TENANT = settings.default_tenant_id
OTHER_TENANT = UUID("00000000-0000-0000-0000-00000000b0b0")

API = "/api/v1"
COMPLIANCE = f"{API}/compliance"
FRAMEWORKS = f"{COMPLIANCE}/frameworks"
VERSIONS = f"{COMPLIANCE}/framework-versions"
SECTIONS = f"{COMPLIANCE}/sections"
REQUIREMENTS = f"{COMPLIANCE}/requirements"
OVERVIEW = f"{COMPLIANCE}/overview"
AUDIT = f"{API}/audit/events"


# --- helpers -----------------------------------------------------------------


def _error(response) -> dict:
    return response.json()["error"]


def _framework_payload(**overrides) -> dict:
    payload = {
        "name": "ISO/IEC 42001 (synthetic acceptance)",
        "code": "ISO-42001",
        "description": "Synthetic AI management-system standard for acceptance testing",
        "publisher": "Auditra (synthetic)",
        "framework_type": "standard",
        "website_url": "https://example.invalid/iso-42001",
    }
    payload.update(overrides)
    return payload


def _framework(client, **overrides) -> dict:
    response = client.post(FRAMEWORKS, json=_framework_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _version(client, framework_id: str, **overrides) -> dict:
    payload = {
        "version": "2023",
        "release_date": "2023-12-18",
        "effective_date": "2023-12-18",
        "description": "First edition",
    }
    payload.update(overrides)
    response = client.post(f"{FRAMEWORKS}/{framework_id}/versions", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _section(client, version_id: str, **overrides) -> dict:
    payload = {"code": "A.5", "name": "Organizational controls", "sort_order": 5}
    payload.update(overrides)
    response = client.post(f"{VERSIONS}/{version_id}/sections", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _requirement(client, version_id: str, **overrides) -> dict:
    payload = {
        "code": "A.5.1",
        "title": "AI policy",
        "requirement_text": "The organization shall establish an AI policy.",
        "priority": "high",
    }
    payload.update(overrides)
    response = client.post(f"{VERSIONS}/{version_id}/requirements", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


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


# --- the journey --------------------------------------------------------------


def test_full_compliance_framework_journey(db, client):
    # 1. create the framework: born draft with no versions and zero counts
    framework = _framework(client)
    framework_id = framework["id"]
    assert framework["status"] == "draft"
    assert framework["framework_type"] == "standard"
    assert framework["code"] == "ISO-42001"
    assert framework["current_version"] is None
    assert framework["requirement_count"] == 0
    assert framework["versions"] == []

    # 2. activate the framework (draft -> active)
    activated = _activate(client, f"{FRAMEWORKS}/{framework_id}/activate")
    assert activated["status"] == "active"

    # 3. dated 2023 edition: created draft, activated; a second 2027 edition
    #    is created draft and does not displace the current edition. It is
    #    then activated too: activating an edition never retires another
    #    (Ruling 6 / spec §17). Because the 2027 edition is undated it sorts
    #    below the dated 2023 edition, so current_version stays "2023"
    #    (Ruling 11).
    version_2023 = _version(client, framework_id)
    assert version_2023["status"] == "draft"
    assert _activate(client, f"{VERSIONS}/{version_2023['id']}/activate")["status"] == "active"

    version_2027 = _version(
        client,
        framework_id,
        version="2027",
        release_date=None,
        effective_date=None,
        description="Future undated edition",
    )
    assert version_2027["status"] == "draft"
    detail = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert detail["current_version"] == "2023"

    assert _activate(client, f"{VERSIONS}/{version_2027['id']}/activate")["status"] == "active"
    detail = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert detail["current_version"] == "2023"
    assert {item["id"]: item["status"] for item in detail["versions"]} == {
        version_2023["id"]: "active",
        version_2027["id"]: "active",
    }

    # 4. hierarchical sections: A.5 (sort 5) with child A.5.1
    section_a5 = _section(client, version_2023["id"])
    section_a5_1 = _section(
        client,
        version_2023["id"],
        code="A.5.1",
        name="AI policy",
        sort_order=1,
        parent_section_id=section_a5["id"],
    )
    assert section_a5_1["parent_section_id"] == section_a5["id"]

    # 5. requirement under A.5.1: born draft, applicability under review
    requirement = _requirement(
        client,
        version_2023["id"],
        section_id=section_a5_1["id"],
    )
    requirement_id = requirement["id"]
    assert requirement["status"] == "draft"
    assert requirement["applicability"] == "under_review"
    assert requirement["priority"] == "high"

    # 6. NOT_APPLICABLE without a reason is a 422; with a reason it is
    #    accepted and echoed (spec §19)
    refused = client.post(
        f"{REQUIREMENTS}/{requirement_id}/applicability",
        json={"applicability": "not_applicable"},
    )
    assert refused.status_code == 422
    assert _error(refused)["code"] == "VALIDATION_ERROR"

    reason = "No AI systems in this business unit"
    applied = client.post(
        f"{REQUIREMENTS}/{requirement_id}/applicability",
        json={"applicability": "not_applicable", "applicability_reason": reason},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["applicability"] == "not_applicable"
    assert applied.json()["applicability_reason"] == reason

    # 7. activate then retire: the row survives retirement and stays readable
    assert _activate(client, f"{REQUIREMENTS}/{requirement_id}/activate")["status"] == "active"
    retired = _activate(client, f"{REQUIREMENTS}/{requirement_id}/retire")
    assert retired["status"] == "retired"
    fetched = client.get(f"{REQUIREMENTS}/{requirement_id}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "retired"
    assert fetched.json()["applicability_reason"] == reason

    # 8. framework detail: current edition, both versions with per-version
    #    counts, and summary counts scoped to active versions (Ruling 11)
    detail = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert detail["current_version"] == "2023"
    versions = {item["version"]: item for item in detail["versions"]}
    assert set(versions) == {"2023", "2027"}
    assert versions["2023"]["status"] == "active"
    assert versions["2023"]["requirement_count"] == 1
    assert versions["2027"]["status"] == "active"
    assert versions["2027"]["requirement_count"] == 0
    assert detail["requirement_count"] == 1
    assert detail["applicable_count"] == 0
    assert detail["under_review_count"] == 0
    assert detail["not_applicable_count"] == 1
    assert detail["retired_count"] == 1

    # 9. requirement list: search, status/priority filters, default code
    #    order and pagination metadata
    listed = client.get(f"{VERSIONS}/{version_2023['id']}/requirements").json()
    assert [item["code"] for item in listed["items"]] == ["A.5.1"]
    assert listed["page"] == 1
    assert listed["page_size"] == 25
    assert listed["total"] == 1
    assert listed["total_pages"] == 1

    by_search = client.get(
        f"{VERSIONS}/{version_2023['id']}/requirements", params={"search": "AI policy"}
    ).json()
    assert by_search["total"] == 1
    assert by_search["items"][0]["id"] == requirement_id

    by_status = client.get(
        f"{VERSIONS}/{version_2023['id']}/requirements", params={"status": "retired"}
    ).json()
    assert by_status["total"] == 1
    assert by_status["items"][0]["id"] == requirement_id
    assert (
        client.get(
            f"{VERSIONS}/{version_2023['id']}/requirements", params={"status": "active"}
        ).json()["total"]
        == 0
    )

    by_priority = client.get(
        f"{VERSIONS}/{version_2023['id']}/requirements", params={"priority": "high"}
    ).json()
    assert by_priority["total"] == 1
    assert (
        client.get(
            f"{VERSIONS}/{version_2023['id']}/requirements", params={"priority": "low"}
        ).json()["total"]
        == 0
    )

    by_code = client.get(
        f"{VERSIONS}/{version_2023['id']}/requirements", params={"code": "a.5.1"}
    ).json()
    assert by_code["total"] == 1

    # 10. requirement detail carries the framework/version/section labels
    #     (spec §34)
    requirement_detail = client.get(f"{REQUIREMENTS}/{requirement_id}").json()
    assert requirement_detail["framework_name"] == framework["name"]
    assert requirement_detail["framework_code"] == "ISO-42001"
    assert requirement_detail["framework_version"] == "2023"
    assert requirement_detail["section_code"] == "A.5.1"
    assert requirement_detail["section_name"] == "AI policy"

    # 11. overview: the six metrics match the constructed state (the seed is
    #     not provisioned yet, so only the journey framework counts)
    overview = client.get(OVERVIEW).json()
    assert overview == {
        "active_frameworks": 1,
        "active_framework_versions": 2,
        "total_requirements": 1,
        "applicable_requirements": 0,
        "under_review_requirements": 0,
        "not_applicable_requirements": 1,
        # RF-06 Ruling 15: merged at the route layer since Task 8 — the
        # journey creates no controls, so its single requirement reads
        # unmapped
        "total_controls": 0,
        "active_controls": 0,
        "mapped_requirements": 0,
        "unmapped_requirements": 1,
        "partially_covered_requirements": 0,
        "controls_without_mappings": 0,
    }

    # 12. error envelopes: duplicate codes, archive-from-draft, section cycle
    duplicate_framework = client.post(FRAMEWORKS, json=_framework_payload(code="iso-42001"))
    assert duplicate_framework.status_code == 409
    assert _error(duplicate_framework)["code"] == "COMPLIANCE_FRAMEWORK_DUPLICATE"

    duplicate_requirement = client.post(
        f"{VERSIONS}/{version_2023['id']}/requirements",
        json={
            "code": "a.5.1",
            "title": "Duplicate",
            "requirement_text": "Duplicate code must be rejected.",
        },
    )
    assert duplicate_requirement.status_code == 409
    assert _error(duplicate_requirement)["code"] == "COMPLIANCE_REQUIREMENT_DUPLICATE"

    draft = _framework(client, code="DRAFT-ONE", name="Draft-only framework")
    archive_from_draft = client.post(f"{FRAMEWORKS}/{draft['id']}/archive")
    assert archive_from_draft.status_code == 409
    assert _error(archive_from_draft)["code"] == "COMPLIANCE_FRAMEWORK_STATUS_INVALID"

    cycle = client.patch(
        f"{SECTIONS}/{section_a5['id']}",
        json={"parent_section_id": section_a5_1["id"]},
    )
    assert cycle.status_code == 400
    assert _error(cycle)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"

    self_parent = client.patch(
        f"{SECTIONS}/{section_a5['id']}",
        json={"parent_section_id": section_a5["id"]},
    )
    assert self_parent.status_code == 400
    assert _error(self_parent)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"

    # 13. audit trail: per-resource history through the existing audit API,
    #     ordered by sequence_no (Ruling 12 / spec §30)
    assert _trail(client, framework_id) == [
        "compliance.framework_created",
        "compliance.framework_activated",
    ]
    assert _trail(client, version_2023["id"]) == [
        "compliance.framework_version_created",
        "compliance.framework_version_activated",
    ]
    assert _trail(client, section_a5["id"]) == ["compliance.requirement_section_created"]
    assert _trail(client, section_a5_1["id"]) == ["compliance.requirement_section_created"]
    assert _trail(client, requirement_id) == [
        "compliance.requirement_created",
        "compliance.requirement_applicability_changed",
        "compliance.requirement_activated",
        "compliance.requirement_retired",
    ]

    journey_events: list[dict] = []
    for resource_id in (
        framework_id,
        version_2023["id"],
        section_a5["id"],
        section_a5_1["id"],
        requirement_id,
    ):
        journey_events.extend(_events(client, resource_id))
    journey_events.sort(key=lambda event: event["sequence_no"])
    ordered_types = [event["event_type"] for event in journey_events]
    assert ordered_types == [
        "compliance.framework_created",
        "compliance.framework_activated",
        "compliance.framework_version_created",
        "compliance.framework_version_activated",
        "compliance.requirement_section_created",
        "compliance.requirement_section_created",
        "compliance.requirement_created",
        "compliance.requirement_applicability_changed",
        "compliance.requirement_activated",
        "compliance.requirement_retired",
    ]
    assert list(dict.fromkeys(ordered_types)) == [
        "compliance.framework_created",
        "compliance.framework_activated",
        "compliance.framework_version_created",
        "compliance.framework_version_activated",
        "compliance.requirement_section_created",
        "compliance.requirement_created",
        "compliance.requirement_applicability_changed",
        "compliance.requirement_activated",
        "compliance.requirement_retired",
    ]

    # 14. synthetic seed: idempotent (1 then 0) and visible in the register
    #     without disturbing the journey framework's counts
    assert seed_compliance_framework(db, TENANT) == 1
    db.commit()
    assert seed_compliance_framework(db, TENANT) == 0
    db.commit()

    seeded = client.get(FRAMEWORKS, params={"search": AI_GOVERNANCE_FRAMEWORK_CODE}).json()
    assert seeded["total"] == 1
    ai_gov = seeded["items"][0]
    assert ai_gov["code"] == AI_GOVERNANCE_FRAMEWORK_CODE
    assert ai_gov["name"] == AI_GOVERNANCE_FRAMEWORK_NAME
    assert ai_gov["status"] == "active"
    assert ai_gov["current_version"] == "1.0"
    assert ai_gov["requirement_count"] == 3
    assert ai_gov["applicable_count"] == 2
    assert ai_gov["under_review_count"] == 1

    unchanged = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert unchanged["current_version"] == "2023"
    assert unchanged["requirement_count"] == 1
    assert unchanged["not_applicable_count"] == 1
    assert unchanged["retired_count"] == 1
    assert {item["version"] for item in unchanged["versions"]} == {"2023", "2027"}


# --- tenant isolation ---------------------------------------------------------


def test_cross_tenant_compliance_isolation(db, client):
    # tenant B stands up a framework, version, section and requirement
    # through the services bound to its own tenant
    framework_service_b = ComplianceFrameworkService(
        db, OTHER_TENANT, request_id="req-e2e-rf05-tenant-b"
    )
    requirement_service_b = ComplianceRequirementService(
        db, OTHER_TENANT, request_id="req-e2e-rf05-tenant-b"
    )
    b_framework = framework_service_b.create(
        ComplianceFrameworkCreate(
            name="Tenant B's framework",
            code="B-ISO",
            framework_type=ComplianceFrameworkType.STANDARD,
        )
    )
    b_version = framework_service_b.create_version(
        b_framework.id,
        ComplianceFrameworkVersionCreate(version="1.0", effective_date=date(2024, 1, 1)),
    )
    b_section = requirement_service_b.create_section(
        b_version.id,
        ComplianceRequirementSectionCreate(code="B-1", name="Tenant B's section"),
    )
    b_requirement = requirement_service_b.create_requirement(
        b_version.id,
        ComplianceRequirementCreate(
            code="B-REQ",
            title="Tenant B's requirement",
            requirement_text="Tenant B keeps this requirement private.",
            section_id=b_section.id,
        ),
    )

    # tenant A owns a framework/version of its own to attempt references from
    a_framework = _framework(client, code="A-ISO", name="Tenant A's framework")
    a_version = _version(client, a_framework["id"], version="1.0")

    # every read and mutation of tenant B's entities is a tenant-scoped 404
    cases = [
        ("get", f"{FRAMEWORKS}/{b_framework.id}", None, "COMPLIANCE_FRAMEWORK_NOT_FOUND"),
        (
            "patch",
            f"{FRAMEWORKS}/{b_framework.id}",
            {"name": "hijack"},
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        (
            "post",
            f"{FRAMEWORKS}/{b_framework.id}/activate",
            None,
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        (
            "post",
            f"{FRAMEWORKS}/{b_framework.id}/archive",
            None,
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        (
            "get",
            f"{FRAMEWORKS}/{b_framework.id}/versions",
            None,
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        (
            "post",
            f"{FRAMEWORKS}/{b_framework.id}/versions",
            {"version": "9.9"},
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        ("get", f"{VERSIONS}/{b_version.id}", None, "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND"),
        (
            "patch",
            f"{VERSIONS}/{b_version.id}",
            {"description": "hijack"},
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "post",
            f"{VERSIONS}/{b_version.id}/activate",
            None,
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "post",
            f"{VERSIONS}/{b_version.id}/retire",
            None,
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "get",
            f"{VERSIONS}/{b_version.id}/sections",
            None,
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "post",
            f"{VERSIONS}/{b_version.id}/sections",
            {"code": "HIJACK", "name": "hijack"},
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "get",
            f"{VERSIONS}/{b_version.id}/requirements",
            None,
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "post",
            f"{VERSIONS}/{b_version.id}/requirements",
            {
                "code": "HIJACK",
                "title": "hijack",
                "requirement_text": "hijack",
            },
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        ("get", f"{SECTIONS}/{b_section.id}", None, "COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND"),
        (
            "patch",
            f"{SECTIONS}/{b_section.id}",
            {"name": "hijack"},
            "COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND",
        ),
        ("delete", f"{SECTIONS}/{b_section.id}", None, "COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND"),
        ("get", f"{REQUIREMENTS}/{b_requirement.id}", None, "COMPLIANCE_REQUIREMENT_NOT_FOUND"),
        (
            "patch",
            f"{REQUIREMENTS}/{b_requirement.id}",
            {"title": "hijack"},
            "COMPLIANCE_REQUIREMENT_NOT_FOUND",
        ),
        (
            "post",
            f"{REQUIREMENTS}/{b_requirement.id}/activate",
            None,
            "COMPLIANCE_REQUIREMENT_NOT_FOUND",
        ),
        (
            "post",
            f"{REQUIREMENTS}/{b_requirement.id}/retire",
            None,
            "COMPLIANCE_REQUIREMENT_NOT_FOUND",
        ),
        (
            "post",
            f"{REQUIREMENTS}/{b_requirement.id}/applicability",
            {"applicability": "applicable"},
            "COMPLIANCE_REQUIREMENT_NOT_FOUND",
        ),
    ]
    for method, path, payload, code in cases:
        if method in {"get", "delete"}:
            response = getattr(client, method)(path)
        else:
            response = getattr(client, method)(path, json=payload)
        assert response.status_code == 404, f"{method} {path}: {response.text}"
        assert _error(response)["code"] == code, f"{method} {path}: {response.text}"

    # the control that makes those rows meaningful: an id that exists nowhere is
    # answered exactly like another tenant's id -- same status, same error code,
    # for all four entity types (spec §28/§38, Ruling 9). Without this, the
    # cross-tenant 404s above could hide a leak that merely differs in shape.
    unknown_id = uuid4()
    unknown_cases = [
        (
            "framework",
            f"{FRAMEWORKS}/{unknown_id}",
            f"{FRAMEWORKS}/{b_framework.id}",
            "COMPLIANCE_FRAMEWORK_NOT_FOUND",
        ),
        (
            "version",
            f"{VERSIONS}/{unknown_id}",
            f"{VERSIONS}/{b_version.id}",
            "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND",
        ),
        (
            "section",
            f"{SECTIONS}/{unknown_id}",
            f"{SECTIONS}/{b_section.id}",
            "COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND",
        ),
        (
            "requirement",
            f"{REQUIREMENTS}/{unknown_id}",
            f"{REQUIREMENTS}/{b_requirement.id}",
            "COMPLIANCE_REQUIREMENT_NOT_FOUND",
        ),
    ]
    for entity, unknown_path, cross_tenant_path, code in unknown_cases:
        unknown = client.get(unknown_path)
        cross_tenant = client.get(cross_tenant_path)
        assert unknown.status_code == 404, f"{entity} {unknown_path}: {unknown.text}"
        assert _error(unknown)["code"] == code, f"{entity} {unknown_path}: {unknown.text}"
        # indistinguishable: unknown id and another tenant's id answer identically
        assert unknown.status_code == cross_tenant.status_code, entity
        assert _error(unknown)["code"] == _error(cross_tenant)["code"], entity

    # cross-tenant references inside a create are indistinguishable from
    # cross-version ones: the same 400, never a 404 (Ruling 9)
    bad_section_ref = client.post(
        f"{VERSIONS}/{a_version['id']}/requirements",
        json={
            "code": "A-REQ",
            "title": "References tenant B",
            "requirement_text": "Must not resolve another tenant's section.",
            "section_id": str(b_section.id),
        },
    )
    assert bad_section_ref.status_code == 400
    assert _error(bad_section_ref)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"

    bad_parent_ref = client.post(
        f"{VERSIONS}/{a_version['id']}/sections",
        json={
            "code": "A-1",
            "name": "References tenant B",
            "parent_section_id": str(b_section.id),
        },
    )
    assert bad_parent_ref.status_code == 400
    assert _error(bad_parent_ref)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"

    # tenant A's register and overview never see tenant B's world
    listed = client.get(FRAMEWORKS).json()
    assert [item["code"] for item in listed["items"]] == ["A-ISO"]
    assert listed["total"] == 1
    overview = client.get(OVERVIEW).json()
    assert overview["total_requirements"] == 0

    # ...while tenant B's rows stay intact and untouched by every attempt
    assert framework_service_b.get(b_framework.id).status == "draft"
    assert framework_service_b.get_version(b_version.id).status == "draft"
    assert requirement_service_b.get_section(b_section.id).code == "B-1"
    assert requirement_service_b.get_requirement(b_requirement.id).status == "draft"


# --- retirement preserves history --------------------------------------------


def test_requirement_retirement_preserves_history(db, client):
    framework = _framework(client, code="RET-ISO", name="Retirement framework")
    framework_id = framework["id"]
    _activate(client, f"{FRAMEWORKS}/{framework_id}/activate")
    version = _version(client, framework_id, version="1.0")
    version_id = version["id"]
    _activate(client, f"{VERSIONS}/{version_id}/activate")
    section = _section(client, version_id, code="S.1", name="Retirement section")

    first = _requirement(
        client,
        version_id,
        code="R-1",
        title="First requirement",
        requirement_text="The first requirement stays on record.",
        section_id=section["id"],
    )
    second = _requirement(
        client,
        version_id,
        code="R-2",
        title="Second requirement",
        requirement_text="The second requirement stays active.",
        section_id=section["id"],
    )
    for requirement in (first, second):
        _activate(client, f"{REQUIREMENTS}/{requirement['id']}/activate")

    before = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert before["requirement_count"] == 2
    assert before["retired_count"] == 0
    assert before["under_review_count"] == 2

    retired = _activate(client, f"{REQUIREMENTS}/{first['id']}/retire")
    assert retired["status"] == "retired"

    # the retired row is still queryable and still in the version's list
    fetched = client.get(f"{REQUIREMENTS}/{first['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "retired"
    listed = client.get(f"{VERSIONS}/{version_id}/requirements").json()
    assert listed["total"] == 2
    assert {item["code"]: item["status"] for item in listed["items"]} == {
        "R-1": "retired",
        "R-2": "active",
    }

    # the retired row still blocks section deletion (rows persist, spec §18)
    delete_attempt = client.delete(f"{SECTIONS}/{section['id']}")
    assert delete_attempt.status_code == 409
    assert _error(delete_attempt)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY"
    assert client.get(f"{SECTIONS}/{section['id']}").status_code == 200

    # counts move but the total never drops silently
    after = client.get(f"{FRAMEWORKS}/{framework_id}").json()
    assert after["requirement_count"] == 2
    assert after["retired_count"] == 1
    assert after["under_review_count"] == 2

    # and the retirement is in the audit trail while the row itself remains
    assert _trail(client, first["id"]) == [
        "compliance.requirement_created",
        "compliance.requirement_activated",
        "compliance.requirement_retired",
    ]
    assert _trail(client, second["id"]) == [
        "compliance.requirement_created",
        "compliance.requirement_activated",
    ]
    persisted = db.scalar(
        sa.select(sa.func.count())
        .select_from(ComplianceRequirement)
        .where(ComplianceRequirement.tenant_id == TENANT)
    )
    assert persisted == 2
