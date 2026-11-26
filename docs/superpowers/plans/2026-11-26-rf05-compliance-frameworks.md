# RF-05 Compliance Framework & Requirements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver Risk & Compliance subfeature RF-05 — the compliance requirement catalog: frameworks (type/status lifecycle), framework versions (explicit editions with date rules), hierarchical requirement sections, compliance requirements (code/title/requirement_text/guidance, priority, draft→active→retired lifecycle), applicability (applicable / not_applicable-with-reason / under_review), requirement search & filtering, framework/version requirement counts, a minimal compliance overview, a synthetic seed framework, and a complete audit trail — establishing **Framework → Version → Requirement Catalog → Applicability** for RF-06+ to map controls against.

**Architecture:** New flat module `app/modules/compliance/` (mirroring `risk_treatment/`): `enums.py`, `errors.py`, `models.py`, `schemas.py`, `repository.py`, `service.py`, `routes.py`, `seed.py`. One Alembic migration `0019` creates `compliance_frameworks`, `compliance_framework_versions`, `compliance_requirement_sections`, `compliance_requirements`. Lifecycle state machines live in `enums.py` as transition maps; uniqueness is DB-enforced (`tenant_id+code`, `framework_id+version`, `framework_version_id+code`); the NOT_APPLICABLE→reason rule is enforced at schema level (422) *and* by a DB check. Two services per spec §14/§15: `ComplianceFrameworkService` (frameworks + versions + overview) and `ComplianceRequirementService` (sections + requirements). Services integrate with `AuditService` (same-transaction events, 16 new event types). Five routers registered in `app/main.py` under `/api/v1/compliance/...` (25 operations, 16 path keys).

**Tech Stack:** FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL, Pydantic v2, pytest, ruff (line-length 100).

**Spec:** The RF-05 spec supplied by the user (sections 1–48), committed verbatim as `docs/private/rf-05-compliance-framework-and-requirements.md`, is the binding spec; it argues from `docs/private/risk-and-compliance-management.md` — "Subfeature 5 — Compliance Framework & Requirement Management" (line 502), §5 core data model (`Framework`, `FrameworkVersion`, `Requirement`), §6 relationships, §7 API structure, §9 audit trail, §17 (RF-05 name). This file restructures that spec into TDD tasks.

## Rulings applied (decided in-session, binding for all tasks)

1. **Backend-only.** The repo has no frontend (RF-01 Ruling 1, RF-02 Ruling 1, RF-03 Ruling 1, RF-04 Ruling 1). Spec §31–§35 (register UI, framework/version/requirement detail pages, dashboard) and §42 (frontend structure) are deferred until a frontend exists; §43 Step 12 is deferred with them. Their data requirements are satisfied at the API level: framework list/detail carry `current_version` + requirement counts (§31/§32), framework detail embeds `versions` with per-version counts (§32), version detail is the version response plus its sections/requirements endpoints (§33), requirement detail carries framework/version/section labels (§34), `GET /api/v1/compliance/overview` carries the six §35 metrics. §34's "Mapped Controls / Evidence / Findings" placeholders are omitted entirely (no UI to host them; RF-06+ introduces the real fields). Cost if wrong: UI is built later against these endpoints.
2. **`tenant_id`, not `organization_id`.** Auditra's tenancy column is `tenant_id` (UUID); services take `tenant_id` in the constructor; routes use `settings.default_tenant_id` (RF-01/02/03/04 rulings). Spec §28's "derive organization context from the authenticated request" maps to the existing mechanism: the single-tenant API layer. Client-supplied tenant/organization ids are never accepted (`extra="forbid"`).
3. **No roles/permissions exist → authorization = tenant isolation + validation.** Spec §29's permission strings (`compliance.framework.view`, …) are deferred with the auth system, exactly as RF-01–RF-04 shipped. What is enforced regardless: tenant-scoped lookups on every read *and* mutation (unknown and cross-tenant ids are indistinguishable 404s), all lifecycle/applicability/hierarchy rules, and a mandatory audit event on every mutation. Cost if wrong: role gating when auth lands; same exposure RF-01–RF-04 already carry.
4. **`created_by` is free text `str | None`** (spec §4/§5 field; Auditra has no identity model — RF-01 Ruling). Sections carry no `created_by` (spec §6 field list omits it).
5. **Code normalization: trim + UPPERCASE.** Spec §39 demands "code normalized consistently" without pinning a form. All spec examples (`ISO-42001`, `A.5`, `A.5.1`, `AI-GOV-01`) are already uppercase, so schema validators strip and uppercase `code` on create/update (blank after strip → 422). Uniqueness is then exact-match on the normalized value: frameworks `(tenant_id, code)`, sections/requirements `(framework_version_id, code)` — DB unique constraints, so duplicates are race-safe 409 `*_DUPLICATE` (pre-check + IntegrityError fallback, RF-03 `DuplicateScoringFrameworkError` pattern). Same code in a different framework version is legal (spec §9: not globally unique).
6. **Lifecycles are strict, forward-only, and reachable only through dedicated endpoints; PATCH never carries `status`.** Transition maps in `enums.py` (RF-04 style):
   - `FRAMEWORK_TRANSITIONS`: `draft → {active}`, `active → {archived}`, `archived → ∅` (spec §16 — no `ARCHIVED → ACTIVE`, no `DRAFT → ARCHIVED` since it is not a listed transition).
   - `VERSION_TRANSITIONS`: `draft → {active}`, `active → {retired}`, `retired → ∅` (spec §17).
   - `REQUIREMENT_TRANSITIONS`: `draft → {active}`, `active → {retired}`, `retired → ∅` (spec §18; retired stays queryable, never deleted).
   Invalid transition → 409 `*_STATUS_INVALID`. Spec §17: activating a version never deactivates another (multiple active versions are allowed and visible — `current_version` selection is deterministic, Ruling 11); no partial unique index on active versions.
7. **No DELETE endpoints for frameworks, versions, or requirements.** Spec §20 defines none, and §40 says "no hard delete"/"prefer retirement" — RF-05 therefore offers lifecycle endpoints only (`archive`/`retire`). `DELETE` exists solely for sections and only when the section has **no requirements and no child sections**, else 409 `COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY` (spec §40). Successful delete returns **204** with empty body (repo convention: `model_inventory` deletes return `Response(status_code=204)`).
8. **Applicability is set only through `POST /requirements/{id}/applicability`; requirements are created `UNDER_REVIEW`.** `ComplianceRequirementCreate` has no applicability field (spec §25 example omits it; new requirements' applicability "has not yet been determined" — spec §8). The applicability payload is `{applicability, applicability_reason?}`: schema validator requires a non-blank reason when `NOT_APPLICABLE` (else 422, spec §19); for `APPLICABLE`/`UNDER_REVIEW` the reason is optional and stored exactly as given (`None` clears it). Changing applicability on a **retired** requirement → 409 `COMPLIANCE_REQUIREMENT_STATUS_INVALID` (terminals immutable, RF-04 pattern). The DB check `applicability <> 'not_applicable' OR applicability_reason IS NOT NULL` backstops the rule (spec §12: DB-level constraints wherever practical).
9. **Cross-scope references resolve inside `(tenant_id, framework_version_id)` or fail 400 `COMPLIANCE_REQUIREMENT_SECTION_INVALID`.** `parent_section_id` (section create/update) and `section_id` (requirement create/update) are looked up scoped to the current tenant *and* the path's framework version — cross-tenant, cross-version, and nonexistent ids all yield the same 400 with one message (no existence leak). Cycles: walking from the proposed parent to the root and meeting the section itself → 400 (spec §39 "prevent circular parent relationships").
10. **Date rules (spec §39): `release_date ≤ effective_date`; `retirement_date` present → `effective_date ≤ retirement_date`.** Enforced three layers: schema model validators on create and on update payloads (both fields present → 422, RF-04 style); a service-level check of the *effective* values (payload-over-stored) on update → 400 `COMPLIANCE_ERROR` naming the violation (covers setting one date alone against stored state); a DB check constraint as backstop (commit maps stray `IntegrityError` → 400 `COMPLIANCE_ERROR`).
11. **Framework-level counts scope to ACTIVE versions; per-version counts cover everything.** `requirement_count`, `applicable_count`, `under_review_count`, `not_applicable_count`, `retired_count` on framework responses = requirements under versions with `status = active` (zero when no active version — the counts describe the organization's *current* posture, matching §31's "Current Version 2023 → 38 requirements"). `current_version` = the `version` string of the active version with the greatest `effective_date`, ties broken by greatest `version` string (deterministic when multiple versions are active, spec §17). Per-version `requirement_count` = all requirements under that version (§32's per-version Requirements column). Lists fetch counts in **one GROUP BY query per page** (no N+1); the six overview metrics (§35) count active frameworks, active versions, and requirements under active versions.
12. **Audit: the 16 spec §30 events, added to `AuditEventType` in Task 2.** Members: `COMPLIANCE_FRAMEWORK_CREATED/UPDATED/ACTIVATED/ARCHIVED`, `COMPLIANCE_FRAMEWORK_VERSION_CREATED/UPDATED/ACTIVATED/RETIRED`, `COMPLIANCE_REQUIREMENT_SECTION_CREATED/UPDATED/DELETED`, `COMPLIANCE_REQUIREMENT_CREATED/UPDATED/ACTIVATED/RETIRED`, `COMPLIANCE_REQUIREMENT_APPLICABILITY_CHANGED` (values `compliance.framework_created`, … — all satisfy `EVENT_TYPE_PATTERN`). `resource_type` values: `compliance_framework`, `compliance_framework_version`, `compliance_requirement_section`, `compliance_requirement`; parent ids ride in `metadata`. A PATCH emits the aggregate `..._updated` event with `changed_fields` (RF-04 §37 granularity); lifecycle endpoints emit only their dedicated event; the applicability endpoint emits only `..._requirement_applicability_changed` with before/after states (it is not an "update"). §34's audit history is served by the existing `GET /api/v1/audit/events?resource_id=…` — no new audit surface.
13. **Seed: `seed_compliance_framework(db, tenant_id) -> int` — synthetic data only (spec §37).** Creates "AI Governance Framework" (`code="AI-GOV"`, `framework_type=internal`, `status=active`, publisher "Auditra (synthetic)"), version `"1.0"` (`status=active`, release/effective `2026-01-01`), and requirements `AI-GOV-01` (AI Governance Policy, HIGH), `AI-GOV-02` (AI Risk Assessment, HIGH), `AI-GOV-03` (AI System Inventory, MEDIUM) — all `active`, applicability `applicable`/`applicable`/`under_review` so the §35 metrics demo non-trivially; no copyrighted standard text. Idempotent via the unique constraints (returns 1 on create, 0 when `AI-GOV` exists — `risk_scoring/seed.py` pattern); wired into `app/seed.py` `__main__` **only** — deliberately *not* into the conftest `client` fixture so compliance list endpoints start empty in tests (unlike risk categories/templates/scoring, no API test depends on seeded compliance data).
14. **API shape (spec §20, following RF-03/RF-04 router conventions):** five routers, 25 operations, 16 path keys:
    - `frameworks_router` prefix `/api/v1/compliance/frameworks` — `GET ""` (list), `POST ""` (201), `GET/PATCH "/{framework_id}"`, `POST "/{framework_id}/activate"`, `POST "/{framework_id}/archive"`, `GET/POST "/{framework_id}/versions"` (8).
    - `versions_router` prefix `/api/v1/compliance/framework-versions` — `GET/PATCH "/{version_id}"`, `POST "/{version_id}/activate"`, `POST "/{version_id}/retire"`, `GET/POST "/{version_id}/sections"`, `GET/POST "/{version_id}/requirements"` (8).
    - `sections_router` prefix `/api/v1/compliance/sections` — `GET/PATCH/DELETE "/{section_id}"` (3).
    - `requirements_router` prefix `/api/v1/compliance/requirements` — `GET/PATCH "/{requirement_id}"`, `POST "/{requirement_id}/activate"`, `POST "/{requirement_id}/retire"`, `POST "/{requirement_id}/applicability"` (5).
    - `compliance_router` prefix `/api/v1/compliance` — `GET "/overview"` (1; the only route on its router, so no `/{id}` shadowing).
    Unknown query params → 400 `COMPLIANCE_QUERY_INVALID` (`_reject_unknown_query` pattern); unknown `sort_by` → same 400 (sort whitelist in repository, RF-04 style). Lists paginate `items/page/page_size/total/total_pages`, `page_size ≤ 100`. OpenAPI operation count 114 → **139** (verify at runtime; adjust to the real count and record the ruling if it drifted).
15. **Filters, sorts, search (spec §21):** requirement list filters = `section_id`, `status`, `applicability`, `priority`, `code` (exact, normalized), `search` (case-insensitive substring over code, title, requirement_text); `framework_version_id` comes from the path (spec §20 has no flat requirements list). Requirement sort whitelist `{code, created_at, updated_at}`, default `code` asc (catalog order). Framework filters = `framework_type`, `status`, `publisher`, `search` (name/code); sort whitelist `{created_at, updated_at, name, code}`, default `created_at` desc. Version filters = `status`; sort `{created_at, effective_date}` default `created_at` desc. Sections have **no sort params** — deterministic order `sort_order asc, code asc` — with filters `parent_section_id` only. Every list is count+offset paginated; nothing loads a whole framework (spec §21).
16. **PATCH field sets (spec §27 + boundary discipline):** framework update = `name, code, description, publisher, framework_type, website_url` (never `status`). Version update = `release_date, effective_date, retirement_date, description` (never the `version` label — it is the unique key — never `status`). Section update = `code, name, description, sort_order, parent_section_id`. Requirement update = `code, title, description, requirement_text, guidance, priority, section_id` (never `status`, never applicability fields — dedicated endpoints). Nullable reference fields (`section_id`, `parent_section_id`) apply when **explicitly present in the payload** (`payload.model_fields_set`), so `{"section_id": null}` detaches a requirement to its framework version (spec §11) while omission leaves it unchanged; all other fields use RF-04's non-None-applied rule.
17. **Module & naming:** module `compliance` (matches main spec §15's `compliance/` DB module); tables `compliance_frameworks`, `compliance_framework_versions`, `compliance_requirement_sections`, `compliance_requirements`; enums entity-prefixed per repo convention (`ComplianceFrameworkType`, `ComplianceFrameworkStatus`, `ComplianceFrameworkVersionStatus`, `ComplianceRequirementStatus`, `ComplianceRequirementApplicability`, `ComplianceRequirementPriority`) with **lowercase stored values** (`"standard"`, `"draft"`, `"not_applicable"`, … — every Auditra enum stores lowercase behind `StrEnum`); migration revision `"0019"`, `down_revision="0018"`, file `0019_compliance_frameworks.py`, docstring header `"""compliance frameworks and requirements (RF-05)"""`.
18. **Scope fence (spec §2/§36/§45/§46):** RF-05 builds no controls, no requirement↔control mapping, no evidence, no assessments, no findings, no remediation, no import engine, no LLM features, no roles/permissions, no frontend, no Redis/queues/workers. Schemas are `extra="forbid"` so out-of-scope fields cannot sneak in. RF-01–RF-04 modules are never modified (the compliance module is purely additive; unlike RF-04 there is no register join to make).

## Global Constraints

- Every compliance query is tenant-scoped: `tenant_id == settings.default_tenant_id` at the API layer, explicit `tenant_id` parameter in repository/service (spec §28). Unknown and cross-tenant framework/version/section/requirement ids are indistinguishable 404s; cross-scope references in create/update payloads are indistinguishable 400s (Ruling 9).
- No destructive deletion except empty sections (Ruling 7); frameworks/versions/requirements live on via `archive`/`retire`; retired rows stay queryable (spec §18/§40).
- Uniqueness and the applicability-reason rule are DB-enforced (spec §12), not merely application-checked.
- Out of scope (never build): controls, requirement mapping, evidence, compliance assessments, findings, remediation, monitoring/reporting (RF-06–RF-09), import engines (spec §36), roles/permissions, frontend, LLM features, Redis/queues/workflow engines (spec §45).
- Risk & Compliance subfeatures RF-01–RF-04 are untouched: no edits to `risk/`, `assessment/`, `risk_scoring/`, `risk_treatment/` modules; existing tests must stay green.
- Migration `0019` must be reversible (upgrade + downgrade) and carry FKs, check constraints, unique constraints, and the indexes listed in Task 2; existing migrations are never modified.
- The entire existing test suite must stay green after every task; OpenAPI contract count bumped exactly once (Task 9).
- `uv run ruff check .` clean; format only files this plan touches.
- Commit on branch `feature/rf05-compliance-frameworks` (from `main` HEAD `af7e5f7`); push to `origin` only after Task 10 passes; open a PR (RF-01–RF-04 precedent; user instructed "push the code to github once the implementation is done").

## Review Focus

1. **Uniqueness + code normalization (spec §9/§12/§39, Ruling 5)** — `" iso-42001 "` stored as `ISO-42001`; duplicate framework code → 409 `COMPLIANCE_FRAMEWORK_DUPLICATE` (case-insensitive via normalization); duplicate section/requirement code *within one version* → 409, while the identical code in a **different** version succeeds (spec §9's non-global uniqueness). Pinned by Tasks 2 (constraints), 4/6/7 (duplicate tests), 9 (API 409s).
2. **Lifecycle state machines (spec §16/§17/§18, Ruling 6)** — `draft→active→archived/retired` succeed with audit events; `archived→active`, `retired→active`, `active→draft`, archive-from-draft, retire-from-draft all → 409; PATCH payloads carrying `status` → 422 (`extra="forbid"`); retired requirements remain readable but reject PATCH/applicability → 409. Pinned by Tasks 3, 4, 5, 7.
3. **Applicability guard (spec §19, Ruling 8)** — `NOT_APPLICABLE` without reason → 422 at the endpoint; a direct DB insert with `NULL` reason violates `ck_compliance_requirements_applicability_reason` (IntegrityError); requirements are born `under_review`; applicability change emits `compliance.requirement_applicability_changed` (before/after) and *not* `..._updated`. Pinned by Tasks 2, 3, 7.
4. **Hierarchy validation (spec §6/§39/§40, Ruling 9)** — parent from another version / another tenant / nonexistent → the same 400; self-parent and A↔B cycles → 400; delete succeeds only for leaf-empty sections (204 + audit), sections holding requirements or child sections → 409 `COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY`. Pinned by Task 6.
5. **Tenant isolation (spec §28/§38 security tests, Rulings 2/3)** — tenant B's framework, version, section and requirement are unreachable (404) from tenant A on **every** read and mutation (get/patch/activate/archive/retire/delete/applicability); tenant A cannot create versions/sections/requirements under tenant B's parents (404/400, no existence leak). Pinned by Tasks 4–7, 9, 10.
6. **Count scoping & determinism (Ruling 11)** — framework counts ignore requirements under retired/draft versions; `current_version` is stable when two versions are active (greatest `effective_date`); framework list builds counts with one GROUP BY per page (assert exact counts, not N+1 behavior); overview metrics zero out on an empty tenant. Pinned by Tasks 4, 8, 9.
7. **Migration & contract integrity (Ruling 14/17)** — `0019` upgrade→downgrade→upgrade restores exactly the four tables with their constraints; conftest TRUNCATE includes all four tables (no cross-test leakage); OpenAPI operation count lands on exactly 139 with all 16 new path keys present. Pinned by Tasks 2, 9, 10.

---

### Task 1: Architecture inspection, spec + plan commit, green baseline

**Files:**
- Create: `docs/private/rf-05-compliance-framework-and-requirements.md` (the user's spec, committed verbatim)
- Create: `docs/superpowers/plans/2026-11-26-rf05-compliance-frameworks.md` (this file)
- No production code changes.

**Interfaces:**
- Consumes: repo conventions (documented in this plan's Rulings; inspected from `risk_treatment/`, `risk_scoring/`, `risk/`, `assessment/`, `audit/`, `app/main.py`, `tests/conftest.py`, `alembic/versions/0018_risk_treatment.py`).
- Produces: committed spec + plan; verified baseline; initialized ledger.

- [ ] **Step 1: Verify workspace state**

Run `git status`, `git branch --show-current`. Expected: clean tree on `main`. Create and switch to `feature/rf05-compliance-frameworks` from `main` HEAD (`af7e5f7`).

- [ ] **Step 2: Install dependencies**

Run `uv sync` (with `UV_LINK_MODE=copy`) from `backend/`. Expected: exits 0.

- [ ] **Step 3: Run the baseline suite**

Run `uv run pytest -q` from `backend/`. Expected: all existing tests pass (PostgreSQL reachable on localhost:5433). If failures pre-exist, stop and report.

- [ ] **Step 4: Commit spec + plan**

Commit both files as `docs(compliance): RF-05 compliance framework and requirements spec and plan`. Expected: clean `git status` except future work.

- [ ] **Step 5: Initialize ledger**

Run `sdd-workspace` for this plan; create `progress.md` with first line `# SDD ledger — plan: docs/superpowers/plans/2026-11-26-rf05-compliance-frameworks.md`; write the pre-flight shared-interface rows (Task 2 enums/errors/models/audit-events → Tasks 3–9; Task 3 schemas → Tasks 4–9; Task 4 framework service → Tasks 5, 8, 9; Task 5 version service → Tasks 6–9; Task 6 section service + Task 7 requirement service → Task 9; Task 9 bumps the OpenAPI count once → Task 10 must not; Task 8 seed → conftest deliberately unchanged) and the baseline test count.

---

### Task 2: Domain foundation (enums, errors, audit events, models, migration 0019, conftest)

**Files:**
- Create: `backend/app/modules/compliance/__init__.py`
- Create: `backend/app/modules/compliance/enums.py`
- Create: `backend/app/modules/compliance/errors.py`
- Create: `backend/app/modules/compliance/models.py`
- Create: `backend/alembic/versions/0019_compliance_frameworks.py`
- Modify: `backend/app/modules/audit/enums.py` (append the 16 `compliance.*` members, Ruling 12)
- Modify: `backend/tests/conftest.py` (TRUNCATE list: add `compliance_requirements, compliance_requirement_sections, compliance_framework_versions, compliance_frameworks` at the front)
- Test: `backend/tests/unit/test_compliance_models.py` (new)
- Test: `backend/tests/integration/test_migration.py` (extend)

**Interfaces:**
- Consumes: `app.core.db.Base`; `compliance_frameworks.id` for version FKs (created first in the same migration); `DomainError` from `app.modules.model_inventory.domain.errors`; `EVENT_TYPE_PATTERN` from `app.modules.audit.enums`.
- Produces (relied on by later tasks):
  - `ComplianceFrameworkType(StrEnum)`: `REGULATORY = "regulatory"`, `STANDARD = "standard"`, `CERTIFICATION = "certification"`, `INTERNAL = "internal"`, `CONTRACTUAL = "contractual"`, `OTHER = "other"` (spec §4).
  - `ComplianceFrameworkStatus(StrEnum)`: `DRAFT = "draft"`, `ACTIVE = "active"`, `ARCHIVED = "archived"` (spec §4).
  - `ComplianceFrameworkVersionStatus(StrEnum)`: `DRAFT = "draft"`, `ACTIVE = "active"`, `RETIRED = "retired"` (spec §5).
  - `ComplianceRequirementStatus(StrEnum)`: `DRAFT = "draft"`, `ACTIVE = "active"`, `RETIRED = "retired"` (spec §7).
  - `ComplianceRequirementApplicability(StrEnum)`: `APPLICABLE = "applicable"`, `NOT_APPLICABLE = "not_applicable"`, `UNDER_REVIEW = "under_review"` (spec §8).
  - `ComplianceRequirementPriority(StrEnum)`: `LOW = "low"`, `MEDIUM = "medium"`, `HIGH = "high"`, `CRITICAL = "critical"` (spec §7 — organizational priority, deliberately separate from RF-03 risk severity).
  - `FRAMEWORK_TRANSITIONS: dict[str, frozenset[str]]` = `draft → {active}`, `active → {archived}`, `archived → ∅` (Ruling 6).
  - `VERSION_TRANSITIONS: dict[str, frozenset[str]]` = `draft → {active}`, `active → {retired}`, `retired → ∅`.
  - `REQUIREMENT_TRANSITIONS: dict[str, frozenset[str]]` = `draft → {active}`, `active → {retired}`, `retired → ∅`.
  - Errors (all subclass `DomainError`): `ComplianceError` (COMPLIANCE_ERROR, 400, base — also the mapped target for stray IntegrityErrors), `ComplianceFrameworkNotFoundError` (COMPLIANCE_FRAMEWORK_NOT_FOUND, 404), `DuplicateComplianceFrameworkError` (COMPLIANCE_FRAMEWORK_DUPLICATE, 409), `InvalidComplianceFrameworkStatusError` (COMPLIANCE_FRAMEWORK_STATUS_INVALID, 409), `ComplianceFrameworkVersionNotFoundError` (COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND, 404), `DuplicateComplianceFrameworkVersionError` (COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE, 409), `InvalidComplianceFrameworkVersionStatusError` (COMPLIANCE_FRAMEWORK_VERSION_STATUS_INVALID, 409), `ComplianceRequirementSectionNotFoundError` (COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND, 404), `DuplicateComplianceRequirementSectionError` (COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE, 409), `ComplianceRequirementSectionNotEmptyError` (COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY, 409), `InvalidComplianceRequirementSectionError` (COMPLIANCE_REQUIREMENT_SECTION_INVALID, 400 — wrong-scope parent/section and cycles), `ComplianceRequirementNotFoundError` (COMPLIANCE_REQUIREMENT_NOT_FOUND, 404), `DuplicateComplianceRequirementError` (COMPLIANCE_REQUIREMENT_DUPLICATE, 409), `InvalidComplianceRequirementStatusError` (COMPLIANCE_REQUIREMENT_STATUS_INVALID, 409), `InvalidComplianceQueryError` (COMPLIANCE_QUERY_INVALID, 400 — all four list endpoints).
  - `AuditEventType` gains 16 members (Ruling 12): `COMPLIANCE_FRAMEWORK_CREATED = "compliance.framework_created"`, `COMPLIANCE_FRAMEWORK_UPDATED = "compliance.framework_updated"`, `COMPLIANCE_FRAMEWORK_ACTIVATED = "compliance.framework_activated"`, `COMPLIANCE_FRAMEWORK_ARCHIVED = "compliance.framework_archived"`, `COMPLIANCE_FRAMEWORK_VERSION_CREATED = "compliance.framework_version_created"`, `COMPLIANCE_FRAMEWORK_VERSION_UPDATED = "compliance.framework_version_updated"`, `COMPLIANCE_FRAMEWORK_VERSION_ACTIVATED = "compliance.framework_version_activated"`, `COMPLIANCE_FRAMEWORK_VERSION_RETIRED = "compliance.framework_version_retired"`, `COMPLIANCE_REQUIREMENT_SECTION_CREATED = "compliance.requirement_section_created"`, `COMPLIANCE_REQUIREMENT_SECTION_UPDATED = "compliance.requirement_section_updated"`, `COMPLIANCE_REQUIREMENT_SECTION_DELETED = "compliance.requirement_section_deleted"`, `COMPLIANCE_REQUIREMENT_CREATED = "compliance.requirement_created"`, `COMPLIANCE_REQUIREMENT_UPDATED = "compliance.requirement_updated"`, `COMPLIANCE_REQUIREMENT_ACTIVATED = "compliance.requirement_activated"`, `COMPLIANCE_REQUIREMENT_RETIRED = "compliance.requirement_retired"`, `COMPLIANCE_REQUIREMENT_APPLICABILITY_CHANGED = "compliance.requirement_applicability_changed"`.
  - `models.ComplianceFramework` — table `compliance_frameworks`: `id`, `tenant_id`, `name` (String 255), `code` (String 64), `description` (Text, nullable), `publisher` (String 255, nullable), `framework_type` (String 32), `status` (String 32, default `draft`), `website_url` (String 500, nullable), `created_by` (String 255, nullable), `created_at`, `updated_at`. Constraints: check `ck_compliance_frameworks_type` framework_type IN (6 values); check `ck_compliance_frameworks_status` status IN ('draft','active','archived'); unique `uq_compliance_frameworks_tenant_code` UNIQUE (tenant_id, code); indexes `ix_compliance_frameworks_tenant` (tenant_id), `ix_compliance_frameworks_tenant_status` (tenant_id, status), `ix_compliance_frameworks_tenant_type` (tenant_id, framework_type), `ix_compliance_frameworks_tenant_publisher` (tenant_id, publisher).
  - `models.ComplianceFrameworkVersion` — table `compliance_framework_versions`: `id`, `tenant_id`, `framework_id` (FK compliance_frameworks.id, RESTRICT), `version` (String 64), `release_date` (Date, nullable), `effective_date` (Date, nullable), `retirement_date` (Date, nullable), `status` (String 32, default `draft`), `description` (Text, nullable), `created_by` (String 255, nullable), `created_at`, `updated_at`. Constraints: check `ck_compliance_framework_versions_status` status IN ('draft','active','retired'); check `ck_compliance_framework_versions_dates` `(release_date IS NULL OR effective_date IS NULL OR release_date <= effective_date) AND (retirement_date IS NULL OR effective_date IS NULL OR effective_date <= retirement_date)`; unique `uq_compliance_framework_versions_framework_version` UNIQUE (framework_id, version); indexes `ix_compliance_framework_versions_tenant` (tenant_id), `ix_compliance_framework_versions_tenant_framework` (tenant_id, framework_id), `ix_compliance_framework_versions_tenant_status` (tenant_id, status), `ix_compliance_framework_versions_tenant_effective` (tenant_id, effective_date).
  - `models.ComplianceRequirementSection` — table `compliance_requirement_sections`: `id`, `tenant_id`, `framework_version_id` (FK compliance_framework_versions.id, RESTRICT), `parent_section_id` (self-FK compliance_requirement_sections.id, RESTRICT, nullable), `code` (String 64), `name` (String 255), `description` (Text, nullable), `sort_order` (Integer, default 0, server_default `0`), `created_at`, `updated_at` (**no `created_by`** — spec §6). Constraints: unique `uq_compliance_requirement_sections_version_code` UNIQUE (framework_version_id, code); indexes `ix_compliance_requirement_sections_tenant` (tenant_id), `ix_compliance_requirement_sections_version` (framework_version_id), `ix_compliance_requirement_sections_parent` (parent_section_id).
  - `models.ComplianceRequirement` — table `compliance_requirements`: `id`, `tenant_id`, `framework_version_id` (FK compliance_framework_versions.id, RESTRICT), `section_id` (FK compliance_requirement_sections.id, RESTRICT, nullable), `code` (String 64), `title` (String 255), `description` (Text, nullable), `requirement_text` (Text, NOT NULL), `guidance` (Text, nullable), `priority` (String 32, default `medium`), `status` (String 32, default `draft`), `applicability` (String 32, default `under_review`), `applicability_reason` (Text, nullable), `created_by` (String 255, nullable), `created_at`, `updated_at`. Constraints: check `ck_compliance_requirements_priority` priority IN ('low','medium','high','critical'); check `ck_compliance_requirements_status` status IN ('draft','active','retired'); check `ck_compliance_requirements_applicability` applicability IN ('applicable','not_applicable','under_review'); check `ck_compliance_requirements_applicability_reason` `applicability <> 'not_applicable' OR applicability_reason IS NOT NULL` (spec §19 DB backstop); unique `uq_compliance_requirements_version_code` UNIQUE (framework_version_id, code); indexes `ix_compliance_requirements_tenant` (tenant_id), `ix_compliance_requirements_version` (framework_version_id), `ix_compliance_requirements_section` (section_id), `ix_compliance_requirements_tenant_status` (tenant_id, status), `ix_compliance_requirements_tenant_applicability` (tenant_id, applicability), `ix_compliance_requirements_tenant_priority` (tenant_id, priority).
  - Migration revision `"0019"`, `down_revision="0018"`, file `0019_compliance_frameworks.py`, docstring header `"""compliance frameworks and requirements (RF-05)"""`, explicit `op.create_table` style matching `0018` (tables in parent→child order: frameworks, versions, sections, requirements; self-FK on sections; reversible downgrade drops indexes then tables, children first).
  - conftest TRUNCATE list includes the four new tables (front of the list, before `discovery_evidence`).

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_compliance_models.py`:
- `test_framework_enums` — `ComplianceFrameworkType` == `{regulatory, standard, certification, internal, contractual, other}`; `ComplianceFrameworkStatus` == `{draft, active, archived}`; `ComplianceFrameworkVersionStatus` == `{draft, active, retired}`; `ComplianceRequirementStatus` == `{draft, active, retired}`; `ComplianceRequirementApplicability` == `{applicable, not_applicable, under_review}`; `ComplianceRequirementPriority` == `{low, medium, high, critical}`; every stored value is lowercase.
- `test_transition_maps` — `FRAMEWORK_TRANSITIONS` / `VERSION_TRANSITIONS` / `REQUIREMENT_TRANSITIONS` match Ruling 6 exactly (terminal sets empty; `draft` reaches only `active`).
- `test_compliance_audit_event_names_match_pattern` — the 16 new `AuditEventType` members equal the exact strings of Ruling 12 and each matches `EVENT_TYPE_PATTERN`.
- `test_compliance_tables_shape` — `__tablename__` values are the four spec §11 table names; required columns present (framework: `code`, `framework_type`, `website_url`; version: `framework_id`, `version`, `release_date`, `retirement_date`; section: `framework_version_id`, `parent_section_id`, `sort_order` and **no** `created_by`; requirement: `section_id`, `requirement_text`, `guidance`, `applicability`, `applicability_reason`).
- `test_compliance_check_and_unique_constraints` — inspect `__table__.constraints` contains the named checks with expected SQL fragments (including `applicability <> 'not_applicable' OR applicability_reason IS NOT NULL`); inspect `__table__.indexes` contains the four `uq_*` names with `unique=True`.

Extend `backend/tests/integration/test_migration.py` with `test_compliance_tables_exist` — reflects all four tables via `sa.inspect`, asserting columns (`framework_type`, `retirement_date`, `parent_section_id`, `applicability_reason`), FKs (versions→frameworks, sections→versions, sections→sections, requirements→versions, requirements→sections), and the unique constraints `uq_compliance_frameworks_tenant_code`, `uq_compliance_framework_versions_framework_version`, `uq_compliance_requirement_sections_version_code`, `uq_compliance_requirements_version_code`.

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/unit/test_compliance_models.py tests/integration/test_migration.py -q`. Expected: FAIL/ERROR — `ModuleNotFoundError: app.modules.compliance` (feature missing, not typo).

- [ ] **Step 3: Implement**

Create `__init__.py` (one-line docstring, `risk_treatment` style), `enums.py`, `errors.py`, `models.py` per Interfaces; append the 16 audit members; write migration `0019_compliance_frameworks.py`; add the four tables to the conftest TRUNCATE list.

- [ ] **Step 4: Run and watch them pass**

Run `uv run pytest tests/unit/test_compliance_models.py tests/integration/test_migration.py -q`. Expected: PASS. Then run the full suite `uv run pytest -q` — expected all green (conftest rebuilds the test DB from migrations each session).

- [ ] **Step 5: Lint + commit**

`uv run ruff check .` clean; `uv run ruff format` on touched files. Commit: `feat(compliance): compliance domain enums, errors, models, audit events and migration 0019 (RF-05)`.

---

### Task 3: Pydantic schemas (frameworks, versions, sections, requirements, applicability, overview, filters)

**Files:**
- Create: `backend/app/modules/compliance/schemas.py`
- Test: `backend/tests/unit/test_compliance_schemas.py` (new)

**Interfaces:**
- Consumes: enums from Task 2.
- Produces (relied on by Tasks 4–9) — all `extra="forbid"` unless noted:
  - `ComplianceFrameworkCreate`: `name` (strip, 1..255, required), `code` (strip+UPPERCASE, 1..64, required), `description` optional (max 10000, blank→None), `publisher` optional (max 255, blank→None), `framework_type` `ComplianceFrameworkType` required, `website_url` optional (max 500, blank→None). No `status` (always `draft` — Ruling 6), no `tenant_id`.
  - `ComplianceFrameworkUpdate`: `name`, `code`, `description`, `publisher`, `framework_type`, `website_url` — all optional, same validators; never `status` (Ruling 16).
  - `ComplianceFrameworkVersionCreate`: `version` (strip, 1..64, required), `release_date` `date | None`, `effective_date` `date | None`, `retirement_date` `date | None`, `description` optional (max 10000, blank→None); model validator: `release_date ≤ effective_date` when both present, and `effective_date ≤ retirement_date` when both present, else `ValidationError` (422, spec §39). No `status`.
  - `ComplianceFrameworkVersionUpdate`: `release_date`, `effective_date`, `retirement_date`, `description` all optional; same payload-pair date validator; never `version`, never `status` (Ruling 16).
  - `ComplianceRequirementSectionCreate`: `code` (strip+UPPERCASE, 1..64, required), `name` (strip, 1..255, required), `description` optional (max 10000, blank→None), `sort_order: int = 0`, `parent_section_id: UUID | None = None`.
  - `ComplianceRequirementSectionUpdate`: `code`, `name`, `description`, `sort_order`, `parent_section_id: UUID | None = None` all optional; `parent_section_id` semantics are fields_set-based (Ruling 16) — schema merely permits explicit null.
  - `ComplianceRequirementCreate`: `code` (strip+UPPERCASE, 1..64, required), `title` (strip, 1..255, required), `requirement_text` (strip, 1..50000, required — spec §39), `description` optional (max 10000, blank→None), `guidance` optional (max 10000, blank→None), `priority: ComplianceRequirementPriority = MEDIUM`, `section_id: UUID | None = None`. **No `applicability` and no `status` fields** (Ruling 8; adding either → `ValidationError`).
  - `ComplianceRequirementUpdate`: `code`, `title`, `description`, `requirement_text`, `guidance`, `priority`, `section_id: UUID | None = None` all optional (section_id fields_set semantics); never `status`, never `applicability`/`applicability_reason` (Ruling 16).
  - `ComplianceRequirementApplicabilityUpdate`: `applicability` `ComplianceRequirementApplicability` required, `applicability_reason` optional (max 10000, blank→None); model validator: `NOT_APPLICABLE` → non-blank reason else `ValidationError` (422, spec §19).
  - Response schemas (each `from_attributes=True`, tz-aware validators on `created_at`/`updated_at` RF-01 style): `ComplianceFrameworkResponse` (`id`, `tenant_id`, `name`, `code`, `description`, `publisher`, `framework_type`, `status`, `website_url`, `created_by`, `current_version: str | None = None`, `requirement_count: int = 0`, `applicable_count: int = 0`, `under_review_count: int = 0`, `not_applicable_count: int = 0`, `retired_count: int = 0`, `versions: list[ComplianceFrameworkVersionSummary] = []` — **populated on detail only**, `created_at`, `updated_at`); `ComplianceFrameworkVersionSummary` (`id`, `version`, `effective_date`, `status`, `requirement_count`); `ComplianceFrameworkVersionResponse` (`id`, `tenant_id`, `framework_id`, `version`, `release_date`, `effective_date`, `retirement_date`, `status`, `description`, `created_by`, `requirement_count: int = 0`, `created_at`, `updated_at`); `ComplianceRequirementSectionResponse` (`id`, `tenant_id`, `framework_version_id`, `parent_section_id`, `code`, `name`, `description`, `sort_order`, `created_at`, `updated_at`); `ComplianceRequirementResponse` (`id`, `tenant_id`, `framework_version_id`, `section_id`, `code`, `title`, `description`, `requirement_text`, `guidance`, `priority`, `status`, `applicability`, `applicability_reason`, `created_by`, `created_at`, `updated_at`, plus detail-only labels `framework_name: str | None = None`, `framework_code: str | None = None`, `framework_version: str | None = None`, `section_code: str | None = None`, `section_name: str | None = None`); `ComplianceOverviewResponse` (`active_frameworks`, `active_framework_versions`, `total_requirements`, `applicable_requirements`, `under_review_requirements`, `not_applicable_requirements` — all `int = 0`, spec §35).
  - List wrappers (all): `items`, `page`, `page_size`, `total`, `total_pages` — `ComplianceFrameworkListResponse`, `ComplianceFrameworkVersionListResponse`, `ComplianceRequirementSectionListResponse`, `ComplianceRequirementListResponse`.
  - Filters (all `extra="forbid"`): `ComplianceFrameworkFilter` (`page`, `page_size` le 100, `framework_type` optional, `status` optional, `publisher` optional max 255, `search` optional max 255, `sort_by` whitelist `created_at|updated_at|name|code` default `created_at`, `sort_order` default `desc`); `ComplianceFrameworkVersionFilter` (`page`, `page_size`, `status` optional, `sort_by` whitelist `created_at|effective_date` default `created_at`, `sort_order` default `desc`); `ComplianceRequirementSectionFilter` (`page`, `page_size`, `parent_section_id` optional UUID — **no sort params**, Ruling 15); `ComplianceRequirementFilter` (`page`, `page_size`, `section_id` optional UUID, `status` optional, `applicability` optional, `priority` optional, `code` optional max 64 normalized-uppercase, `search` optional max 255, `sort_by` whitelist `code|created_at|updated_at` default `code`, `sort_order` default `asc`).

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_compliance_schemas.py`:
- `test_framework_create_requires_name_and_code` (each missing → `ValidationError`; blank/whitespace → `ValidationError`).
- `test_framework_create_normalizes_code` (`"  iso-42001 "` → `"ISO-42001"`; `"a.5.1"` → `"A.5.1"`).
- `test_framework_create_rejects_extra_and_status_fields` (`status: "active"` → `ValidationError`; `tenant_id` → `ValidationError`).
- `test_framework_create_rejects_bogus_type` (`"regulation"` → `ValidationError`; `"STANDARD"` valid — enum is case-insensitive at parse, stored lowercase).
- `test_framework_update_is_partial_and_rejects_status` (name-only payload valid; `status` → `ValidationError`).
- `test_version_create_rejects_inverted_dates` (release 2027-01-15, effective 2026-12-01 → `ValidationError`).
- `test_version_create_rejects_retirement_before_effective` (effective 2026-06-01, retirement 2026-01-01 → `ValidationError`).
- `test_version_create_accepts_single_dates` (only effective → valid; only release → valid).
- `test_version_update_rejects_version_label_and_status` (both → `ValidationError`).
- `test_section_create_requires_code_and_name` and `test_section_create_normalizes_code_and_defaults_sort_order` (`" a.5 "` → `"A.5"`; `sort_order` defaults 0).
- `test_requirement_create_requires_code_title_requirement_text` (each missing/blank → `ValidationError`).
- `test_requirement_create_has_no_applicability_or_status_field` (`applicability` → `ValidationError`, `status` → `ValidationError`; `priority` defaults `medium`; `section_id` optional).
- `test_requirement_update_rejects_status_and_applicability` (both → `ValidationError`).
- `test_applicability_not_applicable_requires_reason` (`NOT_APPLICABLE` + `None`/`""`/`"   "` → `ValidationError`; + non-blank reason → valid).
- `test_applicability_applicable_and_under_review_accept_missing_reason` (both valid without reason).
- `test_filter_defaults` (frameworks: page 1 / 25 / created_at / desc; requirements: code / asc; sections: no sort fields — `model_fields` has no `sort_by`).
- `test_requirement_filter_normalizes_code` (`"a.5.1"` → `"A.5.1"`).
- `test_response_requires_timezone_aware_timestamps` (naive `created_at` on `ComplianceRequirementResponse` → `ValidationError`).
- `test_overview_response_defaults_to_zeroes`.

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/unit/test_compliance_schemas.py -q`. Expected: ERROR — `ModuleNotFoundError: app.modules.compliance.schemas`.

- [ ] **Step 3: Implement**

`schemas.py` per Interfaces (strip/uppercase validators and tz-aware timestamp validators mirror `risk_treatment/schemas.py`; date cross-validators as `model_validator(mode="after")`; applicability rule as a `model_validator(mode="after")`).

- [ ] **Step 4: Run and watch them pass**

Run `uv run pytest tests/unit/test_compliance_schemas.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): compliance schemas with code normalization and applicability validation (RF-05)`.

---

### Task 4: Repository + ComplianceFrameworkService — framework CRUD, lifecycle, counts

**Files:**
- Create: `backend/app/modules/compliance/repository.py`
- Create: `backend/app/modules/compliance/service.py`
- Test: `backend/tests/integration/test_compliance_framework_service.py` (new)

**Interfaces:**
- Consumes: models/enums/errors/schemas (Tasks 2–3), `AuditService.record_event`, repository patterns from `risk_treatment/repository.py`.
- Produces (relied on by Tasks 5–9) — repository module-level functions (`db` first, `tenant_id` second, RF-01 style):
  - `create_framework(db, **fields) -> ComplianceFramework`; `get_framework(db, tenant_id, framework_id) -> ComplianceFramework | None`; `find_framework_by_code(db, tenant_id, code) -> ComplianceFramework | None`; `list_frameworks(db, tenant_id, filters) -> tuple[list, int]` with `FRAMEWORK_SORT_COLUMNS = {"created_at", "updated_at", "name", "code"}` (unknown → `InvalidComplianceQueryError`); `commit_framework(db)` (IntegrityError → rollback + `DuplicateComplianceFrameworkError` when the message names `uq_compliance_frameworks_tenant_code`, else `ComplianceError`); `framework_requirement_counts(db, tenant_id, framework_ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]` (one GROUP BY over requirements joined to **active** versions, keyed by framework_id with keys `total/applicable/under_review/not_applicable/retired`, missing frameworks → all-zero entry supplied by caller); `framework_versions_for(db, tenant_id, framework_ids) -> dict[UUID, list[ComplianceFrameworkVersion]]` (active versions first ordered `effective_date desc, version desc` for `current_version` selection); `select_current_version(versions) -> ComplianceFrameworkVersion | None` (pure: active only, greatest `effective_date`, tie → greatest `version` string — Ruling 11).
  - `ComplianceFrameworkService(db, tenant_id, request_id=None, actor=None, source="api")` (constructor identical to `RiskTreatmentService`):
    - `create(payload: ComplianceFrameworkCreate) -> ComplianceFramework` — `find_framework_by_code` on normalized code exists → `DuplicateComplianceFrameworkError` 409; insert with `status="draft"`, `created_by=self.actor`; audit `compliance.framework_created` (`resource_type="compliance_framework"`, `resource_id=str(id)`, `after_state=framework_audit_state(...)`); single commit (IntegrityError race → 409 dup via `commit_framework`).
    - `get(framework_id) -> ComplianceFramework` — tenant-scoped 404.
    - `list(filters) -> tuple[list, int]` — tenant-scoped; filters type/status/publisher/search (`ILIKE %term%` over name and code).
    - `update(framework_id, payload: ComplianceFrameworkUpdate) -> ComplianceFramework` — tenant 404; `code` in payload and different → re-check duplicate → 409; applies non-None fields; audit `compliance.framework_updated` with `changed_fields`; single commit; no-op PATCH (no changed fields) commits without an event (RF-04 behavior).
    - `activate(framework_id) -> ComplianceFramework` — tenant 404; `ComplianceFrameworkStatus.ACTIVE not in FRAMEWORK_TRANSITIONS[current]` → `InvalidComplianceFrameworkStatusError` 409 (so `draft` succeeds, `active`/`archived` 409); sets status; audit `compliance.framework_activated`; single commit.
    - `archive(framework_id)` — same shape with `ARCHIVED` (only from `active`).
    - `framework_audit_state(framework) -> dict` module helper (name, code, framework_type, status, publisher, website_url, description).
- Audit: nothing further (all 16 event types already added in Task 2).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_framework_service.py` (fixtures: `db`; helper `_service(db, tenant_id=None)` → `ComplianceFrameworkService(db, tenant_id or settings.default_tenant_id)`; helper `_payload(**overrides)` → `ComplianceFrameworkCreate(name="ISO/IEC 42001", code="ISO-42001", framework_type=STANDARD, publisher="ISO", …)`; `other_tenant = uuid4()`):
- `test_create_framework_persists_draft_with_audit` (status `draft`, code stored uppercase, `created_by` None; audit `compliance.framework_created`, `resource_type` `compliance_framework`, `metadata` empty/None-safe; `created_at`/`updated_at` tz-aware).
- `test_create_framework_duplicate_code_409` (same tenant re-create with `"iso-42001"` → `DuplicateComplianceFrameworkError`, code `COMPLIANCE_FRAMEWORK_DUPLICATE`).
- `test_get_framework_tenant_scoped` (tenant B's framework → `ComplianceFrameworkNotFoundError` from tenant A's service).
- `test_list_frameworks_filters_and_pagination` (two STANDARD + one INTERNAL; `framework_type=internal` → 1; `status=draft` → all; `publisher="iso"` → 2; `search="42001"` → 1; unknown sort → `InvalidComplianceQueryError` 400 `COMPLIANCE_QUERY_INVALID`; page_size 1 → `total_pages` 2).
- `test_update_framework_changes_fields_with_audit` (rename + publisher change → both in `changed_fields`; audit `compliance.framework_updated` before/after states).
- `test_update_framework_duplicate_code_409` (patch code to another existing framework's code → 409).
- `test_update_framework_ignores_no_op` (same values → no `compliance.framework_updated` event).
- `test_framework_lifecycle_activate_archive` (create → `activate` → `active` + audit `compliance.framework_activated` → `archive` → `archived` + audit `compliance.framework_archived`).
- `test_activate_archived_framework_409` (`archived` → activate → `InvalidComplianceFrameworkStatusError`, status unchanged).
- `test_activate_active_framework_409` and `test_archive_draft_framework_409` (state machine has no self-loops / skips).
- `test_framework_mutations_cross_tenant_404` (update/activate/archive tenant B's framework from tenant A → 404).
- `test_framework_requirement_counts_scoped_to_active_versions` (seed via direct inserts: framework with versions v1 active + v2 retired, requirements under each — counts report only v1's requirements; `select_current_version` picks v1).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_framework_service.py -q`. Expected: ERROR — `ModuleNotFoundError: app.modules.compliance.repository` / service.

- [ ] **Step 3: Implement**

`repository.py` (framework block + counts/versions helpers), `service.py` (`ComplianceFrameworkService` + `framework_audit_state`) per Interfaces.

- [ ] **Step 4: Run and watch them pass**

`uv run pytest tests/integration/test_compliance_framework_service.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): framework service with lifecycle, counts and audit (RF-05)`.

---

### Task 5: Framework version service (create/get/list/update/activate/retire)

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (version block)
- Modify: `backend/app/modules/compliance/service.py` (version methods on `ComplianceFrameworkService`)
- Test: `backend/tests/integration/test_compliance_framework_version_service.py` (new)

**Interfaces:**
- Consumes: Task 2–4 enums/errors/schemas/repository/audit helpers.
- Produces (relied on by Tasks 6–9):
  - Repository: `create_version(db, **fields)`, `get_version(db, tenant_id, version_id)`, `find_version(db, tenant_id, framework_id, version)`, `list_versions(db, tenant_id, framework_id, filters) -> tuple[list, int]` with `FRAMEWORK_VERSION_SORT_COLUMNS = {"created_at", "effective_date"}` (unknown → `InvalidComplianceQueryError`), `version_requirement_counts(db, tenant_id, version_ids) -> dict[UUID, int]` (GROUP BY, all statuses), `commit_version(db)` (IntegrityError naming `uq_compliance_framework_versions_framework_version` → `DuplicateComplianceFrameworkVersionError`, else `ComplianceError`).
  - `ComplianceFrameworkService` gains:
    - `create_version(framework_id, payload: ComplianceFrameworkVersionCreate) -> ComplianceFrameworkVersion` — framework exists in tenant else `ComplianceFrameworkNotFoundError` 404; `find_version` exists → `DuplicateComplianceFrameworkVersionError` 409; insert `status="draft"`, `created_by=self.actor`; audit `compliance.framework_version_created` (`resource_type="compliance_framework_version"`, `metadata={"framework_id": str(framework_id)}`); single commit.
    - `get_version(version_id) -> ComplianceFrameworkVersion` — tenant 404.
    - `list_versions(framework_id, filters) -> tuple[list, int]` — framework 404 first, then tenant-scoped page.
    - `update_version(version_id, payload: ComplianceFrameworkVersionUpdate) -> ComplianceFrameworkVersion` — tenant 404; **effective-value date check** (payload-over-stored: build effective `{release,effective,retirement}`, apply Ruling 10's two inequalities, violation → `ComplianceError` 400 naming the violated pair) *before* mutation; applies non-None fields; audit `compliance.framework_version_updated` with `changed_fields`; single commit.
    - `activate_version(version_id)` — `VERSION_TRANSITIONS`: only `draft → active`, else `InvalidComplianceFrameworkVersionStatusError` 409; never touches sibling versions (Ruling 6); audit `compliance.framework_version_activated`; commit.
    - `retire_version(version_id)` — only `active → retired` (status only; `retirement_date` stays whatever PATCH set — Ruling 6 note); audit `compliance.framework_version_retired`; commit.
    - `version_audit_state(version) -> dict` module helper (framework_id, version, status, release_date, effective_date, retirement_date, description).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_framework_version_service.py` (fixtures: seeded framework via `ComplianceFrameworkService.create`; `other_tenant` framework):
- `test_create_version_persists_draft_with_audit` (version "2023", dates echoed, status `draft`, audit `compliance.framework_version_created` with `metadata.framework_id`).
- `test_create_version_duplicate_within_framework_409` (same label twice → 409 `COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE`).
- `test_create_version_same_label_other_framework_allowed` (second framework + "2023" → created — uniqueness is per framework, spec §12).
- `test_create_version_unknown_framework_404` and `test_create_version_cross_tenant_framework_404`.
- `test_create_version_inverted_dates_422` (release after effective → schema `ValidationError` — construct via payload).
- `test_update_version_effective_dates_enforced` (stored effective 2026-01-01; PATCH `retirement_date=2025-06-01` alone → `ComplianceError` 400 with message naming `effective_date`; no row change).
- `test_update_version_changes_dates_with_audit` (valid retirement → stored + `changed_fields` audit).
- `test_update_version_rejects_label_change` (schema has no `version` field — `ValidationError`).
- `test_version_lifecycle_activate_retire` (draft → `activate` → `active` + audit `..._activated` → `retire` → `retired` + audit `..._retired`; sibling active version untouched when a second version activates — Ruling 6).
- `test_activate_retired_version_409` and `test_retire_draft_version_409` (invalid transitions → 409, status unchanged).
- `test_list_versions_tenant_scoped_sorted` (default created_at desc; unknown sort → 400; cross-tenant framework's versions never listed).
- `test_version_mutations_cross_tenant_404` (get/update/activate/retire tenant B's version → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_framework_version_service.py -q`. Expected: FAIL — `create_version` not found (feature missing, not typo).

- [ ] **Step 3: Implement**

Version repository block + `ComplianceFrameworkService` version methods + `version_audit_state` per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): framework version service with date rules and lifecycle (RF-05)`.

---

### Task 6: Section service (create/get/list/update/delete + hierarchy validation)

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (section block)
- Modify: `backend/app/modules/compliance/service.py` (`ComplianceRequirementService` — new class)
- Test: `backend/tests/integration/test_compliance_section_service.py` (new)

**Interfaces:**
- Consumes: Tasks 2–5 (version lookup for scope checks), `AuditService`.
- Produces (relied on by Tasks 7–9):
  - Repository: `create_section(db, **fields)`, `get_section(db, tenant_id, section_id)`, `get_section_in_version(db, tenant_id, framework_version_id, section_id) -> ComplianceRequirementSection | None` (the Ruling 9 scoped lookup — cross-tenant/cross-version/nonexistent all return None), `find_section(db, tenant_id, framework_version_id, code)`, `list_sections(db, tenant_id, framework_version_id, filters) -> tuple[list, int]` (order `sort_order asc, code asc`, then id tiebreak; tenant+version scoped), `count_section_requirements(db, tenant_id, section_id) -> int` (any status), `count_section_children(db, tenant_id, section_id) -> int`, `delete_section(db, section)`, `commit_section(db)` (IntegrityError naming `uq_compliance_requirement_sections_version_code` → `DuplicateComplianceRequirementSectionError`, else `ComplianceError`).
  - `ComplianceRequirementService(db, tenant_id, request_id=None, actor=None, source="api")` (same constructor shape) gains:
    - `create_section(framework_version_id, payload: ComplianceRequirementSectionCreate) -> ComplianceRequirementSection` — version exists in tenant else `ComplianceFrameworkVersionNotFoundError` 404; `parent_section_id` given → `get_section_in_version(...)` is None → `InvalidComplianceRequirementSectionError` 400 (Ruling 9); `find_section` exists → `DuplicateComplianceRequirementSectionError` 409; insert; audit `compliance.requirement_section_created` (`resource_type="compliance_requirement_section"`, `metadata={"framework_version_id", "parent_section_id"}`); single commit.
    - `get_section(section_id) -> ComplianceRequirementSection` — tenant 404.
    - `list_sections(framework_version_id, filters) -> tuple[list, int]` — version 404 first, then scoped page.
    - `update_section(section_id, payload: ComplianceRequirementSectionUpdate) -> ComplianceRequirementSection` — tenant 404; `parent_section_id` **in `payload.model_fields_set`**: non-None → scoped lookup else 400; then cycle check — walk `parent_section_id` chain via `get_section` (guard: ≥100 hops → `InvalidComplianceRequirementSectionError`) and if the walk reaches `section_id` itself → 400 `InvalidComplianceRequirementSectionError` (covers self-parent); `code` in payload and different → duplicate re-check → 409; applies changes (`parent_section_id` applied even when explicitly null — detach to root, Ruling 16); audit `compliance.requirement_section_updated` with `changed_fields`; single commit.
    - `delete_section(section_id) -> None` — tenant 404; `count_section_requirements > 0` or `count_section_children > 0` → `ComplianceRequirementSectionNotEmptyError` 409 (message names which blocker); audit `compliance.requirement_section_deleted` with `before_state=section_audit_state(...)` staged **before** the delete; `delete_section` + single commit (stray IntegrityError → `ComplianceError` 400).
    - `section_audit_state(section) -> dict` module helper (framework_version_id, parent_section_id, code, name, sort_order).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_section_service.py` (fixtures: framework + version "1.0" created through `ComplianceFrameworkService`; second version of same framework; `other_tenant` version; helper `_svc(db, tenant=None)`, `_payload(code, name, **kw)`):
- `test_create_section_persists_with_audit` (code `"a.5"` normalized `"A.5"`, sort_order 0 default, audit `compliance.requirement_section_created` with `metadata.framework_version_id`).
- `test_create_nested_sections` (A.5 root, A.5.1 with `parent_section_id=A.5` → stored parent; grandchild A.5.1.1 → three-level chain).
- `test_create_section_duplicate_code_within_version_409` (same code twice → 409 `COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE`).
- `test_create_section_same_code_other_version_allowed` (A.5 under version "2.0" → created, spec §12 per-version uniqueness).
- `test_create_section_parent_from_other_version_400` (parent in version "2.0", child path version "1.0" → 400 `COMPLIANCE_REQUIREMENT_SECTION_INVALID`).
- `test_create_section_parent_cross_tenant_400_and_unknown_parent_400` (both → the same 400 code — no leak, Ruling 9).
- `test_create_section_unknown_version_404` / cross-tenant version → 404.
- `test_list_sections_ordered_by_sort_order_then_code` (roots with sort_order 5, 1 → 1 first; unknown query param rejected at API — here assert ordering and tenant scoping).
- `test_update_section_reparents_with_audit` (A.5.1 → parent A.6; `changed_fields` contains `parent_section_id`; audit `compliance.requirement_section_updated`).
- `test_update_section_rejects_self_parent` (`parent_section_id` = self → 400).
- `test_update_section_rejects_cycle` (A parent B, B parent A → 400; row unchanged).
- `test_update_section_explicit_null_parent_detaches` (`{"parent_section_id": None}` → stored None — Ruling 16).
- `test_delete_empty_leaf_section_succeeds` (row gone; audit `compliance.requirement_section_deleted` with before_state carrying the code).
- `test_delete_section_with_requirement_409` (requirement attached → `ComplianceRequirementSectionNotEmptyError`, row still present).
- `test_delete_section_with_child_409` (child section attached → 409).
- `test_section_mutations_cross_tenant_404` (get/update/delete tenant B's section → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_section_service.py -q`. Expected: ERROR — `ComplianceRequirementService` not defined / `create_section` missing.

- [ ] **Step 3: Implement**

Section repository block + `ComplianceRequirementService` (constructor, section methods, `section_audit_state`) per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): requirement section service with hierarchy validation (RF-05)`.

---

### Task 7: Requirement service (CRUD, lifecycle, applicability, filters/search)

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (requirement block)
- Modify: `backend/app/modules/compliance/service.py` (requirement methods + `requirement_audit_state`)
- Test: `backend/tests/integration/test_compliance_requirement_service.py` (new)

**Interfaces:**
- Consumes: Tasks 2–6 (scoped section lookup `get_section_in_version`, version lookup, `REQUIREMENT_TRANSITIONS`).
- Produces (relied on by Tasks 8–9):
  - Repository: `create_requirement(db, **fields)`, `get_requirement(db, tenant_id, requirement_id)`, `find_requirement(db, tenant_id, framework_version_id, code)`, `list_requirements(db, tenant_id, framework_version_id, filters) -> tuple[list, int]` with `REQUIREMENT_SORT_COLUMNS = {"code", "created_at", "updated_at"}` (unknown → `InvalidComplianceQueryError`); conditions: optional `section_id` equality, `status`, `applicability`, `priority` equality, `code` equality, `search` → `or_(code.ilike, title.ilike, requirement_text.ilike, f"%{term}%")`; `commit_requirement(db)` (IntegrityError naming `uq_compliance_requirements_version_code` → `DuplicateComplianceRequirementError`, else `ComplianceError`).
  - `ComplianceRequirementService` gains:
    - `create_requirement(framework_version_id, payload: ComplianceRequirementCreate) -> ComplianceRequirement` — version 404; `section_id` given → scoped lookup None → 400 `InvalidComplianceRequirementSectionError`; duplicate → 409; insert with `status="draft"`, `applicability="under_review"` (Ruling 8), `created_by=self.actor`; audit `compliance.requirement_created` (`resource_type="compliance_requirement"`, `metadata={"framework_version_id", "section_id"}`); single commit.
    - `get_requirement(requirement_id) -> ComplianceRequirement` — tenant 404.
    - `list_requirements(framework_version_id, filters) -> tuple[list, int]` — version 404 first, then scoped page (spec §21 filters/sort/search).
    - `update_requirement(requirement_id, payload: ComplianceRequirementUpdate) -> ComplianceRequirement` — tenant 404; status `retired` → `InvalidComplianceRequirementStatusError` 409 (terminal immutable); `code` change → duplicate re-check 409; `section_id` in `model_fields_set`: non-None → scoped (same version) lookup else 400, explicit null detaches (spec §11); applies non-None fields; audit `compliance.requirement_updated` with `changed_fields`; single commit.
    - `activate_requirement(requirement_id)` — only `draft → active`, else `InvalidComplianceRequirementStatusError` 409; audit `compliance.requirement_activated`; commit.
    - `retire_requirement(requirement_id)` — only `active → retired`; retired row stays readable (get/list unaffected); audit `compliance.requirement_retired`; commit.
    - `set_applicability(requirement_id, payload: ComplianceRequirementApplicabilityUpdate) -> ComplianceRequirement` — tenant 404; status `retired` → 409 `InvalidComplianceRequirementStatusError` (Ruling 8); reason rule already schema-enforced (422) — service stores `payload.applicability.value` + `payload.applicability_reason` exactly (None clears); audit **only** `compliance.requirement_applicability_changed` with `before_state`/`after_state` (both carrying applicability + reason) and `changed_fields=["applicability", "applicability_reason"]`; single commit.
    - `requirement_audit_state(requirement) -> dict` module helper (framework_version_id, section_id, code, title, status, priority, applicability, applicability_reason).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_requirement_service.py` (fixtures: framework + active version + sections A.5/A.6 via the services; `other_tenant` version; `_svc(db, tenant=None)`, `_payload(code, title, requirement_text, **kw)`):
- `test_create_requirement_birth_state_with_audit` (status `draft`, applicability `under_review`, priority `medium`, `created_by` None; audit `compliance.requirement_created`).
- `test_create_requirement_required_fields` (blank `title`/`requirement_text` → `ValidationError` at schema — assert via schema construction here or in unit tests; service-level: code normalization `" a.5.1 "` → `"A.5.1"`).
- `test_create_requirement_duplicate_code_within_version_409` (→ 409 `COMPLIANCE_REQUIREMENT_DUPLICATE`).
- `test_create_requirement_same_code_other_version_allowed` (spec §9 — second version + `A.5.1` → created).
- `test_create_requirement_section_must_match_version_400` (section from other version → 400; cross-tenant section → same 400; unknown section → same 400).
- `test_create_requirement_without_section_allowed` (`section_id` None → stored None, spec §11).
- `test_create_requirement_unknown_version_404` / cross-tenant version → 404.
- `test_list_requirements_filters_and_search` (seed 3: A.5.1 HIGH draft/under_review, A.5.2 MEDIUM active/applicable, A.6.1 CRITICAL active/not_applicable with reason): `status=active` → 2; `priority=high` → 1; `applicability=not_applicable` → 1; `code="a.5.1"` (normalized) → 1; `search="AI policy"` matches title; `search="shall establish"` matches requirement_text; default order code asc (`A.5.1, A.5.2, A.6.1`); unknown sort → 400 `COMPLIANCE_QUERY_INVALID`; `section_id` filter → scoped rows.
- `test_requirement_lifecycle_activate_retire_with_audit` (draft → `activate` → `active` + audit `compliance.requirement_activated` → `retire` → `retired` + audit `compliance.requirement_retired`; `get` after retire still returns the row — spec §18).
- `test_activate_retired_requirement_409` / `test_retire_draft_requirement_409` / `test_patch_retired_requirement_409` (→ `InvalidComplianceRequirementStatusError`, row unchanged).
- `test_set_applicability_not_applicable_requires_reason` (construct `ComplianceRequirementApplicabilityUpdate(applicability=NOT_APPLICABLE)` → `ValidationError`; with reason → applied).
- `test_set_applicability_not_applicable_persists_reason` (reason stored verbatim; audit `compliance.requirement_applicability_changed` with before `under_review` / after `not_applicable`; **no** `compliance.requirement_updated` event).
- `test_set_applicability_clears_reason_on_applicable` (NOT_APPLICABLE with reason → APPLICABLE with reason None → stored None).
- `test_set_applicability_on_retired_requirement_409`.
- `test_db_check_rejects_null_reason` (direct `db.add(ComplianceRequirement(..., applicability="not_applicable", applicability_reason=None))` + `db.flush()` → `IntegrityError` — pins the spec §19 DB backstop; rollback after).
- `test_requirement_detach_from_section` (PATCH `section_id: None` via fields_set → stored None; PATCH without the key leaves it).
- `test_requirement_mutations_cross_tenant_404` (get/update/activate/retire/applicability on tenant B's requirement → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_requirement_service.py -q`. Expected: FAIL — `create_requirement` not found (feature missing, not typo).

- [ ] **Step 3: Implement**

Requirement repository block + `ComplianceRequirementService` requirement methods + `requirement_audit_state` per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Then section regression: `uv run pytest tests/integration/test_compliance_section_service.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): requirement service with lifecycle, applicability and search (RF-05)`.

---

### Task 8: Compliance overview metrics + synthetic seed dataset

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (overview queries)
- Modify: `backend/app/modules/compliance/service.py` (`ComplianceFrameworkService.get_overview`)
- Create: `backend/app/modules/compliance/seed.py`
- Modify: `backend/app/seed.py` (call `seed_compliance_framework` in `__main__`)
- Test: `backend/tests/integration/test_compliance_overview_service.py` (new)
- Test: `backend/tests/integration/test_compliance_seed.py` (new)

**Interfaces:**
- Consumes: Tasks 2–7 (models, enums, `ComplianceFrameworkService`/`ComplianceRequirementService`).
- Produces (relied on by Task 9):
  - Repository overview queries (all tenant-scoped): `count_active_frameworks(db, tenant_id) -> int` (`status = active`); `count_active_versions(db, tenant_id) -> int` (`status = active`); `requirement_applicability_distribution(db, tenant_id) -> dict[str, int]` (GROUP BY applicability over requirements joined to **active** versions — Ruling 11).
  - `ComplianceFrameworkService.get_overview() -> ComplianceOverviewResponse`: `active_frameworks`, `active_framework_versions` from the counts; `total_requirements` = sum of distribution values; `applicable_requirements` / `under_review_requirements` / `not_applicable_requirements` = distribution keys (`applicable`/`under_review`/`not_applicable`), defaulting 0 — exactly the six §35 metrics, no percentages (the UI derives those).
  - `seed.py`: constants `AI_GOVERNANCE_FRAMEWORK_NAME = "AI Governance Framework"`, `AI_GOVERNANCE_FRAMEWORK_CODE = "AI-GOV"`; `seed_compliance_framework(db: Session, tenant_id: UUID) -> int` — returns 0 when `(tenant_id, code="AI-GOV")` exists else inserts: framework (`framework_type=internal`, `status=active`, `publisher="Auditra (synthetic)"`, description noting synthetic data), version `"1.0"` (`status=active`, `release_date`/`effective_date` `date(2026, 1, 1)`), requirements `("AI-GOV-01", "AI Governance Policy", HIGH, applicable)`, `("AI-GOV-02", "AI Risk Assessment", HIGH, applicable)`, `("AI-GOV-03", "AI System Inventory", MEDIUM, under_review)` — all `status=active`, requirement_text is short **synthetic** text (no copyrighted standard content, spec §37), `flush`, returns 1. Idempotency backed by `uq_compliance_frameworks_tenant_code` / `uq_compliance_framework_versions_framework_version` / `uq_compliance_requirements_version_code`.
  - `app/seed.py` `__main__` gains `seed_compliance_framework(db, settings.default_tenant_id)` after the RF-03 line, with a comment mirroring the RF-01..RF-03 ones (idempotent). **conftest is not modified** (Ruling 13).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_overview_service.py` (fixtures: build known state — tenant A: framework F1 active with active version V1 (3 requirements: 2 applicable, 1 under_review) + retired version V2 (2 requirements, one `not_applicable`), framework F2 draft with draft version (1 requirement); `other_tenant`: its own framework + active version + 1 applicable requirement):
- `test_overview_counts_active_frameworks_and_versions` (F1 active + F2 draft → `active_frameworks` 1; V1 active + V2 retired + draft → `active_framework_versions` 1).
- `test_overview_requirement_metrics_scope_to_active_versions` (`total_requirements` 3 (V2's 2 excluded — Ruling 11), `applicable_requirements` 2, `under_review_requirements` 1, `not_applicable_requirements` 0).
- `test_overview_excludes_other_tenant` (tenant A's numbers unchanged by tenant B's rows).
- `test_overview_empty_tenant_is_all_zeroes` (fresh tenant → every field 0, no division anywhere).

`tests/integration/test_compliance_seed.py`:
- `test_seed_creates_synthetic_framework` (returns 1; framework code `AI-GOV` status `active` type `internal`; version `"1.0"` active; requirements exactly `AI-GOV-01/02/03` with the pinned titles, all `active`, applicability `applicable/applicable/under_review`, priorities `high/high/medium`).
- `test_seed_is_idempotent` (second call returns 0; row counts unchanged: 1 framework, 1 version, 3 requirements).
- `test_seed_is_per_tenant` (other tenant seeds independently → returns 1; each tenant has its own `AI-GOV`).

- [ ] **Step 2: Run and watch them fail**

Run the two new files → ERROR — `get_overview` / `seed_compliance_framework` not found (feature missing, not typo).

- [ ] **Step 3: Implement**

Overview repository queries + `get_overview` + `seed.py` + `app/seed.py` wiring per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the two new files → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): compliance overview metrics and synthetic seed framework (RF-05)`.

---

### Task 9: REST API layer (5 routers, 25 operations) with API tests + OpenAPI contract

**Files:**
- Create: `backend/app/modules/compliance/routes.py`
- Modify: `backend/app/main.py` (include the five routers)
- Modify: `backend/tests/api/test_models_api.py` (OpenAPI contract: 114 → 139, plus path-membership set)
- Test: `backend/tests/api/test_compliance_api.py` (new)

**Interfaces:**
- Consumes: both services, all schemas, `get_db`, `settings.default_tenant_id`, `Request.state.request_id` (as `risk_treatment/routes.py` does), repository helpers for detail-time enrichment (Ruling 11/§34 labels).
- Produces:
  - Five routers registered in `create_app()` (before `audit_router`, mirroring existing include order): `frameworks_router = APIRouter(prefix="/api/v1/compliance/frameworks")`, `versions_router = APIRouter(prefix="/api/v1/compliance/framework-versions")`, `sections_router = APIRouter(prefix="/api/v1/compliance/sections")`, `requirements_router = APIRouter(prefix="/api/v1/compliance/requirements")`, `compliance_router = APIRouter(prefix="/api/v1/compliance")`.
  - Query-key sets + `_reject_unknown_query(..., InvalidComplianceQueryError)` + `_build_*` filter helpers (exact copies of the `risk_treatment/routes.py` pattern): `FRAMEWORK_QUERY_KEYS = {page, page_size, framework_type, status, publisher, search, sort_by, sort_order}`; `VERSION_QUERY_KEYS = {page, page_size, status, sort_by, sort_order}`; `SECTION_QUERY_KEYS = {page, page_size, parent_section_id}`; `REQUIREMENT_QUERY_KEYS = {page, page_size, section_id, status, applicability, priority, code, search, sort_by, sort_order}`.
  - Endpoints (operation → response):
    - `GET /api/v1/compliance/frameworks` → 200 `ComplianceFrameworkListResponse` (each row enriched: `current_version` + 5 counts + empty `versions` via one `framework_requirement_counts` + one `framework_versions_for` call per page).
    - `POST /api/v1/compliance/frameworks` → 201 `ComplianceFrameworkResponse` (counts 0, `versions` []).
    - `GET /api/v1/compliance/frameworks/{framework_id}` → 200 `ComplianceFrameworkResponse` **with** `versions` (summaries + per-version `requirement_count` via `version_requirement_counts`) and counts.
    - `PATCH /api/v1/compliance/frameworks/{framework_id}` → 200.
    - `POST .../activate` → 200; `POST .../archive` → 200 (no body).
    - `GET/POST /api/v1/compliance/frameworks/{framework_id}/versions` → 200 `ComplianceFrameworkVersionListResponse` / 201 `ComplianceFrameworkVersionResponse` (list rows carry `requirement_count`).
    - `GET /api/v1/compliance/framework-versions/{version_id}` → 200 `ComplianceFrameworkVersionResponse`; `PATCH` → 200; `POST .../activate` → 200; `POST .../retire` → 200.
    - `GET/POST /api/v1/compliance/framework-versions/{version_id}/sections` → 200 `ComplianceRequirementSectionListResponse` / 201 `ComplianceRequirementSectionResponse`.
    - `GET/POST /api/v1/compliance/framework-versions/{version_id}/requirements` → 200 `ComplianceRequirementListResponse` / 201 `ComplianceRequirementResponse` (list rows: no detail labels).
    - `GET /api/v1/compliance/sections/{section_id}` → 200; `PATCH` → 200; `DELETE` → **204** `Response(status_code=204)` (Ruling 7).
    - `GET /api/v1/compliance/requirements/{requirement_id}` → 200 `ComplianceRequirementResponse` **with** detail labels (`framework_name`, `framework_code`, `framework_version` resolved via version→framework lookups, `section_code`/`section_name` when `section_id` set); `PATCH` → 200 (no labels required, but reuse the same builder); `POST .../activate` → 200; `POST .../retire` → 200; `POST .../applicability` → 200 (body `ComplianceRequirementApplicabilityUpdate`).
    - `GET /api/v1/compliance/overview` → 200 `ComplianceOverviewResponse`.
  - Service factories: `_service(request, db)` / `_requirement_service(request, db)` passing `settings.default_tenant_id`, `request_id=request.state.request_id`, `actor=None` (exact RF-04 shape).
  - Errors use the existing envelope: 404 `COMPLIANCE_FRAMEWORK_NOT_FOUND` / `COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND` / `COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND` / `COMPLIANCE_REQUIREMENT_NOT_FOUND`; 409 `COMPLIANCE_FRAMEWORK_DUPLICATE` / `COMPLIANCE_FRAMEWORK_STATUS_INVALID` / `COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE` / `COMPLIANCE_FRAMEWORK_VERSION_STATUS_INVALID` / `COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE` / `COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY` / `COMPLIANCE_REQUIREMENT_DUPLICATE` / `COMPLIANCE_REQUIREMENT_STATUS_INVALID`; 400 `COMPLIANCE_ERROR` / `COMPLIANCE_QUERY_INVALID` / `COMPLIANCE_REQUIREMENT_SECTION_INVALID`; 422 `VALIDATION_ERROR` for malformed bodies, blank codes/titles, inverted dates, applicability without reason, unknown query params via domain 400.
  - OpenAPI operation count: 114 + 25 = **139** (verify the delta at runtime; adjust the asserted number to the real count if the existing 114 has drifted, and record the ruling).

- [ ] **Step 1: Write the failing tests**

`tests/api/test_compliance_api.py` (fixtures: `client`, `db`; helpers: create framework/version/section/requirement via API):
- Framework: `test_create_framework_returns_201_draft` (code normalized, status `draft`, counts 0); `test_create_framework_duplicate_409_envelope` (code `COMPLIANCE_FRAMEWORK_DUPLICATE`); `test_create_framework_validation_422` (missing name; bogus `framework_type`; extra field `status`); `test_get_framework_detail_includes_versions_and_counts` (active version with 2 requirements → `current_version "1.0"`, `requirement_count` 2, `versions[0].requirement_count` 2); `test_framework_list_filters` (type/status/publisher/search; unknown query param → 400 `COMPLIANCE_QUERY_INVALID`; unknown sort → 400); `test_patch_framework_updates_name` + `test_patch_framework_rejects_status_422`; `test_framework_activate_archive_flow` (activate → `active`; archive → `archived`; activate again → 409 `COMPLIANCE_FRAMEWORK_STATUS_INVALID`); `test_framework_404_envelope` (unknown UUID → `COMPLIANCE_FRAMEWORK_NOT_FOUND`).
- Versions: `test_create_version_returns_201` + duplicate → 409 `COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE`; `test_create_version_inverted_dates_422`; `test_version_activate_retire_flow` + invalid transition → 409; `test_versions_nested_list_under_framework`.
- Sections: `test_create_section_returns_201_nested` (code normalized); `test_create_section_duplicate_409`; `test_create_section_cross_version_parent_400` (envelope `COMPLIANCE_REQUIREMENT_SECTION_INVALID`); `test_sections_list_ordered`; `test_patch_section_reparent`; `test_delete_empty_section_204` (204, then GET → 404); `test_delete_section_with_requirement_409` (envelope `COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY`).
- Requirements: `test_create_requirement_returns_201_birth_state` (status `draft`, applicability `under_review`, priority `medium`); `test_create_requirement_duplicate_409`; `test_create_requirement_cross_version_section_400`; `test_requirement_list_filters_and_search` (status/applicability/priority/code/search; default order code asc; unknown query param → 400; unknown sort → 400; page_size respected); `test_requirement_detail_includes_context_labels` (`framework_name`, `framework_version`, `section_code` populated); `test_requirement_patch_updates_title_and_priority` + `test_requirement_patch_rejects_status_422`; `test_requirement_activate_retire_flow` (retire → get still 200 with status `retired` — spec §18; patch retired → 409); `test_applicability_endpoint_requires_reason_422` (`NOT_APPLICABLE` without reason → 422 `VALIDATION_ERROR`); `test_applicability_endpoint_sets_reason_200` (reason echoed; audit event queryable via `GET /api/v1/audit/events?resource_id={id}` contains `compliance.requirement_applicability_changed`); `test_requirement_404_envelope`.
- Overview: `test_overview_returns_six_metrics` (shape assertions: the six keys, ints, ≥0; with seeded state: `active_frameworks` 1 etc.).
- Contract: `test_openapi_lists_compliance_paths` — `app.openapi()` paths contain all 16 RF-05 path keys (listed in Ruling 14) with the expected methods (`delete` on sections, `post` on all lifecycle endpoints).

Also update `tests/api/test_models_api.py::test_openapi_contract`: add the 16 path keys to the membership set (with an `# RF-05 compliance…` comment mirroring the RF-04 block) and bump `== 114` to the verified new total (expected **139**).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/api/test_compliance_api.py tests/api/test_models_api.py::test_openapi_contract -q`. Expected: FAIL with 404 NOT_FOUND (routes missing) and contract count mismatch.

- [ ] **Step 3: Implement**

`routes.py` with the five routers + shared `_service`/`_reject_unknown_query`/`_build_*` helpers + response builders (`_framework_response(framework, db, detail=False)` attaching counts/`current_version` (+`versions` when detail), `_requirement_response(..., detail=False)` attaching context labels when detail); register all five routers in `create_app()`.

- [ ] **Step 4: Run and watch them pass**

`uv run pytest tests/api/test_compliance_api.py tests/api/test_models_api.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): compliance framework, version, section, requirement and overview REST APIs (RF-05)`.

---

### Task 10: End-to-end verification (RF-05 journey), docs, push

**Files:**
- Test: `backend/tests/e2e/test_compliance_framework_acceptance.py` (new)
- Modify: `README.md` (endpoint list + RF-05 mention + status checklist)
- Modify: this plan (check off completed tasks)

**Interfaces:**
- Consumes: everything from Tasks 2–9.
- Produces: green end-to-end proof; documented endpoints; pushed branch + PR.

- [ ] **Step 1: Write the failing/verifying end-to-end test**

`tests/e2e/test_compliance_framework_acceptance.py`:
- `test_full_compliance_framework_journey` (spec §43 Step 14 / §44 DoD):
  1. via API create framework `ISO/IEC 42001`-style **synthetic** framework (`code="ISO-42001"`, type `standard`) → 201 `draft`;
  2. `POST .../activate` → `active`;
  3. create version `2023` (release/effective 2023-12-18) → `draft`; activate → `active`; create a second version `2027` (draft) — assert `current_version` stays `"2023"` (greatest effective_date, Ruling 11) and activating `2027` does **not** retire `2023` (Ruling 6 / spec §17);
  4. create section `A.5` (sort 5) and child `A.5.1` (parent A.5) under `2023`;
  5. create requirement `A.5.1` in section A.5.1, priority `high`, requirement_text "The organization shall establish an AI policy." → `draft`/`under_review`;
  6. set applicability `NOT_APPLICABLE` **without** reason → 422; with reason → 200 and reason echoed;
  7. `POST .../activate` → `active`; `POST .../retire` → `retired`; `GET` still returns it with status `retired` (spec §18);
  8. `GET` framework detail → `current_version "2023"`, `versions` has both entries with per-version counts, summary counts reflect only active-version requirements (Ruling 11);
  9. `GET` requirements list: `search`, `status`, `priority` filters work; default order code asc; pagination fields correct;
  10. `GET /api/v1/compliance/overview` → the six metrics match the constructed state;
  11. duplicate framework code / duplicate requirement code → 409 envelopes; archive-from-draft → 409; section cycle attempt → 400;
  12. assert the audit trail in order by `sequence_no` for `resource_type="compliance_framework"` then `compliance_framework_version` / `compliance_requirement_section` / `compliance_requirement`: `compliance.framework_created`, `compliance.framework_activated`, `compliance.framework_version_created`, `compliance.framework_version_activated`, `compliance.requirement_section_created`, `compliance.requirement_created`, `compliance.requirement_applicability_changed`, `compliance.requirement_activated`, `compliance.requirement_retired` (query `GET /api/v1/audit/events?resource_id=...`);
  13. run `seed_compliance_framework` twice in the journey context → 1 then 0, and assert the seed's `AI-GOV` framework is visible in the register without disturbing counts of the journey framework.
- `test_cross_tenant_compliance_isolation` — tenant B's framework, version, section and requirement are 404 from tenant A on get/patch/activate/archive/retire/delete/applicability; tenant A cannot create a version under tenant B's framework (404), a section under tenant B's version (404), or a requirement under tenant B's version (404); tenant A cannot reference tenant B's section in a create (400 `COMPLIANCE_REQUIREMENT_SECTION_INVALID`) — spec §28/§38 security matrix for every major entity.
- `test_requirement_retirement_preserves_history` — two requirements, retire one, delete-section attempt on its section → 409 (requirement rows persist), list still returns the retired row, counts move but total never drops silently (spec §18/§40).

- [ ] **Step 2: Run it**

`uv run pytest tests/e2e/test_compliance_framework_acceptance.py -q` → PASS. If RED: debug with systematic-debugging before proceeding.

- [ ] **Step 3: Full acceptance sweep**

- `uv run pytest -q` → entire suite green (no RF-01–RF-04 / Asset Discovery regression).
- `uv run ruff check .` → clean; `uv run ruff format --check .` on touched files.
- `uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head` → migration `0019` reversible (or assert via the Task 2 migration test if no dev DB).
- `uv run python -m app.seed` twice → idempotent (exactly 1 `AI-GOV` framework, 1 version, 3 requirements after each run).
- Verify OpenAPI: all 16 RF-05 paths appear in `app.openapi()` paths and the operation count is 139.

- [ ] **Step 4: Update README**

Add compliance endpoints to the README endpoint list (`/api/v1/compliance/frameworks` + `/{id}`/`activate`/`archive`/`versions`, `/api/v1/compliance/framework-versions/{id}` + `activate`/`retire`/`sections`/`requirements`, `/api/v1/compliance/sections/{id}`, `/api/v1/compliance/requirements/{id}` + `activate`/`retire`/`applicability`, `/api/v1/compliance/overview`), a one-line RF-05 mention (framework → version → requirement catalog with applicability and audit trail), and tick `[x] RF-05 Compliance Framework & Requirements` in the status checklist.

- [ ] **Step 5: Commit, push, open PR**

Commit `feat(compliance): implement framework and requirements management` (spec §48's recommended boundary — no RF-06 work). Check off tasks in this plan file (`docs: check off RF-05 plan tasks`). Push `feature/rf05-compliance-frameworks` to `origin`. Open a PR against `main` with a summary of RF-05 scope + rulings. Expected: PR created; local suite green.

---

## Definition of Done (spec §44 acceptance mapping)

- Create/view/edit frameworks; duplicate codes rejected; lifecycle enforced (Tasks 4, 9; DoD 1–2).
- Create versions; activate/retire; date rules; per-version uniqueness (Tasks 5, 9; DoD 3–4).
- Hierarchical sections with same-version parents, cycle protection, guarded deletion (Task 6; DoD 5).
- Create requirements, organize under sections (or direct-to-version), search/filter, priority (Tasks 7, 9; DoD 6–9).
- Applicability set via dedicated endpoint; `NOT_APPLICABLE` requires a reason at schema and DB level (Tasks 2, 3, 7, 9; DoD 10–11).
- Retire without destroying history; retired rows stay queryable (Task 7, 10; DoD 12).
- Framework/version/requirement details with context labels; counts and applicability summaries (Tasks 4, 5, 8, 9; DoD 13–14).
- Audit history: 16 events asserted; existing audit endpoint serves per-resource history (Tasks 4–7, 10; DoD 15).
- Tenant isolation on every entity and mutation; cross-tenant 404/400 matrix (Tasks 4–7, 9, 10; DoD 16–17).
- Permission checks deferred with the auth system — tenant isolation + validation enforced regardless (Ruling 3; DoD 18).
- Backend/API/security tests pass; full regression suite green (every task's Step 4 + Task 10 sweep; DoD 19–20).
