"""API tests: RF-06 control management, requirement mapping and coverage.

Covers the three new routers (controls, control-categories,
control-mappings) plus the two endpoints added to the RF-05 routers
(``GET /requirements/{requirement_id}/controls`` and
``GET /requirement-coverage``): the 201/204/400/404/409/422 envelopes,
the control lifecycle state machine, query-filter and sort whitelists,
detail-time enrichment (category labels, the §27 summary, the §25
coverage fields, the §26 counts, the §37 overview merge) and the
OpenAPI surface (plan Ruling 21: 19 operations on 11 path keys).
"""

from uuid import UUID, uuid4

from app.main import app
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

API = "/api/v1/compliance"
CONTROLS_API = f"{API}/controls"
CATEGORIES_API = f"{API}/control-categories"
MAPPINGS_API = f"{API}/control-mappings"
FRAMEWORKS_API = f"{API}/frameworks"
VERSIONS_API = f"{API}/framework-versions"
REQUIREMENTS_API = f"{API}/requirements"
AUDIT_API = "/api/v1/audit/events"

OTHER_TENANT = UUID("00000000-0000-4000-8000-00000000f00d")

# Ruling 21: the RF-06 OpenAPI surface — 19 operations on 11 path keys.
RF06_PATHS = {
    "/api/v1/compliance/controls": {"get", "post"},
    "/api/v1/compliance/controls/{control_id}": {"get", "patch"},
    "/api/v1/compliance/controls/{control_id}/activate": {"post"},
    "/api/v1/compliance/controls/{control_id}/deactivate": {"post"},
    "/api/v1/compliance/controls/{control_id}/retire": {"post"},
    "/api/v1/compliance/controls/{control_id}/requirements": {"get", "post"},
    "/api/v1/compliance/control-categories": {"get", "post"},
    "/api/v1/compliance/control-categories/{category_id}": {"get", "patch", "delete"},
    "/api/v1/compliance/control-mappings/{mapping_id}": {"get", "patch", "delete"},
    "/api/v1/compliance/requirements/{requirement_id}/controls": {"get"},
    "/api/v1/compliance/requirement-coverage": {"get"},
}


def _error(response) -> dict:
    return response.json()["error"]


def _anon(error: dict, ref) -> str:
    """Messages embed the id; normalize before comparing the unknown-id
    and cross-tenant 404s (Ruling 3: they must be identical)."""
    return error["message"].replace(str(ref), "<id>")


# --- RF-05 seed helpers (framework -> version -> requirement) -----------------


def _framework(client, **overrides) -> dict:
    payload = {"name": "ISO/IEC 27001", "code": "iso-27001", "framework_type": "standard"}
    payload.update(overrides)
    response = client.post(FRAMEWORKS_API, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _version(client, framework_id: str, **overrides) -> dict:
    payload = {"version": "1.0"}
    payload.update(overrides)
    response = client.post(f"{FRAMEWORKS_API}/{framework_id}/versions", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _requirement(client, version_id: str, **overrides) -> dict:
    payload = {
        "code": "req-1",
        "title": "Information security policy",
        "requirement_text": "The organization shall define and publish a policy.",
    }
    payload.update(overrides)
    response = client.post(f"{VERSIONS_API}/{version_id}/requirements", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _activate_framework(client, framework_id: str) -> dict:
    response = client.post(f"{FRAMEWORKS_API}/{framework_id}/activate")
    assert response.status_code == 200, response.text
    return response.json()


def _activate_version(client, version_id: str) -> dict:
    response = client.post(f"{VERSIONS_API}/{version_id}/activate")
    assert response.status_code == 200, response.text
    return response.json()


def _requirement_world(client, **requirement_overrides) -> tuple[dict, dict, dict]:
    """Framework + activated version + one requirement — the RF-05 chain
    the RF-06 mapping tests hang their labels on."""
    framework = _framework(client, name="ISO/IEC 42001", code="iso-42001")
    _activate_framework(client, framework["id"])
    version = _version(client, framework["id"], version="2023")
    _activate_version(client, version["id"])
    requirement = _requirement(client, version["id"], **requirement_overrides)
    return framework, version, requirement


# --- RF-06 API helpers --------------------------------------------------------


def _category_payload(**overrides) -> dict:
    payload = {"code": "AI-GOV", "name": "AI Governance"}
    payload.update(overrides)
    return payload


def _category(client, **overrides) -> dict:
    response = client.post(CATEGORIES_API, json=_category_payload(**overrides))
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
    response = client.post(CONTROLS_API, json=_control_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _activate_control(client, control_id: str) -> dict:
    response = client.post(f"{CONTROLS_API}/{control_id}/activate")
    assert response.status_code == 200, response.text
    return response.json()


def _mapping(client, control_id: str, requirement_id: str, **overrides) -> dict:
    payload = {"requirement_id": requirement_id}
    payload.update(overrides)
    response = client.post(f"{CONTROLS_API}/{control_id}/requirements", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --- cross-tenant seeds (direct service calls on the `db` fixture) ------------


def _foreign_control_service(db) -> ComplianceControlService:
    return ComplianceControlService(
        db, tenant_id=OTHER_TENANT, request_id="req-api-01", actor=None
    )


def _foreign_category(db, code: str = "FOREIGN-CAT"):
    return _foreign_control_service(db).create_category(
        ComplianceControlCategoryCreate(code=code, name=f"{code} category")
    )


def _foreign_framework_service(db) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db, tenant_id=OTHER_TENANT, request_id="req-api-01", actor=None
    )


def _foreign_requirement_service(db) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db, tenant_id=OTHER_TENANT, request_id="req-api-01", actor=None
    )


def _foreign_mapping_service(db) -> ComplianceControlMappingService:
    return ComplianceControlMappingService(
        db, tenant_id=OTHER_TENANT, request_id="req-api-01", actor=None
    )


def _other_pair(db):
    """Another tenant's control and requirement — never visible to the
    API tenant."""
    framework = _foreign_framework_service(db).create(
        ComplianceFrameworkCreate(name="SOC 2", code="soc2", framework_type="standard")
    )
    version = _foreign_framework_service(db).create_version(
        framework.id, ComplianceFrameworkVersionCreate(version="1.0")
    )
    _foreign_framework_service(db).activate_version(version.id)
    requirement = _foreign_requirement_service(db).create_requirement(
        version.id,
        ComplianceRequirementCreate(
            code="cc1.1",
            title="Access control",
            requirement_text="Access control must be maintained.",
        ),
    )
    control = _foreign_control_service(db).create_control(
        ComplianceControlCreate(
            code="FOREIGN-CTRL",
            name="Foreign control",
            objective="Foreign objective.",
        )
    )
    return control, requirement


# --- controls -----------------------------------------------------------------


def test_create_control_returns_201_draft(client):
    response = client.post(CONTROLS_API, json=_control_payload(code=" ai-ctrl-001 "))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["code"] == "AI-CTRL-001"  # trim + upper (Ruling 5)
    assert body["status"] == "draft"  # born draft (Ruling 8)
    assert body["control_type"] == "preventive"
    assert body["implementation_type"] == "manual"
    assert body["mapped_requirements"] == 0
    assert body["primary_mappings"] == 0
    assert body["supporting_mappings"] == 0
    assert body["frameworks_covered"] == 0
    assert body["category_code"] is None


def test_create_control_duplicate_409_envelope(client):
    _control(client)

    response = client.post(CONTROLS_API, json=_control_payload(code=" ai-ctrl-001 "))

    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "COMPLIANCE_CONTROL_DUPLICATE"
    assert error["http_status"] == 409


def test_create_control_validation_422(client):
    missing_objective = _control_payload()
    del missing_objective["objective"]
    missing = client.post(CONTROLS_API, json=missing_objective)
    assert missing.status_code == 422
    assert _error(missing)["code"] == "VALIDATION_ERROR"

    bogus_type = client.post(CONTROLS_API, json=_control_payload(control_type="sideways"))
    assert bogus_type.status_code == 422
    assert _error(bogus_type)["code"] == "VALIDATION_ERROR"

    extra_status = client.post(CONTROLS_API, json=_control_payload(status="active"))
    assert extra_status.status_code == 422
    assert _error(extra_status)["code"] == "VALIDATION_ERROR"

    blank_code = client.post(CONTROLS_API, json=_control_payload(code="   "))
    assert blank_code.status_code == 422
    assert _error(blank_code)["code"] == "VALIDATION_ERROR"


def test_create_control_unknown_category_400_envelope(client):
    response = client.post(CONTROLS_API, json=_control_payload(category_id=str(uuid4())))

    assert response.status_code == 400
    error = _error(response)
    assert error["code"] == "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    assert error["http_status"] == 400


def test_get_control_detail_includes_summary_and_category(client):
    category = _category(client, code="AI-GOV", name="AI Governance")
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    control = _control(client, category_id=category["id"])
    _mapping(client, control["id"], requirement["id"])

    response = client.get(f"{CONTROLS_API}/{control['id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["category_code"] == "AI-GOV"
    assert body["category_name"] == "AI Governance"
    # §27 detail summary
    assert body["mapped_requirements"] == 1
    assert body["primary_mappings"] == 1
    assert body["supporting_mappings"] == 0
    assert body["frameworks_covered"] == 1


def test_control_list_filters(client):
    category = _category(client, code="AI-GOV", name="AI Governance")
    other_category = _category(client, code="SEC-OPS", name="Security operations")
    framework, _, requirement = _requirement_world(client)

    alpha = _control(
        client,
        code="CTRL-A",
        name="Alpha control",
        owner="AI Governance Team",
        control_type="preventive",
        implementation_type="manual",
        frequency="annually",
        category_id=category["id"],
    )
    beta = _control(
        client,
        code="CTRL-B",
        name="Beta control",
        owner="Security Team",
        control_type="detective",
        implementation_type="automated",
        frequency="weekly",
        category_id=other_category["id"],
    )
    _activate_control(client, alpha["id"])
    _mapping(client, alpha["id"], requirement["id"])

    def codes(params: dict) -> list[str]:
        response = client.get(CONTROLS_API, params=params)
        assert response.status_code == 200, response.text
        return [item["code"] for item in response.json()["items"]]

    assert codes({"category_id": category["id"]}) == ["CTRL-A"]
    assert codes({"status": "active"}) == ["CTRL-A"]
    assert codes({"control_type": "detective"}) == ["CTRL-B"]
    assert codes({"implementation_type": "automated"}) == ["CTRL-B"]
    assert codes({"owner": "Security Team"}) == ["CTRL-B"]
    assert codes({"frequency": "annually"}) == ["CTRL-A"]
    assert codes({"search": "beta"}) == ["CTRL-B"]
    assert codes({"framework_id": framework["id"]}) == ["CTRL-A"]

    unknown = client.get(CONTROLS_API, params={"bogus": "x"})
    assert unknown.status_code == 400
    assert _error(unknown)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_sort = client.get(CONTROLS_API, params={"sort_by": "objective"})
    assert bad_sort.status_code == 400
    assert _error(bad_sort)["code"] == "COMPLIANCE_QUERY_INVALID"

    paged = client.get(
        CONTROLS_API, params={"page_size": 1, "sort_by": "code", "sort_order": "asc"}
    )
    assert paged.status_code == 200, paged.text
    page = paged.json()
    assert page["total"] == 2
    assert page["total_pages"] == 2
    assert len(page["items"]) == 1
    assert page["items"][0]["code"] == "CTRL-A"

    listed = client.get(CONTROLS_API).json()
    row = next(item for item in listed["items"] if item["id"] == beta["id"])
    assert row["category_code"] == "SEC-OPS"
    assert row["category_name"] == "Security operations"
    assert row["mapped_requirements"] == 0  # list rows stay light (§35)


def test_patch_control_updates_name_and_owner(client):
    control = _control(client, owner="Old Owner")
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    _mapping(client, control["id"], requirement["id"])

    response = client.patch(
        f"{CONTROLS_API}/{control['id']}",
        json={"name": "Renamed control", "owner": "New Owner"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == control["id"]
    assert body["code"] == control["code"]
    assert body["name"] == "Renamed control"
    assert body["owner"] == "New Owner"
    # the write response echoes the live §27 counters, not zeros
    assert body["mapped_requirements"] == 1
    assert body["primary_mappings"] == 1
    assert body["supporting_mappings"] == 0
    assert body["frameworks_covered"] == 1


def test_patch_control_rejects_status_422(client):
    control = _control(client)

    response = client.patch(f"{CONTROLS_API}/{control['id']}", json={"status": "active"})

    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


def test_control_activate_deactivate_retire_flow(client):
    control = _control(client)

    activated = client.post(f"{CONTROLS_API}/{control['id']}/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    deactivated = client.post(f"{CONTROLS_API}/{control['id']}/deactivate")
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["status"] == "inactive"

    reactivated = client.post(f"{CONTROLS_API}/{control['id']}/activate")
    assert reactivated.status_code == 200, reactivated.text
    assert reactivated.json()["status"] == "active"

    retired = client.post(f"{CONTROLS_API}/{control['id']}/retire")
    assert retired.status_code == 200, retired.text
    assert retired.json()["status"] == "retired"

    again = client.post(f"{CONTROLS_API}/{control['id']}/activate")
    assert again.status_code == 409
    assert _error(again)["code"] == "COMPLIANCE_CONTROL_STATUS_INVALID"


def test_control_404_envelope(client, db):
    unknown_id = uuid4()
    unknown = client.get(f"{CONTROLS_API}/{unknown_id}")
    assert unknown.status_code == 404

    foreign = _foreign_control_service(db).create_control(
        ComplianceControlCreate(
            code="FOREIGN-CTRL",
            name="Foreign control",
            objective="Foreign objective.",
        )
    )
    cross = client.get(f"{CONTROLS_API}/{foreign.id}")
    assert cross.status_code == 404

    unknown_error = _error(unknown)
    cross_error = _error(cross)
    assert unknown_error["code"] == "COMPLIANCE_CONTROL_NOT_FOUND"
    assert cross_error["code"] == "COMPLIANCE_CONTROL_NOT_FOUND"
    assert _anon(unknown_error, unknown_id) == _anon(cross_error, foreign.id)


# --- categories ---------------------------------------------------------------


def test_create_category_returns_201_and_duplicate_409(client):
    response = client.post(CATEGORIES_API, json={"code": " ai-gov ", "name": "AI Governance"})

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["code"] == "AI-GOV"
    assert body["name"] == "AI Governance"
    assert body["control_count"] == 0

    duplicate = client.post(CATEGORIES_API, json=_category_payload())
    assert duplicate.status_code == 409
    error = _error(duplicate)
    assert error["code"] == "COMPLIANCE_CONTROL_CATEGORY_DUPLICATE"
    assert error["http_status"] == 409


def test_category_list_carries_control_count(client):
    _empty = _category(client, code="EMPTY-CAT", name="Empty")
    busy = _category(client, code="BUSY-CAT", name="Busy")
    _control(client, code="CTRL-1", category_id=busy["id"])
    _control(client, code="CTRL-2", category_id=busy["id"])

    response = client.get(CATEGORIES_API)

    assert response.status_code == 200, response.text
    body = response.json()
    counts = {item["code"]: item["control_count"] for item in body["items"]}
    assert counts == {"EMPTY-CAT": 0, "BUSY-CAT": 2}
    assert body["total"] == 2


def test_patch_category_updates_name(client):
    category = _category(client)

    response = client.patch(f"{CATEGORIES_API}/{category['id']}", json={"name": "Governance"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == category["id"]
    assert body["code"] == category["code"]
    assert body["name"] == "Governance"


def test_delete_category_204_then_get_404(client):
    category = _category(client)

    response = client.delete(f"{CATEGORIES_API}/{category['id']}")

    assert response.status_code == 204
    assert response.content == b""

    fetched = client.get(f"{CATEGORIES_API}/{category['id']}")
    assert fetched.status_code == 404
    assert _error(fetched)["code"] == "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"


def test_delete_category_with_control_409(client):
    category = _category(client)
    _control(client, category_id=category["id"])

    response = client.delete(f"{CATEGORIES_API}/{category['id']}")

    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY"
    assert error["http_status"] == 409
    # the category is still there
    assert client.get(f"{CATEGORIES_API}/{category['id']}").status_code == 200


def test_category_404_envelope(client, db):
    unknown_id = uuid4()
    unknown = client.get(f"{CATEGORIES_API}/{unknown_id}")
    assert unknown.status_code == 404

    foreign = _foreign_category(db, code="FOREIGN-CAT")
    cross = client.get(f"{CATEGORIES_API}/{foreign.id}")
    assert cross.status_code == 404

    unknown_error = _error(unknown)
    cross_error = _error(cross)
    assert unknown_error["code"] == "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"
    assert cross_error["code"] == "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"
    assert _anon(unknown_error, unknown_id) == _anon(cross_error, foreign.id)


# --- control <-> requirement mappings -----------------------------------------


def test_create_mapping_returns_201_nested(client):
    framework, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    control = _control(client)

    response = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": requirement["id"]},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["control_id"] == control["id"]
    assert body["requirement_id"] == requirement["id"]
    assert body["mapping_type"] == "primary"
    assert body["coverage"] == "full"
    # control-centric labels (the unused side stays None)
    assert body["requirement_code"] == "A-5-1"
    assert body["requirement_title"] == "AI policy"
    assert body["requirement_status"] == "draft"
    assert body["framework_id"] == framework["id"]
    assert body["framework_code"] == "ISO-42001"
    assert body["framework_name"] == "ISO/IEC 42001"
    assert body["framework_version"] == "2023"
    assert body["control_code"] is None


def test_create_mapping_duplicate_409(client):
    _, _, requirement = _requirement_world(client)
    control = _control(client)
    _mapping(client, control["id"], requirement["id"])

    response = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": requirement["id"]},
    )

    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE"
    assert error["http_status"] == 409


def test_create_mapping_retired_requirement_409(client):
    _, _, requirement = _requirement_world(client)
    control = _control(client)
    assert (
        client.post(f"{REQUIREMENTS_API}/{requirement['id']}/activate").status_code == 200
    )
    assert client.post(f"{REQUIREMENTS_API}/{requirement['id']}/retire").status_code == 200

    response = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": requirement["id"]},
    )

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"


def test_create_mapping_retired_control_409(client):
    _, _, requirement = _requirement_world(client)
    control = _control(client)
    _activate_control(client, control["id"])
    assert client.post(f"{CONTROLS_API}/{control['id']}/retire").status_code == 200

    response = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": requirement["id"]},
    )

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_CONTROL_STATUS_INVALID"


def test_create_mapping_validation_422(client):
    control = _control(client)

    missing = client.post(f"{CONTROLS_API}/{control['id']}/requirements", json={})
    assert missing.status_code == 422
    assert _error(missing)["code"] == "VALIDATION_ERROR"

    bogus = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": str(uuid4()), "mapping_type": "sideways"},
    )
    assert bogus.status_code == 422
    assert _error(bogus)["code"] == "VALIDATION_ERROR"

    extra = client.post(
        f"{CONTROLS_API}/{control['id']}/requirements",
        json={"requirement_id": str(uuid4()), "bogus": 1},
    )
    assert extra.status_code == 422
    assert _error(extra)["code"] == "VALIDATION_ERROR"


def test_control_requirements_list_labels_and_filters(client):
    framework, version, first = _requirement_world(client, code="a-5-1", title="AI policy")
    second = _requirement(client, version["id"], code="a-5-2", title="AI roles")
    other_framework = _framework(client, name="SOC 2", code="soc2")
    other_version = _version(client, other_framework["id"], version="1.0")
    _activate_version(client, other_version["id"])
    third = _requirement(
        client, other_version["id"], code="cc1.1", title="Access control"
    )

    control = _control(client, code="CTRL-1")
    _mapping(client, control["id"], first["id"])
    _mapping(
        client,
        control["id"],
        second["id"],
        mapping_type="supporting",
        coverage="partial",
    )
    _mapping(client, control["id"], third["id"])

    def rows(params: dict | None = None) -> list[dict]:
        response = client.get(
            f"{CONTROLS_API}/{control['id']}/requirements", params=params or {}
        )
        assert response.status_code == 200, response.text
        return response.json()["items"]

    by_code = {row["requirement_code"]: row for row in rows()}
    assert set(by_code) == {"A-5-1", "A-5-2", "CC1.1"}
    # control-centric rows carry the requirement + framework labels
    assert by_code["A-5-1"]["requirement_title"] == "AI policy"
    assert by_code["A-5-1"]["requirement_status"] == "draft"
    assert by_code["A-5-1"]["framework_id"] == framework["id"]
    assert by_code["A-5-1"]["framework_code"] == "ISO-42001"
    assert by_code["A-5-1"]["framework_name"] == "ISO/IEC 42001"
    assert by_code["A-5-1"]["framework_version"] == "2023"
    assert by_code["A-5-1"]["control_code"] is None  # unused side stays None
    assert by_code["A-5-1"]["mapping_type"] == "primary"
    assert by_code["A-5-1"]["coverage"] == "full"
    assert by_code["A-5-2"]["mapping_type"] == "supporting"
    assert by_code["A-5-2"]["coverage"] == "partial"

    def codes(params: dict) -> set[str]:
        return {row["requirement_code"] for row in rows(params)}

    assert codes({"mapping_type": "primary"}) == {"A-5-1", "CC1.1"}
    assert codes({"coverage": "partial"}) == {"A-5-2"}
    assert codes({"framework_id": framework["id"]}) == {"A-5-1", "A-5-2"}
    assert codes({"framework_version_id": other_version["id"]}) == {"CC1.1"}

    unknown = client.get(
        f"{CONTROLS_API}/{control['id']}/requirements", params={"status": "active"}
    )
    assert unknown.status_code == 400
    assert _error(unknown)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_sort = client.get(
        f"{CONTROLS_API}/{control['id']}/requirements", params={"sort_by": "name"}
    )
    assert bad_sort.status_code == 400
    assert _error(bad_sort)["code"] == "COMPLIANCE_QUERY_INVALID"


def test_requirement_controls_list_labels_and_filters(client):
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    primary = _control(
        client, code="CTRL-1", name="Primary control", owner="AI Governance Team"
    )
    supporting = _control(
        client, code="CTRL-2", name="Supporting control", control_type="detective"
    )
    _mapping(client, primary["id"], requirement["id"])
    _mapping(
        client,
        supporting["id"],
        requirement["id"],
        mapping_type="supporting",
        coverage="partial",
    )

    def rows(params: dict | None = None) -> list[dict]:
        response = client.get(
            f"{REQUIREMENTS_API}/{requirement['id']}/controls", params=params or {}
        )
        assert response.status_code == 200, response.text
        return response.json()["items"]

    by_code = {row["control_code"]: row for row in rows()}
    assert set(by_code) == {"CTRL-1", "CTRL-2"}
    # requirement-centric rows carry the control labels
    assert by_code["CTRL-1"]["control_name"] == "Primary control"
    assert by_code["CTRL-1"]["control_type"] == "preventive"
    assert by_code["CTRL-1"]["control_status"] == "draft"
    assert by_code["CTRL-1"]["control_owner"] == "AI Governance Team"
    assert by_code["CTRL-1"]["requirement_code"] is None  # unused side stays None
    assert by_code["CTRL-2"]["mapping_type"] == "supporting"
    assert by_code["CTRL-2"]["coverage"] == "partial"

    def codes(params: dict) -> set[str]:
        return {row["control_code"] for row in rows(params)}

    assert codes({"mapping_type": "supporting"}) == {"CTRL-2"}
    assert codes({"coverage": "full"}) == {"CTRL-1"}

    # a requirement belongs to exactly one framework version, so framework
    # filters are meaningless here and rejected as unknown keys (Ruling 17)
    rejected = client.get(
        f"{REQUIREMENTS_API}/{requirement['id']}/controls",
        params={"framework_id": str(uuid4())},
    )
    assert rejected.status_code == 400
    assert _error(rejected)["code"] == "COMPLIANCE_QUERY_INVALID"


def test_get_mapping_detail(client):
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    control = _control(client, code="CTRL-1")
    mapping = _mapping(client, control["id"], requirement["id"])

    response = client.get(f"{MAPPINGS_API}/{mapping['id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == mapping["id"]
    assert body["mapping_type"] == "primary"
    assert body["coverage"] == "full"
    # direction-neutral detail: both sides resolve, both label sets fill
    assert body["requirement_code"] == "A-5-1"
    assert body["framework_code"] == "ISO-42001"
    assert body["control_code"] == "CTRL-1"
    assert body["control_name"] == "AI Governance Policy Control"


def test_patch_mapping_updates_type_coverage_rationale(client):
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    control = _control(client)
    mapping = _mapping(client, control["id"], requirement["id"])

    response = client.patch(
        f"{MAPPINGS_API}/{mapping['id']}",
        json={
            "mapping_type": "supporting",
            "coverage": "partial",
            "rationale": "Only partly covers the requirement.",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mapping_type"] == "supporting"
    assert body["coverage"] == "partial"
    assert body["rationale"] == "Only partly covers the requirement."

    # an explicit null clears the rationale (Ruling 9) while the pair stays
    cleared = client.patch(f"{MAPPINGS_API}/{mapping['id']}", json={"rationale": None})
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["rationale"] is None
    assert body["mapping_type"] == "supporting"
    assert body["control_id"] == control["id"]
    assert body["requirement_id"] == requirement["id"]


def test_delete_mapping_204_emits_unmapped_audit(client):
    _, _, requirement = _requirement_world(client, code="a-5-1", title="AI policy")
    control = _control(client)
    mapping = _mapping(client, control["id"], requirement["id"])

    response = client.delete(f"{MAPPINGS_API}/{mapping['id']}")

    assert response.status_code == 204
    assert response.content == b""

    events = client.get(AUDIT_API, params={"resource_id": mapping["id"]})
    assert events.status_code == 200, events.text
    event_types = [item["event_type"] for item in events.json()["items"]]
    assert "compliance.control_requirement_unmapped" in event_types

    fetched = client.get(f"{MAPPINGS_API}/{mapping['id']}")
    assert fetched.status_code == 404
    assert _error(fetched)["code"] == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND"


def test_mapping_404_envelope(client, db):
    unknown_id = uuid4()
    unknown = client.get(f"{MAPPINGS_API}/{unknown_id}")
    assert unknown.status_code == 404

    other_control, other_requirement = _other_pair(db)
    foreign = _foreign_mapping_service(db).create_mapping(
        other_control.id,
        ComplianceControlRequirementMappingCreate(requirement_id=other_requirement.id),
    )
    cross = client.get(f"{MAPPINGS_API}/{foreign.id}")
    assert cross.status_code == 404

    unknown_error = _error(unknown)
    cross_error = _error(cross)
    assert unknown_error["code"] == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND"
    assert cross_error["code"] == "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND"
    assert _anon(unknown_error, unknown_id) == _anon(cross_error, foreign.id)


# --- RF-05 additive surfaces (Ruling 15/16) -----------------------------------


def test_requirement_detail_includes_coverage_fields(client):
    _, version, full_req = _requirement_world(client, code="a-5-1", title="AI policy")
    partial_req = _requirement(client, version["id"], code="a-5-2", title="AI roles")
    unmapped_req = _requirement(client, version["id"], code="a-5-3", title="AI inventory")
    control = _control(client)
    _mapping(client, control["id"], full_req["id"])
    _mapping(
        client,
        control["id"],
        partial_req["id"],
        mapping_type="supporting",
        coverage="partial",
    )

    full_body = client.get(f"{REQUIREMENTS_API}/{full_req['id']}").json()
    assert full_body["mapped_control_count"] == 1
    assert full_body["primary_control_count"] == 1
    assert full_body["supporting_control_count"] == 0
    assert full_body["full_coverage_count"] == 1
    assert full_body["partial_coverage_count"] == 0
    assert full_body["coverage"] == "full"

    partial_body = client.get(f"{REQUIREMENTS_API}/{partial_req['id']}").json()
    assert partial_body["mapped_control_count"] == 1
    assert partial_body["primary_control_count"] == 0
    assert partial_body["supporting_control_count"] == 1
    assert partial_body["full_coverage_count"] == 0
    assert partial_body["partial_coverage_count"] == 1
    assert partial_body["coverage"] == "partial"

    unmapped_body = client.get(f"{REQUIREMENTS_API}/{unmapped_req['id']}").json()
    assert unmapped_body["mapped_control_count"] == 0
    assert unmapped_body["primary_control_count"] == 0
    assert unmapped_body["supporting_control_count"] == 0
    assert unmapped_body["full_coverage_count"] == 0
    assert unmapped_body["partial_coverage_count"] == 0
    assert unmapped_body["coverage"] == "unmapped"


def test_requirement_list_includes_coverage_fields(client):
    _, version, mapped = _requirement_world(client, code="a-5-1", title="AI policy")
    _requirement(client, version["id"], code="a-5-2", title="AI roles")
    control = _control(client)
    _mapping(client, control["id"], mapped["id"])

    response = client.get(f"{VERSIONS_API}/{version['id']}/requirements")

    assert response.status_code == 200, response.text
    rows = {row["code"]: row for row in response.json()["items"]}
    assert rows["A-5-1"]["mapped_control_count"] == 1
    assert rows["A-5-1"]["primary_control_count"] == 1
    assert rows["A-5-1"]["supporting_control_count"] == 0
    assert rows["A-5-1"]["full_coverage_count"] == 1
    assert rows["A-5-1"]["partial_coverage_count"] == 0
    assert rows["A-5-1"]["coverage"] == "full"
    assert rows["A-5-2"]["mapped_control_count"] == 0
    assert rows["A-5-2"]["coverage"] == "unmapped"
    # list rows stay light on context labels (RF-05 contract unchanged)
    assert rows["A-5-1"]["framework_name"] is None
    assert rows["A-5-1"]["framework_code"] is None


def test_framework_detail_includes_mapped_unmapped_counts(client):
    framework = _framework(client)
    _activate_framework(client, framework["id"])
    version = _version(client, framework["id"])
    _activate_version(client, version["id"])
    first = _requirement(client, version["id"], code="req-1")
    _requirement(client, version["id"], code="req-2")
    control = _control(client)
    _mapping(client, control["id"], first["id"])

    # Ruling 14: a draft version's requirements are out of scope
    draft_version = _version(client, framework["id"], version="2.0")
    _requirement(client, draft_version["id"], code="req-3")

    response = client.get(f"{FRAMEWORKS_API}/{framework['id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requirement_count"] == 2
    assert body["mapped_requirement_count"] == 1
    assert body["unmapped_requirement_count"] == 1
    assert (
        body["mapped_requirement_count"] + body["unmapped_requirement_count"]
        == body["requirement_count"]
    )

    # the framework list stays light — no coverage counts on list rows
    listed = client.get(FRAMEWORKS_API).json()
    row = next(item for item in listed["items"] if item["id"] == framework["id"])
    assert row["mapped_requirement_count"] == 0
    assert row["unmapped_requirement_count"] == 0


def test_overview_includes_rf06_metrics(client):
    framework = _framework(client)
    _activate_framework(client, framework["id"])
    version = _version(client, framework["id"])
    _activate_version(client, version["id"])
    first = _requirement(client, version["id"], code="req-1")
    second = _requirement(client, version["id"], code="req-2")
    _requirement(client, version["id"], code="req-3")
    mapped_control = _control(client, code="CTRL-1")
    bare_control = _control(client, code="CTRL-2")
    _mapping(client, mapped_control["id"], first["id"])
    _mapping(
        client,
        mapped_control["id"],
        second["id"],
        mapping_type="supporting",
        coverage="partial",
    )
    _activate_control(client, mapped_control["id"])
    _activate_control(client, bare_control["id"])

    response = client.get(f"{API}/overview")

    assert response.status_code == 200, response.text
    body = response.json()
    # RF-05 keys unchanged
    assert body["total_requirements"] == 3
    # RF-06 metrics merged at the route layer (Ruling 15)
    assert body["total_controls"] == 2
    assert body["active_controls"] == 2
    assert body["mapped_requirements"] == 2  # req-1 full + req-2 partial
    assert body["unmapped_requirements"] == 1  # req-3
    assert body["partially_covered_requirements"] == 1  # req-2
    assert body["controls_without_mappings"] == 1  # CTRL-2


# --- requirement coverage view (spec §36) -------------------------------------


def test_requirement_coverage_endpoint(client):
    framework, version, full_req = _requirement_world(client, code="a-5-1", title="AI policy")
    partial_req = _requirement(client, version["id"], code="a-5-2", title="AI roles")
    unmapped_req = _requirement(client, version["id"], code="a-5-3", title="AI inventory")
    other_framework = _framework(client, name="SOC 2", code="soc2")
    other_version = _version(client, other_framework["id"], version="1.0")
    _activate_version(client, other_version["id"])
    other_req = _requirement(
        client, other_version["id"], code="cc1.1", title="Access control"
    )
    # Ruling 14: a draft version stays out of the default view
    draft_version = _version(client, framework["id"], version="2.0")
    _requirement(client, draft_version["id"], code="a-5-9", title="Draft only")

    control = _control(client, code="CTRL-1")
    _mapping(client, control["id"], full_req["id"])
    _mapping(
        client,
        control["id"],
        partial_req["id"],
        mapping_type="supporting",
        coverage="partial",
    )

    def page(params: dict | None = None) -> dict:
        response = client.get(f"{API}/requirement-coverage", params=params or {})
        assert response.status_code == 200, response.text
        return response.json()

    body = page()
    assert set(body) == {"items", "page", "page_size", "total", "total_pages"}
    assert body["total"] == 4
    assert body["total_pages"] == 1
    # default order: requirement code ascending
    assert [row["requirement_code"] for row in body["items"]] == [
        "A-5-1",
        "A-5-2",
        "A-5-3",
        "CC1.1",
    ]

    by_code = {row["requirement_code"]: row for row in body["items"]}
    full_row = by_code["A-5-1"]
    assert full_row["requirement_title"] == "AI policy"
    assert full_row["requirement_status"] == "draft"
    assert full_row["framework_id"] == framework["id"]
    assert full_row["framework_code"] == "ISO-42001"
    assert full_row["framework_name"] == "ISO/IEC 42001"
    assert full_row["framework_version"] == "2023"
    assert full_row["mapped_controls"] == 1
    assert full_row["primary_controls"] == 1
    assert full_row["supporting_controls"] == 0
    assert full_row["coverage"] == "full"

    partial_row = by_code["A-5-2"]
    assert partial_row["mapped_controls"] == 1
    assert partial_row["primary_controls"] == 0
    assert partial_row["supporting_controls"] == 1
    assert partial_row["coverage"] == "partial"

    unmapped_row = by_code["A-5-3"]
    assert unmapped_row["requirement_id"] == unmapped_req["id"]
    assert unmapped_row["mapped_controls"] == 0
    assert unmapped_row["primary_controls"] == 0
    assert unmapped_row["supporting_controls"] == 0
    assert unmapped_row["coverage"] == "unmapped"
    assert by_code["CC1.1"]["requirement_id"] == other_req["id"]
    assert by_code["CC1.1"]["framework_code"] == "SOC2"

    def codes(params: dict) -> list[str]:
        return [row["requirement_code"] for row in page(params)["items"]]

    assert codes({"coverage": "full"}) == ["A-5-1"]
    assert codes({"coverage": "partial"}) == ["A-5-2"]
    assert codes({"coverage": "unmapped"}) == ["A-5-3", "CC1.1"]
    assert codes({"framework_id": framework["id"]}) == [
        "A-5-1",
        "A-5-2",
        "A-5-3",
    ]
    assert codes({"framework_id": other_framework["id"]}) == ["CC1.1"]
    assert codes({"framework_version_id": other_version["id"]}) == ["CC1.1"]
    # explicit version beats the active-version scope (Ruling 14)
    assert codes({"framework_version_id": draft_version["id"]}) == ["A-5-9"]

    second_page = page({"page": 2, "page_size": 3})
    assert second_page["page"] == 2
    assert second_page["page_size"] == 3
    assert second_page["total"] == 4
    assert second_page["total_pages"] == 2
    assert [row["requirement_code"] for row in second_page["items"]] == ["CC1.1"]

    unknown = client.get(f"{API}/requirement-coverage", params={"status": "active"})
    assert unknown.status_code == 400
    assert _error(unknown)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_coverage = client.get(f"{API}/requirement-coverage", params={"coverage": "bogus"})
    assert bad_coverage.status_code == 400
    assert _error(bad_coverage)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_sort = client.get(f"{API}/requirement-coverage", params={"sort_by": "title"})
    assert bad_sort.status_code == 400
    assert _error(bad_sort)["code"] == "COMPLIANCE_QUERY_INVALID"

    # created_at is whitelisted (Ruling 17), so the derived table has to
    # carry it: sorting by it must return the rows, not a 500
    newest_first = page({"sort_by": "created_at", "sort_order": "desc"})
    assert [row["requirement_code"] for row in newest_first["items"]] == [
        "CC1.1",
        "A-5-3",
        "A-5-2",
        "A-5-1",
    ]


# --- OpenAPI contract (Ruling 21) ---------------------------------------------


def test_openapi_lists_control_paths(client):
    paths = app.openapi()["paths"]

    for path, methods in RF06_PATHS.items():
        assert path in paths, path
        assert methods == set(paths[path]), path
    assert sum(len(methods) for methods in RF06_PATHS.values()) == 19
