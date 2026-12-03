"""API tests: RF-05 compliance framework, version, section and requirement
REST endpoints.

Covers the five routers (frameworks, framework-versions, sections,
requirements, overview): the 201/400/404/409/422 envelopes, the lifecycle
state machines, query filters/sort whitelist, detail-time enrichment
(current version, requirement counts, context labels) and the OpenAPI
surface (plan Ruling 14: 25 operations on 16 path keys).
"""

from uuid import uuid4

from app.main import app

API = "/api/v1/compliance"
FRAMEWORKS_API = f"{API}/frameworks"
VERSIONS_API = f"{API}/framework-versions"
SECTIONS_API = f"{API}/sections"
REQUIREMENTS_API = f"{API}/requirements"


def _error(response) -> dict:
    return response.json()["error"]


def _framework_payload(**overrides) -> dict:
    payload = {
        "name": "ISO/IEC 27001",
        "code": "iso-27001",
        "description": "Information security management",
        "publisher": "ISO",
        "framework_type": "standard",
        "website_url": "https://www.iso.org/standard/27001",
    }
    payload.update(overrides)
    return payload


def _framework(client, **overrides) -> dict:
    response = client.post(FRAMEWORKS_API, json=_framework_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _version_payload(**overrides) -> dict:
    payload = {
        "version": "1.0",
        "release_date": "2023-01-01",
        "effective_date": "2023-02-01",
        "description": "First edition",
    }
    payload.update(overrides)
    return payload


def _version(client, framework_id: str, **overrides) -> dict:
    response = client.post(f"{FRAMEWORKS_API}/{framework_id}/versions", json=_version_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _section_payload(**overrides) -> dict:
    payload = {"code": "sec-1", "name": "Governance", "sort_order": 0}
    payload.update(overrides)
    return payload


def _section(client, version_id: str, **overrides) -> dict:
    response = client.post(f"{VERSIONS_API}/{version_id}/sections", json=_section_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _requirement_payload(**overrides) -> dict:
    payload = {
        "code": "req-1",
        "title": "Information security policy",
        "requirement_text": "The organization shall define and publish an information security policy.",
        "priority": "medium",
    }
    payload.update(overrides)
    return payload


def _requirement(client, version_id: str, **overrides) -> dict:
    response = client.post(
        f"{VERSIONS_API}/{version_id}/requirements", json=_requirement_payload(**overrides)
    )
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


# --- frameworks ---------------------------------------------------------------


def test_create_framework_returns_201_draft(client):
    response = client.post(FRAMEWORKS_API, json=_framework_payload(code="iso-27001"))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["code"] == "ISO-27001"
    assert body["name"] == "ISO/IEC 27001"
    assert body["status"] == "draft"
    assert body["framework_type"] == "standard"
    assert body["current_version"] is None
    assert body["requirement_count"] == 0
    assert body["applicable_count"] == 0
    assert body["under_review_count"] == 0
    assert body["not_applicable_count"] == 0
    assert body["retired_count"] == 0
    assert body["versions"] == []


def test_create_framework_duplicate_409_envelope(client):
    _framework(client)

    response = client.post(FRAMEWORKS_API, json=_framework_payload(code="iso-27001"))

    assert response.status_code == 409
    error = _error(response)
    assert error["code"] == "COMPLIANCE_FRAMEWORK_DUPLICATE"
    assert error["http_status"] == 409


def test_create_framework_validation_422(client):
    missing_name = _framework_payload()
    del missing_name["name"]
    response = client.post(FRAMEWORKS_API, json=missing_name)
    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"

    bogus_type = client.post(FRAMEWORKS_API, json=_framework_payload(framework_type="bogus"))
    assert bogus_type.status_code == 422
    assert _error(bogus_type)["code"] == "VALIDATION_ERROR"

    extra_status = client.post(FRAMEWORKS_API, json=_framework_payload(status="active"))
    assert extra_status.status_code == 422
    assert _error(extra_status)["code"] == "VALIDATION_ERROR"

    blank_code = client.post(FRAMEWORKS_API, json=_framework_payload(code="   "))
    assert blank_code.status_code == 422
    assert _error(blank_code)["code"] == "VALIDATION_ERROR"


def test_get_framework_detail_includes_versions_and_counts(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    _activate_version(client, version["id"])
    _requirement(client, version["id"], code="req-1")
    _requirement(client, version["id"], code="req-2")

    response = client.get(f"{FRAMEWORKS_API}/{framework['id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["current_version"] == "1.0"
    assert body["requirement_count"] == 2
    assert body["applicable_count"] == 0
    assert body["under_review_count"] == 2
    assert body["not_applicable_count"] == 0
    assert body["retired_count"] == 0
    assert len(body["versions"]) == 1
    assert body["versions"][0]["id"] == version["id"]
    assert body["versions"][0]["version"] == "1.0"
    assert body["versions"][0]["requirement_count"] == 2

    listed = client.get(FRAMEWORKS_API).json()
    row = next(item for item in listed["items"] if item["id"] == framework["id"])
    assert row["current_version"] == "1.0"
    assert row["requirement_count"] == 2
    assert row["versions"] == []


def test_framework_list_filters(client):
    iso = _framework(client, code="iso-27001", name="ISO 27001", framework_type="standard")
    _framework(
        client,
        code="gdpr",
        name="GDPR Regulation",
        framework_type="regulatory",
        publisher="EU",
    )
    _framework(
        client,
        code="soc-2",
        name="SOC 2",
        framework_type="certification",
        publisher="AICPA",
    )
    _activate_framework(client, iso["id"])

    by_type = client.get(FRAMEWORKS_API, params={"framework_type": "standard"}).json()
    assert by_type["total"] == 1
    assert by_type["items"][0]["code"] == "ISO-27001"

    by_status = client.get(FRAMEWORKS_API, params={"status": "active"}).json()
    assert by_status["total"] == 1
    assert by_status["items"][0]["code"] == "ISO-27001"

    by_publisher = client.get(FRAMEWORKS_API, params={"publisher": "iso"}).json()
    assert by_publisher["total"] == 1
    assert by_publisher["items"][0]["code"] == "ISO-27001"

    by_search = client.get(FRAMEWORKS_API, params={"search": "GDPR"}).json()
    assert by_search["total"] == 1
    assert by_search["items"][0]["code"] == "GDPR"

    unknown = client.get(FRAMEWORKS_API, params={"bogus": "x"})
    assert unknown.status_code == 400
    assert _error(unknown)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_sort = client.get(FRAMEWORKS_API, params={"sort_by": "nope"})
    assert bad_sort.status_code == 400
    assert _error(bad_sort)["code"] == "COMPLIANCE_QUERY_INVALID"


def test_framework_enum_filters_case_insensitive(client):
    framework = _framework(client, code="iso-27001", framework_type="standard")
    _activate_framework(client, framework["id"])

    by_type = client.get(FRAMEWORKS_API, params={"framework_type": "STANDARD"})
    assert by_type.status_code == 200, by_type.text
    body = by_type.json()
    assert body["total"] == 1
    assert body["items"][0]["code"] == "ISO-27001"

    by_status = client.get(FRAMEWORKS_API, params={"status": "ACTIVE"})
    assert by_status.status_code == 200, by_status.text
    assert by_status.json()["total"] == 1

    bogus = client.get(FRAMEWORKS_API, params={"status": "not_a_status"})
    assert bogus.status_code == 400
    assert _error(bogus)["code"] == "COMPLIANCE_QUERY_INVALID"


def test_patch_framework_updates_name(client):
    framework = _framework(client)

    response = client.patch(
        f"{FRAMEWORKS_API}/{framework['id']}", json={"name": "ISO/IEC 27001:2022"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "ISO/IEC 27001:2022"
    assert body["code"] == "ISO-27001"
    assert body["status"] == "draft"


def test_patch_framework_rejects_status_422(client):
    framework = _framework(client)

    response = client.patch(f"{FRAMEWORKS_API}/{framework['id']}", json={"status": "active"})

    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


def test_framework_activate_archive_flow(client):
    framework = _framework(client)

    activated = _activate_framework(client, framework["id"])
    assert activated["status"] == "active"

    archived = client.post(f"{FRAMEWORKS_API}/{framework['id']}/archive")
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"

    again = client.post(f"{FRAMEWORKS_API}/{framework['id']}/activate")
    assert again.status_code == 409
    assert _error(again)["code"] == "COMPLIANCE_FRAMEWORK_STATUS_INVALID"


def test_framework_404_envelope(client):
    response = client.get(f"{FRAMEWORKS_API}/{uuid4()}")

    assert response.status_code == 404
    error = _error(response)
    assert error["code"] == "COMPLIANCE_FRAMEWORK_NOT_FOUND"
    assert error["http_status"] == 404


# --- framework versions -------------------------------------------------------


def test_create_version_returns_201(client):
    framework = _framework(client)

    response = client.post(f"{FRAMEWORKS_API}/{framework['id']}/versions", json=_version_payload())

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["framework_id"] == framework["id"]
    assert body["version"] == "1.0"
    assert body["status"] == "draft"
    assert body["requirement_count"] == 0


def test_create_version_duplicate_409(client):
    framework = _framework(client)
    _version(client, framework["id"])

    response = client.post(f"{FRAMEWORKS_API}/{framework['id']}/versions", json=_version_payload())

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE"


def test_create_version_inverted_dates_422(client):
    framework = _framework(client)

    response = client.post(
        f"{FRAMEWORKS_API}/{framework['id']}/versions",
        json=_version_payload(release_date="2024-01-01", effective_date="2023-01-01"),
    )

    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


def test_version_activate_retire_flow(client):
    framework = _framework(client)
    version = _version(client, framework["id"])

    activated = _activate_version(client, version["id"])
    assert activated["status"] == "active"

    retired = client.post(f"{VERSIONS_API}/{version['id']}/retire")
    assert retired.status_code == 200, retired.text
    assert retired.json()["status"] == "retired"

    again = client.post(f"{VERSIONS_API}/{version['id']}/activate")
    assert again.status_code == 409
    assert _error(again)["code"] == "COMPLIANCE_FRAMEWORK_VERSION_STATUS_INVALID"


def test_versions_nested_list_under_framework(client):
    framework = _framework(client)
    first = _version(client, framework["id"], version="1.0")
    second = _version(client, framework["id"], version="2.0")
    _requirement(client, first["id"], code="req-1")
    _requirement(client, first["id"], code="req-2")

    response = client.get(f"{FRAMEWORKS_API}/{framework['id']}/versions")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    counts = {item["version"]: item["requirement_count"] for item in body["items"]}
    assert counts == {"1.0": 2, "2.0": 0}
    assert {item["id"] for item in body["items"]} == {first["id"], second["id"]}


def test_version_get_and_patch_behavior(client):
    framework = _framework(client)
    version = _version(
        client,
        framework["id"],
        release_date="2023-01-01",
        effective_date="2023-02-01",
        retirement_date="2024-06-01",
    )

    detail = client.get(f"{VERSIONS_API}/{version['id']}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["id"] == version["id"]
    assert body["framework_id"] == framework["id"]
    assert body["version"] == "1.0"
    assert body["status"] == "draft"
    assert body["release_date"] == "2023-01-01"
    assert body["effective_date"] == "2023-02-01"
    assert body["retirement_date"] == "2024-06-01"
    assert body["requirement_count"] == 0

    filtered = client.get(
        f"{FRAMEWORKS_API}/{framework['id']}/versions", params={"status": "DRAFT"}
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1

    missing = client.get(f"{VERSIONS_API}/{uuid4()}")
    assert missing.status_code == 404
    assert _error(missing)["code"] == "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND"

    patched = client.patch(
        f"{VERSIONS_API}/{version['id']}", json={"retirement_date": "2028-01-01"}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["retirement_date"] == "2028-01-01"
    persisted = client.get(f"{VERSIONS_API}/{version['id']}").json()
    assert persisted["retirement_date"] == "2028-01-01"

    inverted = client.patch(
        f"{VERSIONS_API}/{version['id']}", json={"retirement_date": "2023-01-15"}
    )
    assert inverted.status_code == 400
    assert _error(inverted)["code"] == "COMPLIANCE_ERROR"
    unchanged = client.get(f"{VERSIONS_API}/{version['id']}").json()
    assert unchanged["retirement_date"] == "2028-01-01"

    cleared = client.patch(
        f"{VERSIONS_API}/{version['id']}", json={"retirement_date": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["retirement_date"] is None


# --- requirement sections -----------------------------------------------------


def test_create_section_returns_201_nested(client):
    framework = _framework(client)
    version = _version(client, framework["id"])

    response = client.post(
        f"{VERSIONS_API}/{version['id']}/sections", json=_section_payload(code="gov-1")
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["framework_version_id"] == version["id"]
    assert body["code"] == "GOV-1"
    assert body["name"] == "Governance"
    assert body["parent_section_id"] is None


def test_create_section_duplicate_409(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    _section(client, version["id"])

    response = client.post(
        f"{VERSIONS_API}/{version['id']}/sections", json=_section_payload(code="sec-1")
    )

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE"


def test_create_section_cross_version_parent_400(client):
    framework = _framework(client)
    first = _version(client, framework["id"], version="1.0")
    second = _version(client, framework["id"], version="2.0")
    parent = _section(client, first["id"], code="parent-1")

    response = client.post(
        f"{VERSIONS_API}/{second['id']}/sections",
        json=_section_payload(code="child-1", parent_section_id=parent["id"]),
    )

    assert response.status_code == 400
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"


def test_sections_list_ordered(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    _section(client, version["id"], code="c-3", sort_order=2)
    first = _section(client, version["id"], code="c-1", sort_order=0)
    _section(client, version["id"], code="c-2", sort_order=1)
    child = _section(
        client, version["id"], code="c-1-1", sort_order=0, parent_section_id=first["id"]
    )

    ordered = client.get(f"{VERSIONS_API}/{version['id']}/sections").json()
    assert ordered["total"] == 4
    assert [item["code"] for item in ordered["items"]] == ["C-1", "C-1-1", "C-2", "C-3"]

    children = client.get(
        f"{VERSIONS_API}/{version['id']}/sections", params={"parent_section_id": first["id"]}
    ).json()
    assert children["total"] == 1
    assert children["items"][0]["id"] == child["id"]


def test_patch_section_reparent(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    parent = _section(client, version["id"], code="parent-1")
    child = _section(client, version["id"], code="child-1")

    response = client.patch(
        f"{SECTIONS_API}/{child['id']}", json={"parent_section_id": parent["id"]}
    )

    assert response.status_code == 200, response.text
    assert response.json()["parent_section_id"] == parent["id"]


def test_delete_empty_section_204(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    section = _section(client, version["id"])

    response = client.delete(f"{SECTIONS_API}/{section['id']}")

    assert response.status_code == 204
    assert response.text == ""
    assert client.get(f"{SECTIONS_API}/{section['id']}").status_code == 404


def test_delete_section_with_requirement_409(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    section = _section(client, version["id"])
    _requirement(client, version["id"], section_id=section["id"])

    response = client.delete(f"{SECTIONS_API}/{section['id']}")

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY"


# --- requirements -------------------------------------------------------------


def test_create_requirement_returns_201_birth_state(client):
    framework = _framework(client)
    version = _version(client, framework["id"])

    response = client.post(
        f"{VERSIONS_API}/{version['id']}/requirements", json=_requirement_payload(code="req-1")
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["framework_version_id"] == version["id"]
    assert body["code"] == "REQ-1"
    assert body["status"] == "draft"
    assert body["applicability"] == "under_review"
    assert body["priority"] == "medium"
    assert body["framework_name"] is None
    assert body["section_code"] is None


def test_create_requirement_duplicate_409(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    _requirement(client, version["id"])

    response = client.post(
        f"{VERSIONS_API}/{version['id']}/requirements", json=_requirement_payload(code="req-1")
    )

    assert response.status_code == 409
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_DUPLICATE"


def test_create_requirement_cross_version_section_400(client):
    framework = _framework(client)
    first = _version(client, framework["id"], version="1.0")
    second = _version(client, framework["id"], version="2.0")
    section = _section(client, first["id"])

    response = client.post(
        f"{VERSIONS_API}/{second['id']}/requirements",
        json=_requirement_payload(section_id=section["id"]),
    )

    assert response.status_code == 400
    assert _error(response)["code"] == "COMPLIANCE_REQUIREMENT_SECTION_INVALID"


def test_requirement_list_filters_and_search(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    first = _requirement(
        client,
        version["id"],
        code="req-a",
        title="Access control policy",
        priority="high",
    )
    second = _requirement(
        client,
        version["id"],
        code="req-b",
        title="Encryption at rest",
        priority="medium",
    )
    third = _requirement(
        client,
        version["id"],
        code="req-c",
        title="Access logging",
        priority="low",
    )
    assert client.post(f"{REQUIREMENTS_API}/{second['id']}/activate").status_code == 200
    assert (
        client.post(
            f"{REQUIREMENTS_API}/{first['id']}/applicability",
            json={"applicability": "applicable"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{REQUIREMENTS_API}/{third['id']}/applicability",
            json={
                "applicability": "not_applicable",
                "applicability_reason": "Not in scope for this tenant",
            },
        ).status_code
        == 200
    )

    default_order = client.get(f"{VERSIONS_API}/{version['id']}/requirements").json()
    assert [item["code"] for item in default_order["items"]] == ["REQ-A", "REQ-B", "REQ-C"]

    by_status = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"status": "active"}
    ).json()
    assert by_status["total"] == 1
    assert by_status["items"][0]["code"] == "REQ-B"

    by_applicability = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements",
        params={"applicability": "applicable"},
    ).json()
    assert by_applicability["total"] == 1
    assert by_applicability["items"][0]["code"] == "REQ-A"

    by_priority = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"priority": "high"}
    ).json()
    assert by_priority["total"] == 1
    assert by_priority["items"][0]["code"] == "REQ-A"

    by_code = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"code": "req-a"}
    ).json()
    assert by_code["total"] == 1
    assert by_code["items"][0]["code"] == "REQ-A"

    by_search = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"search": "Access"}
    ).json()
    assert by_search["total"] == 2
    assert {item["code"] for item in by_search["items"]} == {"REQ-A", "REQ-C"}

    paged = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"page_size": 2}
    ).json()
    assert paged["page_size"] == 2
    assert paged["total"] == 3
    assert paged["total_pages"] == 2
    assert len(paged["items"]) == 2

    unknown = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"bogus": "x"}
    )
    assert unknown.status_code == 400
    assert _error(unknown)["code"] == "COMPLIANCE_QUERY_INVALID"

    bad_sort = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"sort_by": "nope"}
    )
    assert bad_sort.status_code == 400
    assert _error(bad_sort)["code"] == "COMPLIANCE_QUERY_INVALID"


def test_requirement_enum_filters_case_insensitive(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"], code="req-a", priority="high")
    assert (
        client.post(
            f"{REQUIREMENTS_API}/{requirement['id']}/applicability",
            json={"applicability": "applicable"},
        ).status_code
        == 200
    )

    by_priority = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements", params={"priority": "HIGH"}
    )
    assert by_priority.status_code == 200, by_priority.text
    assert by_priority.json()["total"] == 1
    assert by_priority.json()["items"][0]["code"] == "REQ-A"

    by_applicability = client.get(
        f"{VERSIONS_API}/{version['id']}/requirements",
        params={"applicability": "APPLICABLE"},
    )
    assert by_applicability.status_code == 200, by_applicability.text
    assert by_applicability.json()["total"] == 1
    assert by_applicability.json()["items"][0]["code"] == "REQ-A"


def test_requirement_detail_includes_context_labels(client):
    framework = _framework(client, name="ISO/IEC 27001", code="iso-27001")
    version = _version(client, framework["id"], version="1.0")
    section = _section(client, version["id"], code="a-5", name="Organizational controls")
    requirement = _requirement(
        client, version["id"], code="req-1", section_id=section["id"]
    )

    response = client.get(f"{REQUIREMENTS_API}/{requirement['id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["framework_name"] == "ISO/IEC 27001"
    assert body["framework_code"] == "ISO-27001"
    assert body["framework_version"] == "1.0"
    assert body["section_code"] == "A-5"
    assert body["section_name"] == "Organizational controls"

    listed = client.get(f"{VERSIONS_API}/{version['id']}/requirements").json()
    row = listed["items"][0]
    assert row["framework_name"] is None
    assert row["framework_code"] is None
    assert row["framework_version"] is None
    assert row["section_code"] is None
    assert row["section_name"] is None


def test_requirement_patch_updates_title_and_priority(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"])

    response = client.patch(
        f"{REQUIREMENTS_API}/{requirement['id']}",
        json={"title": "Access control policy", "priority": "high"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "Access control policy"
    assert body["priority"] == "high"


def test_requirement_patch_rejects_status_422(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"])

    response = client.patch(
        f"{REQUIREMENTS_API}/{requirement['id']}", json={"status": "active"}
    )

    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


def test_requirement_activate_retire_flow(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"])

    activated = client.post(f"{REQUIREMENTS_API}/{requirement['id']}/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"

    retired = client.post(f"{REQUIREMENTS_API}/{requirement['id']}/retire")
    assert retired.status_code == 200, retired.text
    assert retired.json()["status"] == "retired"

    fetched = client.get(f"{REQUIREMENTS_API}/{requirement['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "retired"

    patched = client.patch(
        f"{REQUIREMENTS_API}/{requirement['id']}", json={"title": "No longer editable"}
    )
    assert patched.status_code == 409
    assert _error(patched)["code"] == "COMPLIANCE_REQUIREMENT_STATUS_INVALID"


def test_applicability_endpoint_requires_reason_422(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"])

    response = client.post(
        f"{REQUIREMENTS_API}/{requirement['id']}/applicability",
        json={"applicability": "not_applicable"},
    )

    assert response.status_code == 422
    assert _error(response)["code"] == "VALIDATION_ERROR"


def test_applicability_endpoint_sets_reason_200(client):
    framework = _framework(client)
    version = _version(client, framework["id"])
    requirement = _requirement(client, version["id"])

    response = client.post(
        f"{REQUIREMENTS_API}/{requirement['id']}/applicability",
        json={
            "applicability": "not_applicable",
            "applicability_reason": "Out of organizational scope",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applicability"] == "not_applicable"
    assert body["applicability_reason"] == "Out of organizational scope"

    events = client.get("/api/v1/audit/events", params={"resource_id": requirement["id"]})
    assert events.status_code == 200, events.text
    event_types = [item["event_type"] for item in events.json()["items"]]
    assert "compliance.requirement_applicability_changed" in event_types


def test_requirement_404_envelope(client):
    response = client.get(f"{REQUIREMENTS_API}/{uuid4()}")

    assert response.status_code == 404
    error = _error(response)
    assert error["code"] == "COMPLIANCE_REQUIREMENT_NOT_FOUND"
    assert error["http_status"] == 404


# --- overview -----------------------------------------------------------------


def test_overview_returns_six_metrics(client):
    framework = _framework(client)
    _activate_framework(client, framework["id"])
    version = _version(client, framework["id"])
    _activate_version(client, version["id"])
    first = _requirement(client, version["id"], code="req-1")
    second = _requirement(client, version["id"], code="req-2")
    _requirement(client, version["id"], code="req-3")
    assert (
        client.post(
            f"{REQUIREMENTS_API}/{first['id']}/applicability",
            json={"applicability": "applicable"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{REQUIREMENTS_API}/{second['id']}/applicability",
            json={"applicability": "not_applicable", "applicability_reason": "Out of scope"},
        ).status_code
        == 200
    )

    response = client.get(f"{API}/overview")

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "active_frameworks",
        "active_framework_versions",
        "total_requirements",
        "applicable_requirements",
        "under_review_requirements",
        "not_applicable_requirements",
        # RF-06 Ruling 15: control coverage rollup rides along
        "total_controls",
        "active_controls",
        "mapped_requirements",
        "unmapped_requirements",
        "partially_covered_requirements",
        "controls_without_mappings",
    }
    assert all(isinstance(value, int) and value >= 0 for value in body.values())
    assert body["active_frameworks"] == 1
    assert body["active_framework_versions"] == 1
    assert body["total_requirements"] == 3
    assert body["applicable_requirements"] == 1
    assert body["under_review_requirements"] == 1
    assert body["not_applicable_requirements"] == 1
    # RF-06 (Ruling 15) merged at the route layer since Task 8: this RF-05
    # journey creates no controls, so the control counters stay zero and
    # all three requirements land in the unmapped bucket
    assert body["total_controls"] == 0
    assert body["active_controls"] == 0
    assert body["mapped_requirements"] == 0
    assert body["unmapped_requirements"] == 3
    assert body["partially_covered_requirements"] == 0
    assert body["controls_without_mappings"] == 0


# --- OpenAPI contract ---------------------------------------------------------


def test_openapi_lists_compliance_paths(client):
    paths = app.openapi()["paths"]
    expected = {
        "/api/v1/compliance/frameworks": {"get", "post"},
        "/api/v1/compliance/frameworks/{framework_id}": {"get", "patch"},
        "/api/v1/compliance/frameworks/{framework_id}/activate": {"post"},
        "/api/v1/compliance/frameworks/{framework_id}/archive": {"post"},
        "/api/v1/compliance/frameworks/{framework_id}/versions": {"get", "post"},
        "/api/v1/compliance/framework-versions/{version_id}": {"get", "patch"},
        "/api/v1/compliance/framework-versions/{version_id}/activate": {"post"},
        "/api/v1/compliance/framework-versions/{version_id}/retire": {"post"},
        "/api/v1/compliance/framework-versions/{version_id}/sections": {"get", "post"},
        "/api/v1/compliance/framework-versions/{version_id}/requirements": {"get", "post"},
        "/api/v1/compliance/sections/{section_id}": {"get", "patch", "delete"},
        "/api/v1/compliance/requirements/{requirement_id}": {"get", "patch"},
        "/api/v1/compliance/requirements/{requirement_id}/activate": {"post"},
        "/api/v1/compliance/requirements/{requirement_id}/retire": {"post"},
        "/api/v1/compliance/requirements/{requirement_id}/applicability": {"post"},
        "/api/v1/compliance/overview": {"get"},
    }
    for path, methods in expected.items():
        assert path in paths, path
        assert methods <= set(paths[path]), path
    assert sum(len(methods) for methods in expected.values()) == 25
