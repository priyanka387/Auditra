"""Integration tests: RF-06 coverage queries (spec §25–§27, §36–§37).

Covers the requirement-level rollup in both directions (Ruling 12: a
requirement is ``unmapped`` with zero mappings, ``full`` only with a
primary and no partial mapping, ``partial`` otherwise), the control's
§27 summary with its distinct-framework count, §26 framework
mapped/unmapped scoped to active versions (Ruling 14), the six §37
overview metrics (Ruling 15) with tenant isolation, and the §36 coverage
view whose filter, count and page all apply to one derived table.
"""

from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.modules.compliance import repository
from app.modules.compliance.errors import (
    ComplianceControlNotFoundError,
    ComplianceRequirementNotFoundError,
    InvalidComplianceQueryError,
)
from app.modules.compliance.schemas import (
    ComplianceControlCreate,
    ComplianceControlRequirementMappingCreate,
    ComplianceFrameworkCreate,
    ComplianceFrameworkVersionCreate,
    ComplianceRequirementCoverageFilter,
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


def _framework_svc(db, tenant: UUID | None = None) -> ComplianceFrameworkService:
    return ComplianceFrameworkService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-cov-01",
        actor=None,
    )


def _requirement_svc(db, tenant: UUID | None = None) -> ComplianceRequirementService:
    return ComplianceRequirementService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-cov-01",
        actor=None,
    )


def _control_svc(db, tenant: UUID | None = None) -> ComplianceControlService:
    return ComplianceControlService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-cov-01",
        actor=None,
    )


def _mapping_svc(db, tenant: UUID | None = None) -> ComplianceControlMappingService:
    return ComplianceControlMappingService(
        db,
        tenant_id=tenant or TENANT,
        request_id="req-cov-01",
        actor=None,
    )


def _requirement_payload(code: str, title: str) -> ComplianceRequirementCreate:
    return ComplianceRequirementCreate(
        code=code,
        title=title,
        requirement_text=f"{title} must be maintained.",
    )


def _map(
    db,
    control,
    requirement,
    *,
    mapping_type: str = "primary",
    coverage: str = "full",
    tenant: UUID | None = None,
):
    return _mapping_svc(db, tenant).create_mapping(
        control.id,
        ComplianceControlRequirementMappingCreate(
            requirement_id=requirement.id,
            mapping_type=mapping_type,
            coverage=coverage,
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


def _seed_framework(db, *, tenant: UUID | None = None, code: str = "ISO-42001"):
    """Framework + active V1 (R1..R5) + retired V2 (R6).

    V2 is created, activated then retired so the retired-version scope
    rule (Ruling 14) has something to exclude.
    """
    frameworks = _framework_svc(db, tenant)
    framework = frameworks.create(
        ComplianceFrameworkCreate(
            name=f"Framework {code}", code=code, framework_type="standard"
        )
    )
    v1 = frameworks.create_version(
        framework.id, ComplianceFrameworkVersionCreate(version="1.0")
    )
    frameworks.activate_version(v1.id)
    v2 = frameworks.create_version(
        framework.id, ComplianceFrameworkVersionCreate(version="2.0")
    )
    frameworks.activate_version(v2.id)
    frameworks.retire_version(v2.id)

    requirements = _requirement_svc(db, tenant)
    r1 = requirements.create_requirement(v1.id, _requirement_payload("A.5.1", "AI policy"))
    r2 = requirements.create_requirement(v1.id, _requirement_payload("A.5.2", "AI roles"))
    r3 = requirements.create_requirement(
        v1.id, _requirement_payload("A.5.3", "AI impact")
    )
    r4 = requirements.create_requirement(
        v1.id, _requirement_payload("A.5.4", "AI data")
    )
    r5 = requirements.create_requirement(
        v1.id, _requirement_payload("A.5.5", "AI risk")
    )
    r6 = requirements.create_requirement(
        v2.id, _requirement_payload("A.6.1", "AI legacy")
    )
    return {
        "framework": framework,
        "v1": v1,
        "v2": v2,
        "r1": r1,
        "r2": r2,
        "r3": r3,
        "r4": r4,
        "r5": r5,
        "r6": r6,
    }


def _seed_controls(db, *, tenant: UUID | None = None):
    return {
        "c1": _control(db, "AI-CTRL-001", tenant=tenant),
        "c2": _control(db, "AI-CTRL-002", tenant=tenant),
        "c3": _control(db, "AI-CTRL-003", tenant=tenant),
        "c4": _control(db, "AI-CTRL-004", tenant=tenant),
    }


# --- requirement coverage (spec §25, Ruling 12) ------------------------------


def test_requirement_coverage_zero_controls(db):
    seed = _seed_framework(db)

    coverage = _mapping_svc(db).requirement_coverage(seed["r1"].id)

    assert coverage == {
        "mapped_control_count": 0,
        "primary_control_count": 0,
        "supporting_control_count": 0,
        "full_coverage_count": 0,
        "partial_coverage_count": 0,
        "coverage": "unmapped",
    }


def test_requirement_coverage_one_primary_full(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"], mapping_type="primary", coverage="full")

    coverage = _mapping_svc(db).requirement_coverage(seed["r1"].id)

    assert coverage == {
        "mapped_control_count": 1,
        "primary_control_count": 1,
        "supporting_control_count": 0,
        "full_coverage_count": 1,
        "partial_coverage_count": 0,
        "coverage": "full",
    }


def test_requirement_coverage_primary_plus_supporting(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"], mapping_type="primary", coverage="full")
    _map(db, controls["c2"], seed["r1"], mapping_type="supporting", coverage="full")

    coverage = _mapping_svc(db).requirement_coverage(seed["r1"].id)

    assert coverage == {
        "mapped_control_count": 2,
        "primary_control_count": 1,
        "supporting_control_count": 1,
        "full_coverage_count": 2,
        "partial_coverage_count": 0,
        "coverage": "full",
    }


def test_requirement_coverage_any_partial_is_partial(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"], mapping_type="primary", coverage="full")
    _map(db, controls["c2"], seed["r1"], mapping_type="supporting", coverage="partial")

    coverage = _mapping_svc(db).requirement_coverage(seed["r1"].id)

    # Ruling 12: any PARTIAL mapping downgrades the whole requirement.
    assert coverage["partial_coverage_count"] == 1
    assert coverage["coverage"] == "partial"


def test_requirement_coverage_supporting_only_is_partial(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"], mapping_type="supporting", coverage="full")
    _map(db, controls["c2"], seed["r1"], mapping_type="supporting", coverage="full")

    coverage = _mapping_svc(db).requirement_coverage(seed["r1"].id)

    assert coverage["primary_control_count"] == 0
    assert coverage["mapped_control_count"] == 2
    assert coverage["coverage"] == "partial"


# --- control summary (spec §27) ---------------------------------------------


def test_control_coverage_summary(db):
    seed = _seed_framework(db)
    other = _seed_framework(db, code="SOC2")
    controls = _seed_controls(db)
    # C1 reaches across F1 and F2: two primary + one supporting.
    _map(db, controls["c1"], seed["r1"], mapping_type="primary", coverage="full")
    _map(db, controls["c1"], seed["r2"], mapping_type="primary", coverage="full")
    _map(db, controls["c1"], other["r1"], mapping_type="supporting", coverage="partial")

    summary = _control_svc(db).control_coverage(controls["c1"].id)

    assert summary == {
        "mapped_requirements": 3,
        "primary_mappings": 2,
        "supporting_mappings": 1,
        "frameworks_covered": 2,
    }

    # An unmapped control reports the all-zero shape.
    assert _control_svc(db).control_coverage(controls["c4"].id) == {
        "mapped_requirements": 0,
        "primary_mappings": 0,
        "supporting_mappings": 0,
        "frameworks_covered": 0,
    }

    with pytest.raises(ComplianceControlNotFoundError):
        _control_svc(db).control_coverage(uuid4())

    # Cross-tenant control: same 404 as unknown (spec §38).
    other_c = _control(db, "OTHER-CTRL", tenant=OTHER_TENANT)
    with pytest.raises(ComplianceControlNotFoundError) as cross:
        _control_svc(db).control_coverage(other_c.id)
    with pytest.raises(ComplianceControlNotFoundError) as unknown:
        _control_svc(db).control_coverage(uuid4())
    assert cross.value.code == unknown.value.code
    assert cross.value.http_status == unknown.value.http_status


# --- framework mapped/unmapped (spec §26, Ruling 14) ------------------------


def test_framework_mapped_unmapped_counts(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"])
    _map(db, controls["c1"], seed["r2"])
    _map(db, controls["c1"], seed["r3"])
    # R6 lives on retired V2 — mapped, but outside the active-version scope.
    _map(db, controls["c2"], seed["r6"])

    counts = repository.framework_mapping_counts(db, TENANT, [seed["framework"].id])

    assert counts[seed["framework"].id] == {"total": 5, "mapped": 3, "unmapped": 2}

    # Missing frameworks get the all-zero entry.
    missing = uuid4()
    assert repository.framework_mapping_counts(db, TENANT, [missing]) == {
        missing: {"total": 0, "mapped": 0, "unmapped": 0}
    }

    # Tenant B's identical framework never bleeds into tenant A's numbers.
    other = _seed_framework(db, code="SOC2", tenant=OTHER_TENANT)
    other_controls = _seed_controls(db, tenant=OTHER_TENANT)
    _map(db, other_controls["c1"], other["r1"], tenant=OTHER_TENANT)
    counts = repository.framework_mapping_counts(db, TENANT, [seed["framework"].id])
    assert counts[seed["framework"].id] == {"total": 5, "mapped": 3, "unmapped": 2}


# --- overview metrics (spec §37, Ruling 15) ---------------------------------


def _seed_metrics_state(db, *, tenant: UUID | None = None) -> dict:
    """C1 active+mapped, C2 draft+mapped, C3 retired+unmapped,
    C4 active+unmapped; R1/R3 full, R2 supporting-only (partial),
    R4/R5 unmapped, R6 (retired version) mapped but out of scope."""
    seed = _seed_framework(db, tenant=tenant)
    controls = _seed_controls(db, tenant=tenant)
    control_svc = _control_svc(db, tenant)
    control_svc.activate_control(controls["c1"].id)
    control_svc.activate_control(controls["c3"].id)
    control_svc.retire_control(controls["c3"].id)
    control_svc.activate_control(controls["c4"].id)

    _map(db, controls["c1"], seed["r1"], tenant=tenant)
    _map(db, controls["c2"], seed["r2"], mapping_type="supporting", tenant=tenant)
    _map(db, controls["c1"], seed["r3"], tenant=tenant)
    _map(db, controls["c2"], seed["r6"], tenant=tenant)
    return seed


def test_coverage_metrics_exact_numbers(db):
    _seed_metrics_state(db)

    metrics = _mapping_svc(db).get_coverage_metrics()

    assert metrics == {
        "total_controls": 4,
        "active_controls": 2,
        "controls_without_mappings": 2,
        "mapped_requirements": 3,
        "unmapped_requirements": 2,
        "partially_covered_requirements": 1,
    }


def test_coverage_metrics_excludes_other_tenant(db):
    _seed_metrics_state(db)
    before = _mapping_svc(db).get_coverage_metrics()

    # Tenant B's identical state must leave tenant A's numbers untouched.
    _seed_metrics_state(db, tenant=OTHER_TENANT)

    assert _mapping_svc(db).get_coverage_metrics() == before


def test_coverage_metrics_empty_tenant_is_all_zeroes(db):
    fresh = uuid4()

    metrics = _mapping_svc(db, fresh).get_coverage_metrics()

    assert metrics == {
        "total_controls": 0,
        "active_controls": 0,
        "controls_without_mappings": 0,
        "mapped_requirements": 0,
        "unmapped_requirements": 0,
        "partially_covered_requirements": 0,
    }


# --- coverage view (spec §36) ------------------------------------------------


def test_coverage_view_rows_rollup_and_filters(db):
    seed = _seed_framework(db)
    controls = _seed_controls(db)
    _map(db, controls["c1"], seed["r1"])  # full
    _map(db, controls["c2"], seed["r2"], mapping_type="supporting")  # partial
    _map(db, controls["c1"], seed["r3"])  # full
    # r4, r5 stay unmapped; r6 lives on the retired version.

    filters = ComplianceRequirementCoverageFilter()
    rows, total = repository.requirement_coverage_rows(db, TENANT, filters)

    # Default scope: active versions only, ordered code asc.
    assert total == 5
    assert [row.requirement_code for row in rows] == [
        "A.5.1",
        "A.5.2",
        "A.5.3",
        "A.5.4",
        "A.5.5",
    ]
    first = rows[0]
    assert first.requirement_title == "AI policy"
    assert first.requirement_status == "draft"
    assert first.framework_code == "ISO-42001"
    assert first.framework_name == "Framework ISO-42001"
    assert first.framework_version == "1.0"
    assert first.mapped_controls == 1
    assert first.primary_controls == 1
    assert first.supporting_controls == 0
    assert first.coverage == "full"

    by_code = {row.requirement_code: row for row in rows}
    assert by_code["A.5.2"].coverage == "partial"
    assert by_code["A.5.4"].coverage == "unmapped"
    assert by_code["A.5.5"].coverage == "unmapped"

    # coverage filter applies to the derived table (count + page together).
    unmapped, unmapped_total = repository.requirement_coverage_rows(
        db, TENANT, ComplianceRequirementCoverageFilter(coverage="unmapped")
    )
    assert unmapped_total == 2
    assert [row.requirement_code for row in unmapped] == ["A.5.4", "A.5.5"]

    partial, partial_total = repository.requirement_coverage_rows(
        db, TENANT, ComplianceRequirementCoverageFilter(coverage="partial")
    )
    assert partial_total == 1
    assert [row.requirement_code for row in partial] == ["A.5.2"]

    full, full_total = repository.requirement_coverage_rows(
        db, TENANT, ComplianceRequirementCoverageFilter(coverage="full")
    )
    assert full_total == 2
    assert [row.requirement_code for row in full] == ["A.5.1", "A.5.3"]

    # framework narrowing + explicit retired version (Ruling 14).
    _scoped, scoped_total = repository.requirement_coverage_rows(
        db, TENANT, ComplianceRequirementCoverageFilter(framework_id=seed["framework"].id)
    )
    assert scoped_total == 5

    version_rows, version_total = repository.requirement_coverage_rows(
        db, TENANT,
        ComplianceRequirementCoverageFilter(framework_version_id=seed["v2"].id),
    )
    assert version_total == 1
    assert [row.requirement_code for row in version_rows] == ["A.6.1"]

    # page_size=2 with the coverage filter: total_pages over the filtered set.
    page, page_total = repository.requirement_coverage_rows(
        db, TENANT,
        ComplianceRequirementCoverageFilter(coverage="full", page=2, page_size=2),
    )
    assert page_total == 2
    assert page == []

    # unknown sort field → 400.
    with pytest.raises(InvalidComplianceQueryError):
        repository.requirement_coverage_rows(
            db, TENANT, ComplianceRequirementCoverageFilter(sort_by="bogus")
        )

    # other tenant's requirements never appear.
    other = _seed_framework(db, code="SOC2", tenant=OTHER_TENANT)
    other_controls = _seed_controls(db, tenant=OTHER_TENANT)
    _map(db, other_controls["c1"], other["r1"], tenant=OTHER_TENANT)
    rows, total = repository.requirement_coverage_rows(
        db, TENANT, ComplianceRequirementCoverageFilter()
    )
    assert total == 5
    assert all(row.framework_code == "ISO-42001" for row in rows)


# --- tenant isolation --------------------------------------------------------


def test_requirement_coverage_unknown_and_cross_tenant_404(db):
    seed = _seed_framework(db)
    other = _seed_framework(db, code="SOC2", tenant=OTHER_TENANT)
    other_controls = _seed_controls(db, tenant=OTHER_TENANT)
    _map(db, other_controls["c1"], other["r1"], tenant=OTHER_TENANT)

    mapping_svc = _mapping_svc(db)
    control_svc = _control_svc(db)

    def _anonymized(exc: pytest.ExceptionInfo, ref: UUID) -> str:
        # Same message modulo the id itself — a cross-tenant row must not
        # be distinguishable from an unknown one (spec §38).
        return str(exc.value).replace(str(ref), "<id>")

    unknown_requirement_id = uuid4()
    with pytest.raises(ComplianceRequirementNotFoundError) as unknown_req:
        mapping_svc.requirement_coverage(unknown_requirement_id)
    with pytest.raises(ComplianceRequirementNotFoundError) as cross_req:
        mapping_svc.requirement_coverage(other["r1"].id)
    assert cross_req.value.code == unknown_req.value.code
    assert cross_req.value.http_status == unknown_req.value.http_status
    assert _anonymized(cross_req, other["r1"].id) == _anonymized(
        unknown_req, unknown_requirement_id
    )

    unknown_control_id = uuid4()
    with pytest.raises(ComplianceControlNotFoundError) as unknown_ctrl:
        control_svc.control_coverage(unknown_control_id)
    with pytest.raises(ComplianceControlNotFoundError) as cross_ctrl:
        control_svc.control_coverage(other_controls["c1"].id)
    assert cross_ctrl.value.code == unknown_ctrl.value.code
    assert cross_ctrl.value.http_status == unknown_ctrl.value.http_status
    assert _anonymized(cross_ctrl, other_controls["c1"].id) == _anonymized(
        unknown_ctrl, unknown_control_id
    )

    # A known tenant-A requirement still resolves.
    assert mapping_svc.requirement_coverage(seed["r1"].id)["coverage"] == "unmapped"
