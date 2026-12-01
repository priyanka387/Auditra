# RF-06 Control Management & Requirement Mapping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver Risk & Compliance subfeature RF-06 — the control library: control categories, controls (code/name/objective/description, type, implementation type, frequency, owner, scope, category, draft→active→inactive→retired lifecycle), many-to-many control↔requirement mappings (PRIMARY/SUPPORTING, FULL/PARTIAL, rationale), requirement/control coverage queries, unmapped-requirement identification, an RF-06 dashboard metric block, and a complete audit trail — establishing **Requirement → Control Definition → Control Mapping** as the bridge RF-07 evidence collection will build on.

**Architecture:** RF-06 extends the existing flat module `app/modules/compliance/` (no new module): six enums + `CONTROL_TRANSITIONS` in `enums.py`, nine errors under the existing `ComplianceError` base, three new models (`compliance_control_categories`, `compliance_controls`, `compliance_control_requirement_mappings`), migration `0020` off head `0019`, module-level repository functions in `repository.py`, two new service classes in `service.py` — `ComplianceControlService` (controls + categories, spec §23) and `ComplianceControlMappingService` (mappings + coverage, spec §24/§25) — and three new routers in `routes.py` (`controls`, `control-categories`, `control-mappings`) plus one endpoint each on the existing `requirements` and `compliance` routers (19 new operations, 11 new path keys, OpenAPI 139 → 158). Requirement/framework/overview responses gain additive coverage fields (spec §25/§26/§37); RF-05 services stay untouched (overview numbers are merged at the route layer).

**Tech Stack:** FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL, Pydantic v2, pytest, ruff (line-length 100).

**Spec:** The RF-06 spec supplied by the user (sections 1–56), committed verbatim as `docs/private/rf-06-control-management-and-requirement-mapping.md`, is the binding spec; it argues from `docs/private/risk-and-compliance-management.md` — "Subfeature 6 — Control Management & Requirement Mapping" (line 589), §5 core data model (`Requirement N ↔ N Control`), §6 relationships, §7 API structure, §9 audit trail, §17 (RF-06 name). This file restructures that spec into TDD tasks.

## Rulings applied (decided in-session, binding for all tasks)

1. **Backend-only.** The repo has no frontend (RF-01–RF-05 Ruling 1; verified: no `package.json` anywhere). Spec §33–§36 (requirement detail page, control detail page, control library, coverage view), §37's dashboard UI, §48 (frontend tests) and §50 Steps 15–19 are deferred until a frontend exists; their data requirements are satisfied at the API level: requirement list/detail carry mapped/primary/supporting/full/partial counts + coverage rollup (§25/§33), framework detail carries mapped/unmapped counts (§26), `GET /api/v1/compliance/controls` carries `mapped_requirements` + framework filter (§35), `GET /api/v1/compliance/requirement-coverage` is the coverage view (§36), and the overview carries the six §37 metrics. Cost if wrong: UI is built later against these endpoints.
2. **`tenant_id`, not `organization_id`.** Auditra's tenancy column is `tenant_id` (UUID); services take `tenant_id` in the constructor; routes use `settings.default_tenant_id` (RF-01–RF-05 rulings). Client-supplied tenant/organization ids are never accepted (`extra="forbid"`).
3. **No roles/permissions exist → authorization = tenant isolation + validation.** Spec §39's permission strings are deferred with the auth system, exactly as RF-01–RF-05 shipped (spec §39 itself says "reuse the existing permission system" — there is none yet). What is enforced regardless: tenant-scoped lookups on every read *and* mutation (unknown and cross-tenant ids are indistinguishable 404s), all lifecycle/mapping/category rules, and a mandatory audit event on every mutation. Cost if wrong: role gating when auth lands; same exposure RF-01–RF-05 already carry. Spec §41's "owner must belong to organization" is likewise impossible without an identity model and defers with it.
4. **Owner is free text `owner: str | None` (String 255), not `owner_id`.** Spec §12: "follow that existing pattern rather than inventing another owner system" — Auditra's pattern is free-text owner strings on `risks`, `risk_treatments`, `risk_treatment_actions` (RF-01/RF-04: "owner — free text, Auditra has no identity model yet"), and spec §29's example value `"user-123"` is a string. No FK, no org-validation possible (see Ruling 3). Index `(tenant_id, owner)` mirrors `ix_risks_tenant_owner`. Filter param is `owner` (spec §32 says `owner_id`; renamed to match the stored column, as RF-04 did).
5. **Code normalization: trim + UPPERCASE** for control and category codes (spec §5/§13 examples `AI-CTRL-001`, all uppercase); blank after strip → 422. Uniqueness exact-match on the normalized value: categories and controls `(tenant_id, code)` — DB unique constraints, duplicates race-safe 409 `*_DUPLICATE` (pre-check + IntegrityError fallback, RF-05 pattern). Mapping uniqueness is `(tenant_id, control_id, requirement_id)` (spec §18/§21).
6. **Control lifecycle is strict and reachable only through dedicated endpoints; PATCH never carries `status`.** `CONTROL_TRANSITIONS` in `enums.py` (spec §8/§41): `draft → {active}`, `active → {inactive, retired}`, `inactive → {active, retired}`, `retired → ∅`. `RETIRED → ACTIVE` is rejected (spec §41 explicit); `draft → inactive/retired` rejected (not listed transitions); no self-loops (`inactive → inactive` etc. → 409). Invalid transition → 409 `COMPLIANCE_CONTROL_STATUS_INVALID`. Retired controls stay readable and keep their mappings (spec §43) and are never deleted (no DELETE endpoint for controls at all, spec §28/§43).
7. **Field naming follows spec §10/§29 over §4 where they collide:** `scope_description` (Text, nullable) not `scope`; `owner` not `owner_id` (Ruling 4). `category_id` (nullable FK) is added to the control model — §4 omits it but §13 ("controls may optionally belong to one category") and §22 (indexes `category_id`) require it. Categories carry no `created_by` (§13 field list omits it, as RF-05 sections did).
8. **Defaults on control create (spec §41 requires only `code`, `name`, `objective`):** `control_type` defaults `preventive`, `implementation_type` defaults `manual`, `frequency` defaults `None` (nullable — cadence unknown until specified; DB check `frequency IS NULL OR frequency IN (7 values)`), `owner`/`scope_description`/`category_id`/`description` default `None`. `status` is always born `draft` (never in the payload, `extra="forbid"`).
9. **Nullable control-update fields use `model_fields_set` semantics** (explicit `null` clears: `description`, `frequency`, `owner`, `scope_description`, `category_id`); non-nullable fields (`name`, `code`, `objective`, enums) use RF-04's non-None-applied rule. Mirrors RF-05's clearable-`section_id`/clearable-dates precedent.
10. **Category deletion: 409 when any control references the category** — `ComplianceControlCategoryNotEmptyError` (`COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY`), no cascade, no reassign (spec §44). Categories have no status field (§13) so the spec's "deactivate the category" alternative has no home; deletion otherwise succeeds with audit `compliance.control_category_deleted` and 204 (repo convention). No DELETE endpoint exists for controls or mappings' parents — mappings alone are deletable (spec §28/§45).
11. **Mapping create validation (spec §42):** control lookup tenant-scoped → 404 `COMPLIANCE_CONTROL_NOT_FOUND`; requirement lookup tenant-scoped → 404 `COMPLIANCE_REQUIREMENT_NOT_FOUND` (single-scope body reference → 404, indistinguishable unknown/cross-tenant; unlike RF-05's `section_id` there is no second scoping dimension that would make 400 meaningful); retired requirement → 409 `COMPLIANCE_REQUIREMENT_STATUS_INVALID` (spec §42.4, reusing RF-05's error); retired control → 409 `COMPLIANCE_CONTROL_STATUS_INVALID` (new mappings to retired controls are rejected — §43 only preserves *existing* mappings; draft/inactive controls are mappable so the §49 create→map→activate order works); duplicate pair → 409 `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE`; `mapping_type`/`coverage` invalid → 422 at schema. Cross-tenant mapping is therefore structurally impossible (both legs are tenant-scoped before insert).
12. **Requirement-level coverage rollup (derived at read time, never persisted — spec §25):** values `unmapped | partial | full`. Rule: `total == 0 → unmapped`; `primary ≥ 1 AND partial-mappings == 0 → full`; otherwise `partial` (a requirement needs at least one PRIMARY control and no PARTIAL mapping to count as fully covered — conservative; supporting-only or any-partial → `partial`). Spec §25's example (1 primary + 2 supporting → PARTIAL) is consistent with at least one partial mapping among them; the spec never pins a rollup formula, so the conservative reading is recorded here. Cost if wrong: coverage understated when a full primary coexists with a partial supporting — RF-07 recalculates against evidence anyway.
13. **"Unmapped" means zero mapping rows** (spec §26's prose: "No control has yet been mapped to the requirement"), so `Mapped + Unmapped == Total Requirements` always holds. Cost if wrong: a requirement mapped only to *retired* controls counts as mapped (its mappings are historical records per §43); RF-07 can refine with control status when evidence lands.
14. **Count scopes:** framework detail's `mapped_requirement_count`/`unmapped_requirement_count` and the overview's requirement-side metrics (`total_requirements` already exists) scope to requirements under **active versions** — identical to RF-05 Ruling 11 so `mapped + unmapped == total_requirements` holds on every surface. Controls-side overview metrics are plain tenant counts. The coverage view lists requirements under active versions by default, but an explicit `framework_version_id` filter scopes to that version regardless of status (you asked for it; matches RF-05's per-version lists showing all statuses). Cost if wrong: draft-version requirements are invisible in the view without an explicit version filter — consistent with how every other framework-level number behaves.
15. **Overview endpoint extended in place:** `GET /api/v1/compliance/overview`'s handler calls RF-05's `ComplianceFrameworkService.get_overview()` (untouched) plus the new `ComplianceControlMappingService.get_coverage_metrics()` and merges both into an extended `ComplianceOverviewResponse` gaining `total_controls`, `active_controls`, `mapped_requirements`, `unmapped_requirements`, `partially_covered_requirements`, `controls_without_mappings` (all `int = 0`). Additive defaults keep RF-05's six-metric tests green. Never labeled a compliance score (spec §37).
16. **Requirement detail does not embed the controls list.** RF-05's requirement response gains the six §25 fields (`mapped_control_count`, `primary_control_count`, `supporting_control_count`, `full_coverage_count`, `partial_coverage_count`, `coverage`) computed per page/detail by one GROUP BY; the rows themselves come from `GET /api/v1/compliance/requirements/{requirement_id}/controls` (spec §28 already provides it). Framework detail gains the two §26 counts (detail only — the framework *list* stays light). Control response gains `category_code`/`category_name` labels and, on detail, the four §27 summary fields (`mapped_requirements`, `primary_mappings`, `supporting_mappings`, `frameworks_covered`); the control *list* carries `mapped_requirements` + category labels only (§35's columns).
17. **Mapping list filters (spec §32):** control-centric `GET /controls/{id}/requirements` supports `framework_id`, `framework_version_id`, `mapping_type`, `coverage`; requirement-centric `GET /requirements/{id}/controls` supports `mapping_type`, `coverage` only (a requirement belongs to exactly one framework version, so framework filters are meaningless there). Both paginate (`items/page/page_size/total/total_pages`) and sort by `created_at` desc (whitelist `{created_at, updated_at}`). The coverage view supports `framework_id`, `framework_version_id`, `coverage ∈ {unmapped, partial, full}`; sort whitelist `{code, created_at}` default `code` asc. The control list supports §32's filters (`category_id`, `status`, `control_type`, `implementation_type`, `owner`, `frequency`, `search` over code/name/objective/description) plus §35's `framework_id` (EXISTS over mappings → requirements → versions).
18. **Audit events: the 11 spec §40 events, added to `AuditEventType` in Task 2.** Members: `COMPLIANCE_CONTROL_CREATED/UPDATED/ACTIVATED/DEACTIVATED/RETIRED`, `COMPLIANCE_CONTROL_CATEGORY_CREATED/UPDATED/DELETED`, `COMPLIANCE_CONTROL_REQUIREMENT_MAPPED/MAPPING_UPDATED/UNMAPPED` (values `compliance.control_created`, … — all satisfy `EVENT_TYPE_PATTERN`). `resource_type` values: `compliance_control`, `compliance_control_category`, `compliance_control_requirement_mapping`. Mapping events carry `resource_id = str(mapping.id)` with `metadata = {"control_id", "requirement_id", "mapping_type", "coverage"}` (spec §40's required context) — parent ids ride in metadata exactly as RF-05 put `framework_id` on version events. Control created/updated events carry `metadata = {"category_id": …}` when set. A PATCH emits the aggregate `..._updated` with `changed_fields` (RF-04/RF-05 granularity); lifecycle endpoints emit only their dedicated event; `DELETE mapping` stages `compliance.control_requirement_unmapped` (with `before_state`) *before* the row is removed (spec §45 — never a silent delete). §34's audit history is served by the existing `GET /api/v1/audit/events?resource_id=…` — no new audit surface.
19. **No seed.** The spec never requests RF-06 seed data (unlike RF-05 §37); `app/seed.py` and conftest's `client` fixture stay untouched. E2E tests build their own state through the API (spec §49).
20. **Module & naming:** all new code extends the existing layer files of `app/modules/compliance/` (repo convention — one flat file per layer; `service.py` gains two classes, `routes.py` gains three routers). Tables `compliance_control_categories`, `compliance_controls`, `compliance_control_requirement_mappings`; enums entity-prefixed per repo convention over spec §50's bare names (Ruling 17 of RF-05): `ComplianceControlType`, `ComplianceControlImplementationType`, `ComplianceControlStatus`, `ComplianceControlFrequency`, `ComplianceControlMappingType`, `ComplianceControlMappingCoverage` with **lowercase stored values** (`"preventive"`, `"ad_hoc"`, …). Migration revision `"0020"`, `down_revision="0019"`, file `0020_control_management.py`, docstring header `"""control management and requirement mapping (RF-06)"""`. Constraint names: `uq_compliance_control_categories_tenant_code`, `uq_compliance_controls_tenant_code`, `uq_compliance_control_requirement_mappings_tenant_ctrl_req` (full table-aligned name would exceed Postgres's 63-char identifier limit), `ck_compliance_controls_type/_implementation/_status/_frequency`, `ck_compliance_control_requirement_mappings_mapping_type/_coverage`.
21. **API shape (spec §28):** three new routers + two added endpoints, 19 operations, 11 path keys:
    - `controls_router` prefix `/api/v1/compliance/controls` — `GET ""` (list), `POST ""` (201), `GET/PATCH "/{control_id}"`, `POST "/{control_id}/activate"`, `POST "/{control_id}/deactivate"`, `POST "/{control_id}/retire"`, `GET/POST "/{control_id}/requirements"` (9).
    - `control_categories_router` prefix `/api/v1/compliance/control-categories` — `GET ""`, `POST ""` (201), `GET/PATCH "/{category_id}"`, `DELETE "/{category_id}"` → **204** (5).
    - `control_mappings_router` prefix `/api/v1/compliance/control-mappings` — `GET/PATCH/DELETE "/{mapping_id}"` (DELETE → 204) (3).
    - `requirements_router` gains `GET "/{requirement_id}/controls"` (1) — no shadowing (existing routes are `/{requirement_id}` and subpaths).
    - `compliance_router` gains `GET "/requirement-coverage"` (1) — literal path on the router that has no `/{id}` (RF-05 Ruling 14 pattern).
    Unknown query params → 400 `COMPLIANCE_QUERY_INVALID` (`_reject_unknown_query` per router key set); unknown `sort_by` → same 400 (repository sort whitelist). OpenAPI operation count 139 → **158** (verify at runtime; adjust to the real count and record the ruling if it drifted).
22. **Scope fence (spec §2/§52):** RF-06 builds no evidence, no control testing, no compliance assessment, no findings, no remediation, no monitoring, no scheduling engine (§9), no polymorphic scope engine (§10), no LLM/AI-assisted mapping (§53), no compliance scoring (§25/§37), no roles/permissions, no frontend, no Redis/queues/workers. Schemas are `extra="forbid"` so out-of-scope fields cannot sneak in. RF-01–RF-05 behavior is never changed — only additive response fields and two added endpoints on existing routers.

## Global Constraints

- Every control/category/mapping/coverage query is tenant-scoped: `tenant_id == settings.default_tenant_id` at the API layer, explicit `tenant_id` parameter in repository/service (spec §38). Unknown and cross-tenant ids are indistinguishable 404s; cross-scope payload references are indistinguishable 400s (category) or 404s (requirement, Ruling 11).
- Uniqueness (category code, control code, mapping triple) is DB-enforced (spec §21), not merely application-checked.
- Lifecycle, category-deletion and mapping rules are enforced in the service layer with dedicated errors; every mutation stages exactly one audit event before its single commit (spec §40/§45).
- Out of scope (never build): evidence, control testing, compliance assessment, findings, remediation, monitoring/reporting (RF-07–RF-09), scheduling (§9), scope engine (§10), AI-assisted mapping (§53), compliance scores (§25/§37), roles/permissions, frontend, Redis/queues/workers.
- RF-01–RF-05 modules' behavior is untouched: compliance module edits are additive (new enums/errors/models/repository blocks/service classes/routers + additive response fields + two endpoints on existing routers); existing tests must stay green.
- Migration `0020` must be reversible (upgrade + downgrade + upgrade) and carry FKs, check constraints, unique constraints, and the indexes listed in Task 2; existing migrations are never modified.
- The entire existing test suite must stay green after every task; OpenAPI contract count bumped exactly once (Task 8).
- `uv run ruff check .` clean; format only files this plan touches.
- Commit on branch `feature/rf06-control-management` (from `main` HEAD `9447113`); push to `origin` only after Task 9 passes; open a PR (RF-01–RF-05 precedent; user instructed "push the code to github once the implementation is completed").
- Final commit message exactly `feat(compliance): implement control management and requirement mapping` (spec §56) — no RF-07 work in it.

## Review Focus

1. **Uniqueness + code normalization (spec §5/§18/§21, Rulings 5)** — `" ai-ctrl-001 "` stored as `AI-CTRL-001`; duplicate control/category code → 409 (case-insensitive via normalization); duplicate `(control, requirement)` pair → 409 `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE` while the same control→different requirement and different control→same requirement both succeed (N:N, spec §14). Pinned by Tasks 2 (constraints), 4/5/6 (duplicate tests), 8 (API 409s).
2. **Lifecycle state machines (spec §8/§41, Ruling 6)** — `draft→active→inactive→active` and `active/inactive→retired` succeed with audit events; `retired→active`, `draft→inactive`, `draft→retired`, `inactive→inactive` all → 409 with status unchanged; PATCH payloads carrying `status` → 422 (`extra="forbid"`); retired controls remain readable with their mappings (spec §43). Pinned by Tasks 3, 5, 8, 9.
3. **Tenant isolation (spec §38/§47, Rulings 2/3/11)** — tenant B's control, category and mapping are unreachable (404) from tenant A on **every** read and mutation; tenant A cannot map its control to tenant B's requirement (404) or create a control under tenant B's category (400); unknown vs cross-tenant answers are byte-identical. Pinned by Tasks 4, 5, 6, 8, 9.
4. **Coverage rollup + unmapped semantics (Rulings 12/13/14)** — zero mappings → `unmapped`; primary+full-only → `full`; supporting-only or any partial → `partial`; framework counts satisfy `mapped + unmapped == total` within active-version scope; overview metrics exclude other tenants and zero out on an empty tenant; coverage-view pagination stays correct with the `coverage` filter applied to the grouped derivation (not post-hoc in Python). Pinned by Tasks 7, 8, 9.
5. **Deletion guards + auditable unmapping (spec §44/§45, Rulings 10/18)** — category delete with a referencing control → 409 and row persists; empty category → 204 + `compliance.control_category_deleted`; `DELETE mapping` → 204 **and** `compliance.control_requirement_unmapped` exists with the mapping's `before_state` + required metadata (control_id, requirement_id, mapping_type, coverage). Pinned by Tasks 4, 6, 8, 9.
6. **Migration & contract integrity (Ruling 20/21)** — `0020` upgrade→downgrade→upgrade restores exactly the three tables with their constraints; conftest TRUNCATE includes all three (no cross-test leakage); OpenAPI lands on exactly 158 operations with all 11 new path keys present. Pinned by Tasks 2, 8, 9.
7. **Mapping validation matrix (spec §42, Ruling 11)** — retired requirement → 409 `COMPLIANCE_REQUIREMENT_STATUS_INVALID`; retired control → 409 `COMPLIANCE_CONTROL_STATUS_INVALID`; draft control mappable (§49 order); bogus `mapping_type`/`coverage` → 422. Pinned by Tasks 6, 8.

---

### Task 1: Architecture inspection, spec + plan commit, green baseline

**Files:**
- Create: `docs/private/rf-06-control-management-and-requirement-mapping.md` (the user's spec, committed verbatim)
- Create: `docs/superpowers/plans/2026-12-02-rf06-control-management.md` (this file)
- No production code changes.

**Interfaces:**
- Consumes: repo conventions (documented in this plan's Rulings; inspected from `compliance/`, `risk_treatment/`, `risk/`, `audit/`, `app/main.py`, `tests/conftest.py`, `alembic/versions/0019_compliance_frameworks.py`).
- Produces: committed spec + plan; verified baseline; initialized ledger.

- [ ] **Step 1: Verify workspace state**

Run `git status`, `git branch --show-current`. Expected: clean tree on `main` at `9447113`. Create and switch to `feature/rf06-control-management` from `main` HEAD.

- [ ] **Step 2: Install dependencies**

Run `uv sync` (with `UV_LINK_MODE=copy`) from `backend/`. Expected: exits 0.

- [ ] **Step 3: Run the baseline suite**

Run `uv run pytest -q` from `backend/`. Expected: all existing tests pass (PostgreSQL reachable on localhost:5433; start `docker compose up -d` if it is not). If failures pre-exist, stop and report.

- [ ] **Step 4: Commit spec + plan**

Commit both files as `docs(compliance): RF-06 control management spec and plan`. Expected: clean `git status` except future work.

- [ ] **Step 5: Initialize ledger**

Run `sdd-workspace` for this plan (via Git Bash — `C:\Program Files\Git\bin\bash.exe`); create `progress.md` with first line `# SDD ledger — plan: docs/superpowers/plans/2026-12-02-rf06-control-management.md`; write the pre-flight shared-interface rows (Task 2 enums/errors/models/audit-events → Tasks 3–8; Task 3 schemas → Tasks 4–8; Task 4 category service → Tasks 5, 8; Task 5 control service → Tasks 6, 7, 8; Task 6 mapping service → Tasks 7, 8; Task 7 coverage → Task 8; Task 8 bumps the OpenAPI count once → Task 9 must not; no seed task — spec silent, conftest untouched) and the baseline test count.

---

### Task 2: Domain foundation (enums, errors, audit events, models, migration 0020, conftest)

**Files:**
- Modify: `backend/app/modules/compliance/enums.py` (six enums + `CONTROL_TRANSITIONS`)
- Modify: `backend/app/modules/compliance/errors.py` (nine errors)
- Modify: `backend/app/modules/compliance/models.py` (three models)
- Modify: `backend/app/modules/audit/enums.py` (append the 11 `compliance.control_*` members, Ruling 18)
- Create: `backend/alembic/versions/0020_control_management.py`
- Modify: `backend/tests/conftest.py` (TRUNCATE list: add `compliance_control_requirement_mappings, compliance_controls, compliance_control_categories` at the front)
- Test: `backend/tests/unit/test_compliance_control_models.py` (new)
- Test: `backend/tests/integration/test_migration.py` (extend)

**Interfaces:**
- Consumes: `app.core.db.Base`; `DomainError` from `app.modules.model_inventory.domain.errors`; `EVENT_TYPE_PATTERN` from `app.modules.audit.enums`; `compliance_requirements.id` (migration 0019) for mapping FKs.
- Produces (relied on by later tasks):
  - `ComplianceControlType(StrEnum)`: `PREVENTIVE = "preventive"`, `DETECTIVE = "detective"`, `CORRECTIVE = "corrective"` (spec §6).
  - `ComplianceControlImplementationType(StrEnum)`: `MANUAL = "manual"`, `AUTOMATED = "automated"`, `HYBRID = "hybrid"` (spec §7).
  - `ComplianceControlStatus(StrEnum)`: `DRAFT = "draft"`, `ACTIVE = "active"`, `INACTIVE = "inactive"`, `RETIRED = "retired"` (spec §8).
  - `ComplianceControlFrequency(StrEnum)`: `CONTINUOUS = "continuous"`, `DAILY = "daily"`, `WEEKLY = "weekly"`, `MONTHLY = "monthly"`, `QUARTERLY = "quarterly"`, `ANNUALLY = "annually"`, `AD_HOC = "ad_hoc"` (spec §9).
  - `ComplianceControlMappingType(StrEnum)`: `PRIMARY = "primary"`, `SUPPORTING = "supporting"` (spec §15).
  - `ComplianceControlMappingCoverage(StrEnum)`: `FULL = "full"`, `PARTIAL = "partial"` (spec §16).
  - `CONTROL_TRANSITIONS: dict[str, frozenset[str]]` = `draft → {active}`, `active → {inactive, retired}`, `inactive → {active, retired}`, `retired → ∅` (Ruling 6).
  - Errors (all subclass `ComplianceError`): `ComplianceControlNotFoundError` (COMPLIANCE_CONTROL_NOT_FOUND, 404), `DuplicateComplianceControlError` (COMPLIANCE_CONTROL_DUPLICATE, 409), `InvalidComplianceControlStatusError` (COMPLIANCE_CONTROL_STATUS_INVALID, 409), `ComplianceControlCategoryNotFoundError` (COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND, 404), `DuplicateComplianceControlCategoryError` (COMPLIANCE_CONTROL_CATEGORY_DUPLICATE, 409), `ComplianceControlCategoryNotEmptyError` (COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY, 409), `InvalidComplianceControlCategoryError` (COMPLIANCE_CONTROL_CATEGORY_INVALID, 400 — payload category ref wrong tenant/nonexistent), `ComplianceControlRequirementMappingNotFoundError` (COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND, 404), `DuplicateComplianceControlRequirementMappingError` (COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE, 409).
  - `AuditEventType` gains 11 members (Ruling 18): `COMPLIANCE_CONTROL_CREATED = "compliance.control_created"`, `COMPLIANCE_CONTROL_UPDATED = "compliance.control_updated"`, `COMPLIANCE_CONTROL_ACTIVATED = "compliance.control_activated"`, `COMPLIANCE_CONTROL_DEACTIVATED = "compliance.control_deactivated"`, `COMPLIANCE_CONTROL_RETIRED = "compliance.control_retired"`, `COMPLIANCE_CONTROL_CATEGORY_CREATED = "compliance.control_category_created"`, `COMPLIANCE_CONTROL_CATEGORY_UPDATED = "compliance.control_category_updated"`, `COMPLIANCE_CONTROL_CATEGORY_DELETED = "compliance.control_category_deleted"`, `COMPLIANCE_CONTROL_REQUIREMENT_MAPPED = "compliance.control_requirement_mapped"`, `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_UPDATED = "compliance.control_requirement_mapping_updated"`, `COMPLIANCE_CONTROL_REQUIREMENT_UNMAPPED = "compliance.control_requirement_unmapped"`.
  - `models.ComplianceControlCategory` — table `compliance_control_categories`: `id`, `tenant_id`, `code` (String 64), `name` (String 255), `description` (Text, nullable), `created_at`, `updated_at` (**no `created_by`** — spec §13). Constraints: unique `uq_compliance_control_categories_tenant_code` UNIQUE (tenant_id, code); indexes `ix_compliance_control_categories_tenant` (tenant_id).
  - `models.ComplianceControl` — table `compliance_controls`: `id`, `tenant_id`, `code` (String 64), `name` (String 255), `description` (Text, nullable), `objective` (Text, NOT NULL — spec §41), `control_type` (String 32, default `preventive`), `implementation_type` (String 32, default `manual`), `status` (String 32, default `draft`), `owner` (String 255, nullable — Ruling 4), `frequency` (String 32, nullable), `scope_description` (Text, nullable), `category_id` (FK `compliance_control_categories.id`, RESTRICT, nullable), `created_by` (String 255, nullable), `created_at`, `updated_at`. Constraints: checks `ck_compliance_controls_type` control_type IN ('preventive','detective','corrective'), `ck_compliance_controls_implementation` implementation_type IN ('manual','automated','hybrid'), `ck_compliance_controls_status` status IN ('draft','active','inactive','retired'), `ck_compliance_controls_frequency` `frequency IS NULL OR frequency IN ('continuous','daily','weekly','monthly','quarterly','annually','ad_hoc')`; unique `uq_compliance_controls_tenant_code` UNIQUE (tenant_id, code); indexes `ix_compliance_controls_tenant` (tenant_id), `ix_compliance_controls_tenant_status` (tenant_id, status), `ix_compliance_controls_tenant_type` (tenant_id, control_type), `ix_compliance_controls_tenant_implementation` (tenant_id, implementation_type), `ix_compliance_controls_tenant_owner` (tenant_id, owner), `ix_compliance_controls_category` (category_id).
  - `models.ComplianceControlRequirementMapping` — table `compliance_control_requirement_mappings`: `id`, `tenant_id`, `control_id` (FK `compliance_controls.id`, RESTRICT), `requirement_id` (FK `compliance_requirements.id`, RESTRICT), `mapping_type` (String 32, default `primary`), `coverage` (String 32, default `full`), `rationale` (Text, nullable), `created_by` (String 255, nullable), `created_at`, `updated_at`. Constraints: checks `ck_compliance_control_requirement_mappings_mapping_type` mapping_type IN ('primary','supporting'), `ck_compliance_control_requirement_mappings_coverage` coverage IN ('full','partial'); unique `uq_compliance_control_requirement_mappings_tenant_ctrl_req` UNIQUE (tenant_id, control_id, requirement_id); indexes `ix_compliance_control_requirement_mappings_tenant` (tenant_id), `ix_compliance_control_requirement_mappings_control` (control_id), `ix_compliance_control_requirement_mappings_requirement` (requirement_id), `ix_compliance_control_requirement_mappings_tenant_mapping_type` (tenant_id, mapping_type), `ix_compliance_control_requirement_mappings_tenant_coverage` (tenant_id, coverage).
  - Migration revision `"0020"`, `down_revision="0019"`, file `0020_control_management.py`, docstring header `"""control management and requirement mapping (RF-06)"""`, explicit `op.create_table` style matching `0019` (tables in parent→child order: categories, controls, mappings; `server_default=sa.text("now()")` timestamps, `server_default=sa.text("'draft'")` etc.; reversible downgrade drops indexes then tables, children first).
  - conftest TRUNCATE list includes the three new tables (front of the list, before `compliance_requirements`).

- [ ] **Step 1: Write the failing tests**

`backend/tests/unit/test_compliance_control_models.py`:
- `test_control_enums` — `ComplianceControlType` == `{preventive, detective, corrective}`; `ComplianceControlImplementationType` == `{manual, automated, hybrid}`; `ComplianceControlStatus` == `{draft, active, inactive, retired}`; `ComplianceControlFrequency` == `{continuous, daily, weekly, monthly, quarterly, annually, ad_hoc}`; `ComplianceControlMappingType` == `{primary, supporting}`; `ComplianceControlMappingCoverage` == `{full, partial}`; every stored value is lowercase.
- `test_control_transition_map` — `CONTROL_TRANSITIONS` matches Ruling 6 exactly (`retired` terminal empty; `draft` reaches only `active`; `active` reaches `{inactive, retired}`; `inactive` reaches `{active, retired}`).
- `test_control_audit_event_names_match_pattern` — the 11 new `AuditEventType` members equal the exact strings of Ruling 18 and each matches `EVENT_TYPE_PATTERN`.
- `test_compliance_control_tables_shape` — `__tablename__` values are the three spec §20 table names; required columns present (control: `objective`, `control_type`, `implementation_type`, `frequency`, `scope_description`, `category_id`, `owner` and **no** `scope`; category: **no** `created_by`; mapping: `mapping_type`, `coverage`, `rationale`, `created_by`).
- `test_compliance_control_check_and_unique_constraints` — inspect `__table__.constraints` contains the named checks with expected SQL fragments (including `frequency IS NULL OR frequency IN`); inspect `__table__.indexes` contains the three `uq_*` names with `unique=True`; every FK on the three tables declares `ondelete="RESTRICT"`.

Extend `backend/tests/integration/test_migration.py` with `test_compliance_control_tables_exist` — reflects all three tables via `sa.inspect`, asserting columns (`objective`, `scope_description`, `category_id`, `owner`, `rationale`), FKs (controls→categories, mappings→controls, mappings→requirements), and the unique constraints `uq_compliance_control_categories_tenant_code`, `uq_compliance_controls_tenant_code`, `uq_compliance_control_requirement_mappings_tenant_ctrl_req`.

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/unit/test_compliance_control_models.py tests/integration/test_migration.py -q`. Expected: FAIL/ERROR — `ImportError`/`AttributeError` (feature missing, not typo).

- [ ] **Step 3: Implement**

Append the six enums + `CONTROL_TRANSITIONS` to `enums.py`, the nine errors to `errors.py`, the three models to `models.py`; append the 11 audit members to `app/modules/audit/enums.py`; write migration `0020_control_management.py`; add the three tables to the conftest TRUNCATE list.

- [ ] **Step 4: Run and watch them pass**

Run `uv run pytest tests/unit/test_compliance_control_models.py tests/integration/test_migration.py -q`. Expected: PASS. Then run the full suite `uv run pytest -q` — expected all green (conftest rebuilds the test DB from migrations each session).

- [ ] **Step 5: Lint + commit**

`uv run ruff check .` clean; `uv run ruff format` on touched files. Commit: `feat(compliance): control domain enums, errors, models, audit events and migration 0020 (RF-06)`.

---

### Task 3: Pydantic schemas (controls, categories, mappings, coverage view, filters, overview extension)

**Files:**
- Modify: `backend/app/modules/compliance/schemas.py`
- Test: `backend/tests/unit/test_compliance_control_schemas.py` (new)

**Interfaces:**
- Consumes: enums from Task 2; existing helpers `_strip_text`, `_strip_or_none`, `_normalize_code`, `_lower_enum`, `MAX_*` constants, `_require_timezone` pattern.
- Produces (relied on by Tasks 4–8) — all `extra="forbid"` unless noted:
  - `ComplianceControlCreate`: `code` (strip+UPPERCASE, 1..64, required), `name` (strip, 1..255, required), `objective` (strip, 1..10000, required), `description` optional (max 10000, blank→None), `control_type: ComplianceControlType = PREVENTIVE`, `implementation_type: ComplianceControlImplementationType = MANUAL`, `frequency: ComplianceControlFrequency | None = None`, `owner` optional (max 255, blank→None), `scope_description` optional (max 10000, blank→None), `category_id: UUID | None = None`. No `status`, no `tenant_id` (Ruling 8).
  - `ComplianceControlUpdate`: `name`, `code`, `objective`, `description`, `control_type`, `implementation_type`, `frequency`, `owner`, `scope_description`, `category_id` all optional, same validators; never `status` (Ruling 6). Nullable fields (`description`, `frequency`, `owner`, `scope_description`, `category_id`) are `fields_set`-applied by the service (Ruling 9).
  - `ComplianceControlResponse` (`from_attributes=True`, tz-aware `created_at`/`updated_at`): `id`, `tenant_id`, `code`, `name`, `description`, `objective`, `control_type`, `implementation_type`, `status`, `owner`, `frequency`, `scope_description`, `category_id`, `created_by`, `created_at`, `updated_at`, plus `category_code: str | None = None`, `category_name: str | None = None`, `mapped_requirements: int = 0` (list+detail, §35), and detail-only `primary_mappings: int = 0`, `supporting_mappings: int = 0`, `frameworks_covered: int = 0` (§27).
  - `ComplianceControlListResponse`: `items`, `page`, `page_size`, `total`, `total_pages`.
  - `ComplianceControlFilter` (`extra="forbid"`): `page` (ge 1, default 1), `page_size` (ge 1 le 100, default 25), `category_id: UUID | None`, `status`, `control_type`, `implementation_type`, `frequency` (all optional enums), `owner` optional max 255, `framework_id: UUID | None`, `search` optional max 255, `sort_by` whitelist `created_at|updated_at|name|code` default `created_at`, `sort_order` default `desc`.
  - `ComplianceControlCategoryCreate`: `code` (strip+UPPERCASE, 1..64, required), `name` (strip, 1..255, required), `description` optional (max 10000, blank→None). No `created_by`.
  - `ComplianceControlCategoryUpdate`: `code`, `name`, `description` all optional, same validators.
  - `ComplianceControlCategoryResponse` (`from_attributes=True`, tz-aware): `id`, `tenant_id`, `code`, `name`, `description`, `control_count: int = 0` (derived, §44 UX), `created_at`, `updated_at`.
  - `ComplianceControlCategoryListResponse`: standard five-field wrapper.
  - `ComplianceControlCategoryFilter`: `page`, `page_size`, `sort_by` whitelist `created_at|updated_at|name|code` default `created_at`, `sort_order` default `desc` (no text filters — spec §28 defines none).
  - `ComplianceControlRequirementMappingCreate`: `requirement_id: UUID` required, `mapping_type: ComplianceControlMappingType = PRIMARY`, `coverage: ComplianceControlMappingCoverage = FULL`, `rationale` optional (max 10000, blank→None) (spec §30; defaults per Ruling 8's spirit — omitted fields classify as the straightforward primary/full mapping).
  - `ComplianceControlRequirementMappingUpdate`: `mapping_type`, `coverage`, `rationale` all optional — the only updatable fields (spec §18); never `control_id`/`requirement_id`.
  - `ComplianceControlRequirementMappingResponse` (`from_attributes=True`, tz-aware): `id`, `tenant_id`, `control_id`, `requirement_id`, `mapping_type`, `coverage`, `rationale`, `created_by`, `created_at`, `updated_at`, plus direction-dependent optional labels: control-centric → `requirement_code`, `requirement_title`, `requirement_status`, `framework_id`, `framework_code`, `framework_name`, `framework_version`; requirement-centric → `control_code`, `control_name`, `control_type`, `control_status`, `control_owner` (all default `None`; populated by the route builder, RF-05 label pattern).
  - `ComplianceControlRequirementMappingListResponse`: standard five-field wrapper.
  - `ComplianceControlRequirementMappingFilter` (control-centric): `page`, `page_size`, `framework_id: UUID | None`, `framework_version_id: UUID | None`, `mapping_type` optional, `coverage` optional, `sort_by` whitelist `created_at|updated_at` default `created_at`, `sort_order` default `desc`.
  - `ComplianceRequirementControlFilter` (requirement-centric): the same fields **except** the two framework fields (Ruling 17 — a requirement belongs to exactly one framework version), same defaults/whitelist.
  - `ComplianceRequirementCoverageItem` (`from_attributes=True`, tz-aware): `requirement_id`, `requirement_code`, `requirement_title`, `requirement_status`, `framework_id`, `framework_code`, `framework_name`, `framework_version`, `mapped_controls: int`, `primary_controls: int`, `supporting_controls: int`, `coverage: str` (`unmapped|partial|full` — Ruling 12).
  - `ComplianceRequirementCoverageListResponse`: standard five-field wrapper.
  - `ComplianceRequirementCoverageFilter`: `page`, `page_size`, `framework_id: UUID | None`, `framework_version_id: UUID | None`, `coverage` optional (`unmapped|partial|full` — plain `str`, validated against the three values or 400 `COMPLIANCE_QUERY_INVALID` at the route), `sort_by` whitelist `code|created_at` default `code`, `sort_order` default `asc`.
  - Additive response fields (Ruling 16): `ComplianceRequirementResponse` gains `mapped_control_count: int = 0`, `primary_control_count: int = 0`, `supporting_control_count: int = 0`, `full_coverage_count: int = 0`, `partial_coverage_count: int = 0`, `coverage: str = "unmapped"`; `ComplianceFrameworkResponse` gains `mapped_requirement_count: int = 0`, `unmapped_requirement_count: int = 0` (detail only — populated by the route); `ComplianceOverviewResponse` gains `total_controls: int = 0`, `active_controls: int = 0`, `mapped_requirements: int = 0`, `unmapped_requirements: int = 0`, `partially_covered_requirements: int = 0`, `controls_without_mappings: int = 0` (Ruling 15).

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_compliance_control_schemas.py`:
- `test_control_create_requires_code_name_objective` (each missing/blank/whitespace → `ValidationError`).
- `test_control_create_normalizes_code` (`" ai-ctrl-001 "` → `"AI-CTRL-001"`; `"gov-ctrl-002"` → `"GOV-CTRL-002"`).
- `test_control_create_rejects_extra_and_status_fields` (`status: "active"` → `ValidationError`; `tenant_id` → `ValidationError`; `owner_id` → `ValidationError` — the field is `owner`, Ruling 4).
- `test_control_create_defaults` (`control_type` `preventive`, `implementation_type` `manual`, `frequency`/`owner`/`scope_description`/`category_id`/`description` `None`).
- `test_control_create_rejects_bogus_enum_values` (`control_type: "technical"` → `ValidationError`; `frequency: "sometimes"` → `ValidationError`; uppercase `"PREVENTIVE"`/`"QUARTERLY"` valid (case-insensitive parse, stored lowercase)).
- `test_control_update_is_partial_and_rejects_status` (name-only payload valid; `status` → `ValidationError`).
- `test_control_update_permits_explicit_nulls` (`{"frequency": None}`, `{"owner": None}`, `{"category_id": None}` each valid — fields_set semantics, Ruling 9).
- `test_category_create_requires_code_and_name` + `test_category_create_normalizes_code` (`" ai-gov "` → `"AI-GOV"`).
- `test_category_update_is_partial_and_rejects_extra` (`control_count` → `ValidationError`).
- `test_mapping_create_requires_requirement_id` (missing → `ValidationError`; defaults `mapping_type` `primary`, `coverage` `full`, `rationale` `None`).
- `test_mapping_create_rejects_bogus_enum_values` (`mapping_type: "definitive"` → `ValidationError`; `coverage: "total"` → `ValidationError`; uppercase `"PRIMARY"`/`"PARTIAL"` valid).
- `test_mapping_update_only_accepts_type_coverage_rationale` (`control_id`/`requirement_id` → `ValidationError`; partial `{"coverage": "partial"}` valid).
- `test_control_filter_defaults` (page 1 / 25 / `created_at` / `desc`; `category_id`/`framework_id`/`search` `None`).
- `test_coverage_filter_defaults` (`coverage` `None`, `sort_by` `code`, `sort_order` `asc`; rejects bogus `coverage` value → `ValidationError`).
- `test_mapping_filter_defaults` (control-centric: page 1 / 25 / `created_at` / `desc`; requirement-centric `ComplianceRequirementControlFilter.model_fields` has no `framework_id`/`framework_version_id`).
- `test_response_requires_timezone_aware_timestamps` (naive `created_at` on `ComplianceControlResponse` → `ValidationError`).
- `test_coverage_and_overview_defaults_to_zeroes` (`ComplianceRequirementCoverageItem` defaults; extended overview fields default 0; requirement response `coverage` defaults `"unmapped"`).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/unit/test_compliance_control_schemas.py -q`. Expected: ERROR — `ImportError` (feature missing, not typo).

- [ ] **Step 3: Implement**

Append the RF-06 schemas + additive fields to `schemas.py` per Interfaces (validators reuse the RF-05 helpers; tz-aware timestamp validators mirror the existing responses).

- [ ] **Step 4: Run and watch them pass**

Run `uv run pytest tests/unit/test_compliance_control_schemas.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control, category and mapping schemas (RF-06)`.

---

### Task 4: Repository (category block) + ComplianceControlService category operations

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (category block)
- Modify: `backend/app/modules/compliance/service.py` (new class `ComplianceControlService` with category methods + `control_category_audit_state`)
- Test: `backend/tests/integration/test_compliance_control_category_service.py` (new)

**Interfaces:**
- Consumes: models/enums/errors/schemas (Tasks 2–3), `AuditService.record_event`, RF-05 repository/service patterns.
- Produces (relied on by Tasks 5–8) — repository module-level functions (`db` first, `tenant_id` second):
  - `create_control_category(db, **fields) -> ComplianceControlCategory`; `get_control_category(db, tenant_id, category_id) -> ComplianceControlCategory | None`; `find_control_category_by_code(db, tenant_id, code) -> ComplianceControlCategory | None`; `list_control_categories(db, tenant_id, filters) -> tuple[list, int]` with `CATEGORY_SORT_COLUMNS = {"created_at", "updated_at", "name", "code"}` (unknown → `InvalidComplianceQueryError`); `count_category_controls(db, tenant_id, category_id) -> int`; `delete_control_category(db, category) -> None`; `commit_control_category(db)` (IntegrityError → rollback + `DuplicateComplianceControlCategoryError` when the message names `uq_compliance_control_categories_tenant_code`, else `ComplianceError`).
  - `ComplianceControlService(db, tenant_id, request_id=None, actor=None, source="api")` (constructor identical to `ComplianceFrameworkService`; owns categories now, controls from Task 5):
    - `create_category(payload: ComplianceControlCategoryCreate) -> ComplianceControlCategory` — `find_control_category_by_code` exists → `DuplicateComplianceControlCategoryError` 409; insert with `created_by` **absent** (model has none); audit `compliance.control_category_created` (`resource_type="compliance_control_category"`, `resource_id=str(id)`, `after_state=control_category_audit_state(...)`); single commit (race → 409 via `commit_control_category`).
    - `get_category(category_id) -> ComplianceControlCategory` — tenant 404 (`ComplianceControlCategoryNotFoundError`).
    - `list_categories(filters) -> tuple[list, int]` — tenant-scoped page.
    - `update_category(category_id, payload: ComplianceControlCategoryUpdate) -> ComplianceControlCategory` — tenant 404; `code` in payload and different → duplicate re-check → 409; applies non-None fields; audit `compliance.control_category_updated` with `changed_fields`; single commit; no-op PATCH commits without an event (RF-04 behavior).
    - `delete_category(category_id) -> None` — tenant 404; `count_category_controls > 0` → `ComplianceControlCategoryNotEmptyError` 409 (message names the blocker — Ruling 10); audit `compliance.control_category_deleted` with `before_state=control_category_audit_state(...)` staged **before** the delete; delete + single commit (stray IntegrityError → `ComplianceError` 400).
    - `control_category_audit_state(category) -> dict` module helper (code, name, description).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_control_category_service.py` (fixtures: `db`; helper `_svc(db, tenant_id=None)` → `ComplianceControlService(db, tenant_id or settings.default_tenant_id)`; helper `_payload(**overrides)` → `ComplianceControlCategoryCreate(code="AI-GOV", name="AI Governance", description="AI governance controls", **overrides)`; `other_tenant = uuid4()`):
- `test_create_category_persists_with_audit` (code normalized uppercase, audit `compliance.control_category_created`, `resource_type` `compliance_control_category`, `created_at`/`updated_at` tz-aware, `created_by` absent from state).
- `test_create_category_duplicate_code_409` (re-create `"security"` after `"SECURITY"` → `DuplicateComplianceControlCategoryError`, code `COMPLIANCE_CONTROL_CATEGORY_DUPLICATE`).
- `test_get_category_tenant_scoped` (tenant B's category → `ComplianceControlCategoryNotFoundError` from tenant A's service).
- `test_list_categories_sorted_and_paginated` (three categories; default order `created_at` desc; `sort_by=name&sort_order=asc` → alphabetical; unknown sort → `InvalidComplianceQueryError` 400 `COMPLIANCE_QUERY_INVALID`; `page_size=1` → `total_pages` 3).
- `test_update_category_changes_fields_with_audit` (rename + description → both in `changed_fields`; audit `compliance.control_category_updated` before/after states).
- `test_update_category_duplicate_code_409` (patch code to another category's code → 409).
- `test_update_category_ignores_no_op` (same values → no `compliance.control_category_updated` event).
- `test_delete_empty_category_succeeds` (row gone; audit `compliance.control_category_deleted` with `before_state` carrying the code; second delete → 404).
- `test_delete_category_with_controls_409` (direct `db.add(ComplianceControl(...category_id=...))` + flush (models exist from Task 2) → `ComplianceControlCategoryNotEmptyError`, row still present, no delete event).
- `test_category_mutations_cross_tenant_404` (get/update/delete tenant B's category from tenant A → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_control_category_service.py -q`. Expected: ERROR — `ImportError: cannot import name 'ComplianceControlService'`.

- [ ] **Step 3: Implement**

Category repository block + `ComplianceControlService` (constructor, category methods, `control_category_audit_state`) per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control category service with guarded deletion (RF-06)`.

---

### Task 5: Repository (control block) + control operations (CRUD, lifecycle, list filters)

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (control block)
- Modify: `backend/app/modules/compliance/service.py` (control methods on `ComplianceControlService` + `control_audit_state`)
- Test: `backend/tests/integration/test_compliance_control_service.py` (new)

**Interfaces:**
- Consumes: Tasks 2–4 (category lookup for scope checks, `CONTROL_TRANSITIONS`, category service).
- Produces (relied on by Tasks 6–8):
  - Repository: `create_control(db, **fields) -> ComplianceControl`; `get_control(db, tenant_id, control_id) -> ComplianceControl | None`; `find_control_by_code(db, tenant_id, code) -> ComplianceControl | None`; `list_controls(db, tenant_id, filters) -> tuple[list, int]` with `CONTROL_SORT_COLUMNS = {"created_at", "updated_at", "name", "code"}` (unknown → `InvalidComplianceQueryError`); conditions: optional `category_id` equality, `status`/`control_type`/`implementation_type`/`frequency` equality (`.value`), `owner` equality, `search` → `or_(code.ilike, name.ilike, objective.ilike, description.ilike, f"%{term}%")`, `framework_id` → `EXISTS` over mappings joined to requirements' `framework_version_id` matching the framework (Ruling 17); `commit_control(db)` (IntegrityError naming `uq_compliance_controls_tenant_code` → `DuplicateComplianceControlError`, else `ComplianceError`); `control_categories_for(db, tenant_id, category_ids: Sequence[UUID]) -> dict[UUID, ComplianceControlCategory]` (one query per page for list labels).
  - `ComplianceControlService` gains:
    - `create_control(payload: ComplianceControlCreate) -> ComplianceControl` — `category_id` given → `get_control_category` None → `InvalidComplianceControlCategoryError` 400 (Ruling 11's sibling for payload refs); `find_control_by_code` exists → `DuplicateComplianceControlError` 409; insert with `status="draft"`, `created_by=self.actor`; audit `compliance.control_created` (`resource_type="compliance_control"`, `metadata={"category_id": str|None}`); single commit.
    - `get_control(control_id) -> ComplianceControl` — tenant 404.
    - `list_controls(filters) -> tuple[list, int]` — tenant-scoped page (§32 filters + `framework_id`).
    - `update_control(control_id, payload: ComplianceControlUpdate) -> ComplianceControl` — tenant 404; `category_id` in `model_fields_set` and non-None → scoped lookup None → 400 (explicit `null` detaches — Ruling 9); `code` in payload and different → duplicate re-check → 409; nullable fields applied only when explicitly present, others non-None-applied; audit `compliance.control_updated` with `changed_fields`; single commit; no-op PATCH → no event.
    - `activate_control(control_id)` / `deactivate_control(control_id)` / `retire_control(control_id)` — shared `_transition(control_id, target, event_type, verb)` core (RF-05 shape): tenant 404; `target not in CONTROL_TRANSITIONS[control.status]` → `InvalidComplianceControlStatusError` 409 (so `draft→activate` and `inactive→activate` succeed, `retired→anything` 409 — Ruling 6); sets status; audit `compliance.control_activated` / `compliance.control_deactivated` / `compliance.control_retired` with `changed_fields=["status"]`; single commit.
    - `control_audit_state(control) -> dict` module helper (code, name, objective, description, control_type, implementation_type, status, owner, frequency, scope_description, category_id).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_control_service.py` (fixtures: `db`; `_svc(db, tenant=None)`; `_payload(**overrides)` → `ComplianceControlCreate(code="AI-CTRL-001", name="AI Governance Policy Control", objective="Ensure AI systems operate under an approved governance policy.", **overrides)`; a seeded category; `other_tenant = uuid4()` with its own category/control):
- `test_create_control_persists_draft_with_audit` (status `draft`, code stored uppercase, objective verbatim, `frequency` `None`, `control_type` `preventive`, `created_by` None; audit `compliance.control_created` with `metadata.category_id`; tz-aware timestamps).
- `test_create_control_duplicate_code_409` (re-create with `" ai-ctrl-001 "` → `DuplicateComplianceControlError`, code `COMPLIANCE_CONTROL_DUPLICATE`).
- `test_create_control_unknown_category_400` and `test_create_control_cross_tenant_category_400` (both → `InvalidComplianceControlCategoryError` `COMPLIANCE_CONTROL_CATEGORY_INVALID` — same 400, no leak).
- `test_create_control_accepts_any_owner_string` (`owner="AI Governance Team"` stored verbatim — free-text model, Ruling 4).
- `test_get_control_tenant_scoped` (tenant B's control → `ComplianceControlNotFoundError`).
- `test_list_controls_filters_and_pagination` (seed 3: A `preventive/manual/ANNUALLY` in category C1 owner "AI Team"; B `detective/automated/QUARTERLY` owner "Sec Team" no category; C `corrective/manual/AD_HOC` owner "AI Team" category C1): `status=draft` → 3; `control_type=detective` → 1; `implementation_type=manual` → 2; `owner="ai team"` → 2 (exact match — pin case sensitivity: filter is equality, so seed exact `"AI Team"` and filter `"AI Team"` → 2, `"ai team"` → 0); `frequency=quarterly` → 1; `category_id=C1` → 2; `search="PII"` matches description of one; `search="ai-ctrl"` matches code; unknown sort → `InvalidComplianceQueryError` 400; `page_size=2` → `total_pages` 2.
- `test_list_controls_framework_filter` (control X mapped to a requirement of framework F1 via direct mapping insert; control Y unmapped; `framework_id=F1` → only X).
- `test_update_control_changes_fields_with_audit` (rename + objective + owner → `changed_fields` contains all three; audit `compliance.control_updated` before/after).
- `test_update_control_duplicate_code_409` (patch to another control's code → 409).
- `test_update_control_explicit_null_clears_frequency_and_category` (`{"frequency": None}` → stored `None`; `{"category_id": None}` → detached; omitting the keys leaves values unchanged — Ruling 9).
- `test_update_control_ignores_no_op` (same values → no `compliance.control_updated` event).
- `test_control_lifecycle_activate_deactivate_retire` (create → `activate` → `active` + audit `compliance.control_activated` → `deactivate` → `inactive` + audit `compliance.control_deactivated` → `activate` → `active` again → `retire` → `retired` + audit `compliance.control_retired`).
- `test_retire_from_inactive_allowed` (create → activate → deactivate → `retire` → `retired` — spec §41 `INACTIVE → RETIRED`).
- `test_invalid_transitions_409` (parametrized: `draft→deactivate`, `draft→retire`, `retired→activate` — spec §41 forbidden `RETIRED → ACTIVE` — `inactive→deactivate`): each → `InvalidComplianceControlStatusError` `COMPLIANCE_CONTROL_STATUS_INVALID`, status unchanged, no audit event.
- `test_retired_control_stays_queryable` (after retire: `get_control` returns the row with status `retired`; `list_controls(status=retired)` contains it — spec §43).
- `test_control_mutations_cross_tenant_404` (get/update/activate/deactivate/retire tenant B's control from tenant A → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_control_service.py -q`. Expected: FAIL/ERROR — `create_control` missing (feature missing, not typo).

- [ ] **Step 3: Implement**

Control repository block + `ComplianceControlService` control methods + `control_audit_state` per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Category regression: `uv run pytest tests/integration/test_compliance_control_category_service.py -q` → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control service with lifecycle, filters and audit (RF-06)`.

---

### Task 6: Repository (mapping block) + ComplianceControlMappingService

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (mapping block)
- Modify: `backend/app/modules/compliance/service.py` (new class `ComplianceControlMappingService` + `control_requirement_mapping_audit_state`)
- Test: `backend/tests/integration/test_compliance_control_mapping_service.py` (new)

**Interfaces:**
- Consumes: Tasks 2–5 (`get_control`/`get_requirement` tenant-scoped lookups, `CONTROL_TRANSITIONS` for the retired-control guard, `REQUIREMENT_TRANSITIONS`/status for the retired-requirement guard).
- Produces (relied on by Tasks 7–8):
  - Repository: `create_control_requirement_mapping(db, **fields) -> ComplianceControlRequirementMapping`; `get_control_requirement_mapping(db, tenant_id, mapping_id) -> ... | None`; `find_control_requirement_mapping(db, tenant_id, control_id, requirement_id) -> ... | None`; `list_control_mappings(db, tenant_id, control_id, filters) -> tuple[list, int]` (control-centric; joins requirement + version + framework labels; filters `framework_id`/`framework_version_id` applied on the joined version, `mapping_type`/`coverage` equality; order `created_at desc, id`); `list_requirement_mappings(db, tenant_id, requirement_id, filters) -> tuple[list, int]` (requirement-centric; joins control labels; filters `mapping_type`/`coverage` only — Ruling 17); `delete_control_requirement_mapping(db, mapping) -> None`; `commit_control_requirement_mapping(db)` (IntegrityError naming `uq_compliance_control_requirement_mappings_tenant_ctrl_req` → `DuplicateComplianceControlRequirementMappingError`, else `ComplianceError`); `MAPPING_SORT_COLUMNS = {"created_at", "updated_at"}` (unknown → `InvalidComplianceQueryError`).
  - `ComplianceControlMappingService(db, tenant_id, request_id=None, actor=None, source="api")` (same constructor shape):
    - `create_mapping(control_id, payload: ComplianceControlRequirementMappingCreate) -> ComplianceControlRequirementMapping` — control tenant-404 (`ComplianceControlNotFoundError`); control `status == retired` → `InvalidComplianceControlStatusError` 409 (Ruling 11); requirement tenant-404 (`ComplianceRequirementNotFoundError` — reuses RF-05's error); requirement `status == retired` → `InvalidComplianceRequirementStatusError` 409 (spec §42.4); `find_control_requirement_mapping` exists → `DuplicateComplianceControlRequirementMappingError` 409; insert with `created_by=self.actor`; audit `compliance.control_requirement_mapped` (`resource_type="compliance_control_requirement_mapping"`, `resource_id=str(mapping.id)`, `metadata={"control_id": str, "requirement_id": str, "mapping_type": value, "coverage": value}` — spec §40); single commit.
    - `get_mapping(mapping_id) -> ComplianceControlRequirementMapping` — tenant 404.
    - `list_control_mappings(control_id, filters) -> tuple[list, int]` — control 404 first, then scoped page.
    - `list_requirement_mappings(requirement_id, filters) -> tuple[list, int]` — requirement 404 first, then scoped page.
    - `update_mapping(mapping_id, payload: ComplianceControlRequirementMappingUpdate) -> ComplianceControlRequirementMapping` — tenant 404; applies non-None fields (`rationale` fields_set-applied so explicit `null` clears — Ruling 9); audit `compliance.control_requirement_mapping_updated` with `changed_fields` + same metadata as create; single commit; no-op → no event.
    - `delete_mapping(mapping_id) -> None` — tenant 404; audit `compliance.control_requirement_unmapped` with `before_state=control_requirement_mapping_audit_state(...)` staged **before** the delete (spec §45); delete + single commit (stray IntegrityError → `ComplianceError` 400).
    - `control_requirement_mapping_audit_state(mapping) -> dict` module helper (control_id, requirement_id, mapping_type, coverage, rationale).

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_control_mapping_service.py` (fixtures: `db`; framework + active version + requirement R1 (draft) + requirement R2 via RF-05 services; controls C1 (`draft`) and C2 via `ComplianceControlService`; `_svc(db, tenant=None)` → `ComplianceControlMappingService`; `other_tenant` control + requirement; helper `_payload(requirement_id, **kw)`):
- `test_create_mapping_persists_with_audit` (PRIMARY + FULL; audit `compliance.control_requirement_mapped`, `resource_type` `compliance_control_requirement_mapping`, `metadata` exactly `{control_id, requirement_id, mapping_type: "primary", coverage: "full"}`; `created_by` None; tz-aware timestamps).
- `test_create_mapping_defaults_primary_full` (payload with only `requirement_id` → stored `primary`/`full`, `rationale` `None`).
- `test_create_mapping_duplicate_pair_409` (same (C1, R1) twice → `DuplicateComplianceControlRequirementMappingError` `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE`).
- `test_create_mapping_n_n_relationship` (C1→R2 succeeds after C1→R1; C2→R1 succeeds — spec §14 many-to-many both directions).
- `test_create_mapping_unknown_control_404` / `test_create_mapping_unknown_requirement_404` (random UUIDs → the matching NOT_FOUND 404).
- `test_create_mapping_cross_tenant_control_404_and_requirement_404` (tenant B's rows → same 404s as unknown — indistinguishable, spec §38).
- `test_create_mapping_retired_requirement_409` (activate R1 then retire it → create mapping → `InvalidComplianceRequirementStatusError` `COMPLIANCE_REQUIREMENT_STATUS_INVALID`, no row).
- `test_create_mapping_retired_control_409` (C1 activate → retire → create mapping → `InvalidComplianceControlStatusError` `COMPLIANCE_CONTROL_STATUS_INVALID`, no row — Ruling 11).
- `test_create_mapping_draft_control_allowed` (mapping on `draft` control succeeds — §49 create→map→activate order).
- `test_get_mapping_tenant_scoped` (tenant B's mapping → `ComplianceControlRequirementMappingNotFoundError`).
- `test_list_control_mappings_labels_and_filters` (C1 mapped to R1 PRIMARY/FULL and R2 SUPPORTING/PARTIAL → rows carry `requirement_code`, `requirement_title`, `framework_code`, `framework_version`; `mapping_type=primary` → 1; `coverage=full` → 1; `framework_id` / `framework_version_id` filters → scoped subsets; default order `created_at` desc; unknown sort → 400; unknown control → 404).
- `test_list_requirement_mappings_labels_and_filters` (R1's rows carry `control_code`, `control_name`, `control_status`; `mapping_type=supporting` → 1; `coverage` filter → scoped subset; default order `created_at` desc; unknown sort → `InvalidComplianceQueryError` 400; unknown requirement → 404; the filter model carries no framework fields — route-level rejection of `framework_id` is pinned by Task 8's API test).
- `test_update_mapping_changes_type_coverage_rationale_with_audit` (PRIMARY/FULL → SUPPORTING/PARTIAL + rationale → all three in `changed_fields`; audit `compliance.control_requirement_mapping_updated` with metadata; before/after states).
- `test_update_mapping_explicit_null_rationale_clears` (rationale set then `{"rationale": None}` → `None`).
- `test_update_mapping_ignores_no_op` (same values → no event).
- `test_delete_mapping_emits_unmapped_audit_and_removes` (row gone; audit `compliance.control_requirement_unmapped` exists with `before_state` carrying `mapping_type`/`coverage` and metadata `control_id`/`requirement_id` — staged before removal, spec §45; second delete → 404).
- `test_mapping_mutations_cross_tenant_404` (get/update/delete tenant B's mapping → 404).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_control_mapping_service.py -q`. Expected: ERROR — `ImportError: cannot import name 'ComplianceControlMappingService'`.

- [ ] **Step 3: Implement**

Mapping repository block + `ComplianceControlMappingService` per Interfaces.

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Control + category regressions → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control requirement mapping service with audit (RF-06)`.

---

### Task 7: Coverage queries (requirement coverage, control summary, framework counts, overview metrics, coverage view)

**Files:**
- Modify: `backend/app/modules/compliance/repository.py` (coverage queries)
- Modify: `backend/app/modules/compliance/service.py` (`ComplianceControlService.control_coverage`, `ComplianceControlMappingService.requirement_coverage` / `get_coverage_metrics`, pure `rollup_requirement_coverage`)
- Test: `backend/tests/integration/test_compliance_control_coverage_service.py` (new)

**Interfaces:**
- Consumes: Tasks 2–6 (all three models, both services, RF-05's framework/version/requirement models for joins).
- Produces (relied on by Task 8):
  - Pure helper in `service.py`: `rollup_requirement_coverage(counts: dict[str, int]) -> str` — takes keys `total`, `primary`, `supporting`, `full`, `partial`; returns `"unmapped"` when `total == 0`, `"full"` when `primary >= 1 and partial == 0`, else `"partial"` (Ruling 12).
  - Repository (all tenant-scoped):
    - `requirement_mapping_counts(db, tenant_id, requirement_ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]` — one GROUP BY over mappings filtered to the ids; every requirement gets an all-zero entry supplied by the caller when missing; keys `total/primary/supporting/full/partial` (`SUM(CASE mapping_type='primary')`, `SUM(CASE coverage='full')`, `SUM(CASE coverage='partial')`).
    - `control_coverage_counts(db, tenant_id, control_ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]` — one GROUP BY over mappings (LEFT JOIN so zero-mapping controls appear with zeros) joined requirement→version→framework; keys `mapped/primary/supporting/frameworks` (`frameworks` = `COUNT(DISTINCT framework_version.framework_id)` — §27's "Frameworks Covered").
    - `framework_mapping_counts(db, tenant_id, framework_ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]` — requirements under **active** versions of the given frameworks LEFT JOIN mappings, GROUP BY framework; keys `total/mapped/unmapped` (`mapped` = `COUNT(mappings) > 0` — Ruling 13/14); missing frameworks → all-zero entries.
    - `requirement_coverage_rows(db, tenant_id, filters) -> tuple[list, int]` — derived table: requirements JOIN versions (scope: active versions when `framework_version_id` is `None`, else that exact version; `framework_id` narrows further) LEFT JOIN mappings, GROUP BY requirement columns + mapping aggregates, with the rollup CASE computed over the aggregates; the `coverage` filter and both the count and the page apply to the derived table (so pagination stays correct — no post-hoc Python filtering); ordered by the `REQUIREMENT_COVERAGE_SORT_COLUMNS` whitelist (`code`, `created_at`; unknown → `InvalidComplianceQueryError`), `code asc` default, id tiebreak.
    - `coverage_metrics(db, tenant_id) -> dict[str, int]` — the six overview numbers (Ruling 15): `total_controls` (all), `active_controls` (`status='active'`), `controls_without_mappings` (controls LEFT JOIN mappings with `COUNT=0`), and requirement-side `mapped_requirements` / `unmapped_requirements` / `partially_covered_requirements` computed over requirements under **active versions** grouped by mapping aggregates (rollup per Ruling 12: `unmapped` = zero rows; `partially_covered` = rollup `partial`).
  - `ComplianceControlService.control_coverage(control_id) -> dict[str, int]` — control 404, then `control_coverage_counts(...)[control_id]` shaped as `{"mapped_requirements", "primary_mappings", "supporting_mappings", "frameworks_covered"}` (§27).
  - `ComplianceControlMappingService.requirement_coverage(requirement_id) -> dict` — requirement 404, then counts + `coverage` rollup (§25): `{"mapped_control_count", "primary_control_count", "supporting_control_count", "full_coverage_count", "partial_coverage_count", "coverage"}`.
  - `ComplianceControlMappingService.get_coverage_metrics() -> dict[str, int]` — returns `coverage_metrics(...)` for the overview route merge.

- [ ] **Step 1: Write the failing tests**

`tests/integration/test_compliance_control_coverage_service.py` (fixtures: `db`; framework F1 with active version V1 containing requirements R1..R5 and a retired version V2 containing R6; controls C1–C4 created in `draft` with statuses promoted per test (the metrics test pins its own: C1 active+mapped, C2 draft+mapped, C3 retired+unmapped, C4 active+unmapped); mapping helper via `ComplianceControlMappingService`; `other_tenant` state that mirrors tenant A's exactly; `_svc` helpers for both services):
- `test_requirement_coverage_zero_controls` (R1 unmapped → all counts 0, `coverage == "unmapped"`).
- `test_requirement_coverage_one_primary_full` (C1→R1 PRIMARY/FULL → `mapped 1, primary 1, supporting 0, full 1, partial 0`, `coverage == "full"`).
- `test_requirement_coverage_primary_plus_supporting` (C1→R1 PRIMARY/FULL, C2→R1 SUPPORTING/FULL → `mapped 2, primary 1, supporting 1, full 2, partial 0`, `coverage == "full"`).
- `test_requirement_coverage_any_partial_is_partial` (C1→R1 PRIMARY/FULL, C2→R1 SUPPORTING/PARTIAL → `partial 1`, `coverage == "partial"` — pins the conservative rollup, Ruling 12).
- `test_requirement_coverage_supporting_only_is_partial` (two SUPPORTING/FULL mappings, no primary → `coverage == "partial"`).
- `test_control_coverage_summary` (C1 → R1 PRIMARY, R2 PRIMARY, R3 SUPPORTING across F1 and a second framework F2 → `mapped_requirements 3, primary 2, supporting 1, frameworks_covered 2` — §27 shape; `control_coverage` on unmapped C4 → all zeros; unknown/cross-tenant control → 404).
- `test_framework_mapped_unmapped_counts` (F1 active V1: R1–R3 mapped, R4–R5 unmapped → `total 5, mapped 3, unmapped 2`; retired V2's R6 (mapped) excluded from F1's numbers — Ruling 14; missing framework → all-zero entry; cross-tenant F1 excluded).
- `test_coverage_metrics_exact_numbers` (build: 4 controls (3 active, 1 retired... pin: C1 active+mapped, C2 draft+mapped, C3 retired+unmapped, C4 active+unmapped → `total_controls 4, active_controls 2, controls_without_mappings 2`; requirements under active versions: 5 total → `mapped_requirements 3, unmapped_requirements 2, partially_covered_requirements 1` when exactly one rollup is `partial`).
- `test_coverage_metrics_excludes_other_tenant` (tenant B's identical state leaves tenant A's numbers untouched).
- `test_coverage_metrics_empty_tenant_is_all_zeroes` (fresh tenant → every key 0).
- `test_coverage_view_rows_rollup_and_filters` (rows for R1..R5 with labels `requirement_code`, `framework_code`, `framework_name`, `framework_version`, counts and rollup; `coverage=unmapped` → exactly R4, R5; `coverage=partial` → the partial one; `coverage=full` → the full ones; `framework_id=F1` scoped; explicit `framework_version_id=V2` returns R6 (retired version visible only when asked — Ruling 14); default order `code asc`; `page_size=2` → `total_pages` correct with the `coverage` filter applied (count matches filtered set); unknown sort → 400; other tenant's requirements absent).
- `test_requirement_coverage_unknown_and_cross_tenant_404` (both services: random UUID and tenant B's ids → identical 404s).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/integration/test_compliance_control_coverage_service.py -q`. Expected: FAIL/ERROR — `rollup_requirement_coverage` / `control_coverage` / `requirement_coverage` / `get_coverage_metrics` missing (feature missing, not typo).

- [ ] **Step 3: Implement**

Coverage repository functions + service methods + pure rollup helper per Interfaces (the grouped derivation with the rollup CASE is the one algorithm the tests do not determine — everything else follows RF-05's GROUP BY helpers).

- [ ] **Step 4: Run and watch them pass**

Run the file → PASS. Mapping + control + category regressions → PASS. Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control coverage queries and overview metrics (RF-06)`.

---

### Task 8: REST API layer (3 routers + 2 added endpoints, 19 operations) with API tests + OpenAPI contract

**Files:**
- Modify: `backend/app/modules/compliance/routes.py` (three routers + `GET /{requirement_id}/controls` on `requirements_router` + `GET /requirement-coverage` on `compliance_router` + shared builders)
- Modify: `backend/app/modules/compliance/service.py` or `repository.py` (only if the route-layer enrichment needs a small helper — prefer repository label lookups)
- Modify: `backend/app/main.py` (include the three new routers in the `# isort: off` compliance block)
- Modify: `backend/tests/api/test_models_api.py` (OpenAPI contract: 139 → 158, plus path-membership set)
- Test: `backend/tests/api/test_compliance_controls_api.py` (new)

**Interfaces:**
- Consumes: both new services, all Task 3 schemas, `get_db`, `settings.default_tenant_id`, `Request.state.request_id`, RF-05's response builders for the additive fields, coverage functions from Task 7.
- Produces:
  - Three routers registered in `create_app()` inside the existing compliance block (before `audit_router`): `controls_router = APIRouter(prefix="/api/v1/compliance/controls")`, `control_categories_router = APIRouter(prefix="/api/v1/compliance/control-categories")`, `control_mappings_router = APIRouter(prefix="/api/v1/compliance/control-mappings")`.
  - Query-key sets + `_reject_unknown_query(..., InvalidComplianceQueryError)` + `_build_*` helpers: `CONTROL_QUERY_KEYS = {page, page_size, category_id, status, control_type, implementation_type, owner, frequency, framework_id, search, sort_by, sort_order}`; `CONTROL_CATEGORY_QUERY_KEYS = {page, page_size, sort_by, sort_order}`; `CONTROL_REQUIREMENT_QUERY_KEYS = {page, page_size, framework_id, framework_version_id, mapping_type, coverage, sort_by, sort_order}`; `REQUIREMENT_CONTROL_QUERY_KEYS = {page, page_size, mapping_type, coverage, sort_by, sort_order}`; `COVERAGE_QUERY_KEYS = {page, page_size, framework_id, framework_version_id, coverage, sort_by, sort_order}`.
  - Service factories: `_control_service(request, db)`, `_mapping_service(request, db)` (exact RF-05 shape: `settings.default_tenant_id`, `request_id=request.state.request_id`, `actor=None`).
  - Endpoints (operation → response):
    - `GET /api/v1/compliance/controls` → 200 `ComplianceControlListResponse` (each row enriched: `mapped_requirements` via one `control_coverage_counts` GROUP BY per page + `category_code`/`category_name` via one `control_categories_for` lookup per page).
    - `POST /api/v1/compliance/controls` → 201 `ComplianceControlResponse` (counts 0).
    - `GET /api/v1/compliance/controls/{control_id}` → 200 with the four §27 detail counts via `control_coverage` + category labels.
    - `PATCH /api/v1/compliance/controls/{control_id}` → 200; `POST .../activate|deactivate|retire` → 200 (no body).
    - `GET/POST /api/v1/compliance/controls/{control_id}/requirements` → 200 `ComplianceControlRequirementMappingListResponse` (requirement + framework labels) / 201 `ComplianceControlRequirementMappingResponse`.
    - `GET/POST /api/v1/compliance/control-categories` → 200 list (`control_count` per row via one GROUP BY per page) / 201.
    - `GET/PATCH /api/v1/compliance/control-categories/{category_id}` → 200; `DELETE` → **204** `Response(status_code=204)`.
    - `GET/PATCH /api/v1/compliance/control-mappings/{mapping_id}` → 200 (labels resolved by direction-neutral builder: fill whatever side the mapping's ids resolve in the tenant); `DELETE` → **204**.
    - `GET /api/v1/compliance/requirements/{requirement_id}/controls` → 200 `ComplianceControlRequirementMappingListResponse` (control labels).
    - `GET /api/v1/compliance/requirement-coverage` → 200 `ComplianceRequirementCoverageListResponse`.
    - RF-05 endpoints gain additive data (Ruling 15/16): requirement detail **and** list rows carry the six coverage fields via `requirement_mapping_counts` per page + `rollup_requirement_coverage`; framework **detail** (not list) carries `mapped_requirement_count`/`unmapped_requirement_count` via `framework_mapping_counts`; `GET /api/v1/compliance/overview` merges `ComplianceFrameworkService.get_overview()` with `ComplianceControlMappingService.get_coverage_metrics()` into the extended response.
  - Errors use the existing envelope: 404 `COMPLIANCE_CONTROL_NOT_FOUND` / `COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND` / `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND` / RF-05's `COMPLIANCE_REQUIREMENT_NOT_FOUND`; 409 `COMPLIANCE_CONTROL_DUPLICATE` / `COMPLIANCE_CONTROL_STATUS_INVALID` / `COMPLIANCE_CONTROL_CATEGORY_DUPLICATE` / `COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY` / `COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE` / RF-05's `COMPLIANCE_REQUIREMENT_STATUS_INVALID`; 400 `COMPLIANCE_ERROR` / `COMPLIANCE_QUERY_INVALID` / `COMPLIANCE_CONTROL_CATEGORY_INVALID`; 422 `VALIDATION_ERROR` for malformed bodies, blank codes, bogus enums, `status` in PATCH payloads.
  - OpenAPI operation count: 139 + 19 = **158** (verify the delta at runtime; adjust the asserted number to the real count if it drifted, and record the ruling).

- [ ] **Step 1: Write the failing tests**

`tests/api/test_compliance_controls_api.py` (fixtures: `client`, `db`; helpers: create category/control/mapping via API):
- Controls: `test_create_control_returns_201_draft` (code normalized, status `draft`, counts 0); `test_create_control_duplicate_409_envelope` (`COMPLIANCE_CONTROL_DUPLICATE`); `test_create_control_validation_422` (missing `objective`; bogus `control_type`; extra field `status`); `test_create_control_unknown_category_400_envelope`; `test_get_control_detail_includes_summary_and_category` (mapped control → `mapped_requirements` 1, `primary_mappings` 1, `frameworks_covered` 1, `category_code` populated); `test_control_list_filters` (`category_id`/`status`/`control_type`/`implementation_type`/`owner`/`frequency`/`search`/`framework_id`; unknown query param → 400 `COMPLIANCE_QUERY_INVALID`; unknown sort → 400; `page_size` respected); `test_patch_control_updates_name_and_owner` + `test_patch_control_rejects_status_422`; `test_control_activate_deactivate_retire_flow` (activate → `active`; deactivate → `inactive`; activate → `active`; retire → `retired`; `retired→activate` → 409 `COMPLIANCE_CONTROL_STATUS_INVALID`); `test_control_404_envelope` (unknown UUID; cross-tenant control via direct service call → identical 404).
- Categories: `test_create_category_returns_201` + duplicate → 409 `COMPLIANCE_CONTROL_CATEGORY_DUPLICATE`; `test_category_list_carries_control_count`; `test_patch_category_updates_name`; `test_delete_category_204_then_get_404`; `test_delete_category_with_control_409` (`COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY` envelope); `test_category_404_envelope`.
- Control mappings: `test_create_mapping_returns_201_nested` (POST `/controls/{id}/requirements`); `test_create_mapping_duplicate_409`; `test_create_mapping_retired_requirement_409` + `test_create_mapping_retired_control_409`; `test_create_mapping_validation_422` (missing `requirement_id`; bogus `mapping_type`); `test_control_requirements_list_labels_and_filters` (`requirement_code`/`framework_code` present; `mapping_type`/`coverage`/`framework_id`/`framework_version_id` filters; unknown query param → 400); `test_requirement_controls_list_labels_and_filters` (control labels; `mapping_type`/`coverage` filters; `framework_id` param rejected → 400 `COMPLIANCE_QUERY_INVALID`); `test_get_mapping_detail`; `test_patch_mapping_updates_type_coverage_rationale`; `test_delete_mapping_204_emits_unmapped_audit` (204, then `GET /api/v1/audit/events?resource_id={mapping_id}` contains `compliance.control_requirement_unmapped`, then `GET /control-mappings/{id}` → 404); `test_mapping_404_envelope` (unknown vs cross-tenant identical).
- RF-05 additive surfaces: `test_requirement_detail_includes_coverage_fields` (mapped/primary/supporting/full/partial counts + `coverage` rollup on `GET /api/v1/compliance/requirements/{id}`); `test_requirement_list_includes_coverage_fields` (same on list rows under the version); `test_framework_detail_includes_mapped_unmapped_counts` (`mapped_requirement_count + unmapped_requirement_count == requirement_count` for an active version — Ruling 14); `test_overview_includes_rf06_metrics` (all six new keys present, ints ≥0, and with seeded state: `total_controls`/`active_controls`/`mapped_requirements`/`unmapped_requirements`/`partially_covered_requirements`/`controls_without_mappings` exact).
- Coverage view: `test_requirement_coverage_endpoint` (rows with labels + counts + rollup; `coverage=unmapped|partial|full` filters; `framework_id`/`framework_version_id`; pagination fields; unknown query param → 400; default order `code asc`).
- Contract: `test_openapi_lists_control_paths` — `app.openapi()` paths contain all 11 RF-06 path keys (listed in Ruling 21) with the expected methods (`delete` on categories and mappings, `post` on all lifecycle endpoints, `get` on `/requirements/{id}/controls` and `/requirement-coverage`).

Also update `tests/api/test_models_api.py::test_openapi_contract`: add the 11 path keys to the membership set (with an `# RF-06 control management…` comment mirroring the RF-05 block) and bump `== 139` to the verified new total (expected **158**).

- [ ] **Step 2: Run and watch them fail**

Run `uv run pytest tests/api/test_compliance_controls_api.py tests/api/test_models_api.py::test_openapi_contract -q`. Expected: FAIL with 404 NOT_FOUND (routes missing) and contract count mismatch.

- [ ] **Step 3: Implement**

`routes.py` additions: three routers + query-key sets + `_control_service`/`_mapping_service` factories + `_build_*` helpers + response builders (`_control_response(control, db, detail=False)` attaching category labels + counts; `_mapping_response(mapping, db)` attaching direction-neutral labels; `_coverage_row(...)`; requirement/framework additive-field builders reusing Task 7 functions) + the two new endpoints on existing routers + overview merge; register the three routers in `create_app()`.

- [ ] **Step 4: Run and watch them pass**

`uv run pytest tests/api/test_compliance_controls_api.py tests/api/test_models_api.py tests/api/test_compliance_api.py -q` → PASS (RF-05 API tests must stay green — additive fields only). Full suite → green.

- [ ] **Step 5: Lint + commit**

ruff clean. Commit: `feat(compliance): control, category, mapping and coverage REST APIs (RF-06)`.

---

### Task 9: End-to-end verification (RF-06 journey), docs, push

**Files:**
- Test: `backend/tests/e2e/test_compliance_control_acceptance.py` (new)
- Modify: `README.md` (endpoint list + RF-06 mention + status checklist)
- Modify: this plan (check off completed tasks)

**Interfaces:**
- Consumes: everything from Tasks 2–8.
- Produces: green end-to-end proof; documented endpoints; pushed branch + PR.

- [ ] **Step 1: Write the failing/verifying end-to-end test**

`tests/e2e/test_compliance_control_acceptance.py`:
- `test_full_control_management_journey` (spec §49 / §51 DoD):
  1. via API create framework `ISO-42001`-style synthetic framework → activate → create version `2023` → activate → create requirement `A.5.1` → activate (RF-05 flow, reused);
  2. create category `AI Governance` (`AI-GOV`) → 201; create control `AI-CTRL-001` (objective, description, `control_type` PREVENTIVE, `implementation_type` MANUAL, `frequency` ANNUALLY, `owner` "AI Governance Team", `scope_description`, `category_id`) → 201 born `draft` (DoD 1–7);
  3. map control → requirement with PRIMARY + FULL + rationale → 201 (DoD 10, 13–15); then `PATCH /controls/{id}` changing `owner` (e.g. to "AI Governance Lead") → 200 with `changed_fields` containing `owner` (pins `compliance.control_updated` for DoD 22);
  4. `GET /requirements/{id}/controls` shows the control row with labels; requirement detail shows `mapped_control_count 1, primary_control_count 1, coverage "full"` (DoD 21, §33);
  5. `GET /controls/{id}` shows `mapped_requirements 1, primary_mappings 1, frameworks_covered 1` and `GET /controls/{id}/requirements` shows the requirement row with `framework_code`/`framework_version` (DoD 20–21);
  6. create a second requirement `A.5.2` (no mapping) → `GET /requirement-coverage?coverage=unmapped` contains it and not `A.5.1`; framework detail shows `mapped_requirement_count 1, unmapped_requirement_count 1` (DoD 18–19, §26);
  7. map the same control to a second framework's requirement + a second control to `A.5.1` (SUPPORTING + PARTIAL) → N:N verified; coverage rollups: `A.5.1` → `partial` (any-partial rule), second framework's requirement → `full` (DoD 11–12, 14);
  8. `PATCH /control-mappings/{id}` → SUPPORTING/PARTIAL with new rationale → 200 + `changed_fields` audit (DoD 16);
  9. lifecycle: activate control → `active`; deactivate → `inactive`; activate → `active`; `retired→activate` attempt on a retired second control → 409 (DoD 8);
  10. `DELETE /control-mappings/{id}` → 204 + `compliance.control_requirement_unmapped` audited (DoD 17, §45);
  11. `GET /api/v1/compliance/overview` matches the constructed state for all six RF-06 metrics (DoD 19–20);
  12. assert the audit trail in order by `sequence_no` for `resource_type` `compliance_control_category` → `compliance_control` → `compliance_control_requirement_mapping`: `compliance.control_category_created`, `compliance.control_created`, `compliance.control_requirement_mapped`, `compliance.control_updated`, `compliance.control_requirement_mapping_updated`, `compliance.control_activated`, `compliance.control_deactivated`, `compliance.control_requirement_unmapped`, `compliance.control_retired` (query `GET /api/v1/audit/events?resource_id=...` per entity — DoD 22);
  13. category delete with the control still referencing it → 409; after retiring... (the referencing control keeps the FK — assert 409 stands regardless of control status — DoD 2 via §44).
- `test_cross_tenant_control_isolation` (spec §38 security matrix): tenant B's control, category and mapping are 404 from tenant A on get/patch/activate/deactivate/retire/delete (category & mapping); tenant A cannot map its control to tenant B's requirement (404), cannot create a control under tenant B's category (400 `COMPLIANCE_CONTROL_CATEGORY_INVALID`), cannot list tenant B's mappings through its own control (rows scoped); unknown vs cross-tenant answers byte-identical for every entity (DoD 24).
- `test_retired_control_preserves_history` (spec §43): map control → retire control → mapping still returned from both directions with `control_status == "retired"`; requirement coverage still counts it; control still `GET`-able with status `retired`; creating a *new* mapping to the retired control → 409 (DoD 25, Ruling 11).
- `test_unmapped_requirement_never_means_non_compliant` (spec §26): a requirement with zero mappings reports `coverage == "unmapped"` and appears in `coverage=unmapped`, while overview `unmapped_requirements` increments — asserted as structural counts only, no "compliant"/"score" key anywhere in the overview or coverage payloads (DoD 18–19, §25/§37).

- [ ] **Step 2: Run it**

`uv run pytest tests/e2e/test_compliance_control_acceptance.py -q` → PASS. If RED: debug with systematic-debugging before proceeding.

- [ ] **Step 3: Full acceptance sweep**

- `uv run pytest -q` → entire suite green (no RF-01–RF-05 / Asset Discovery regression).
- `uv run ruff check .` → clean; `uv run ruff format --check .` on touched files.
- `uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head` → migration `0020` reversible (or assert via the Task 2 migration test if no dev DB).
- Verify OpenAPI: all 11 RF-06 paths appear in `app.openapi()` paths and the operation count is 158.

- [ ] **Step 4: Update README**

Add RF-06 endpoints to the README endpoint list (`/api/v1/compliance/controls` + `/{id}`/`activate`/`deactivate`/`retire`/`requirements`, `/api/v1/compliance/control-categories` + `/{id}`, `/api/v1/compliance/control-mappings/{id}`, `/api/v1/compliance/requirements/{id}/controls`, `/api/v1/compliance/requirement-coverage`), a one-line RF-06 mention (control library + requirement mapping + coverage metrics with audit trail), and tick `[x] RF-06 Control Management & Requirement Mapping` in the status checklist.

- [ ] **Step 5: Commit, push, open PR**

Commit `feat(compliance): implement control management and requirement mapping` (spec §56's exact boundary — no RF-07 work). Check off tasks in this plan file (`docs: check off RF-06 plan tasks`). Push `feature/rf06-control-management` to `origin`. Open a PR against `main` with a summary of RF-06 scope + rulings. Expected: PR created; local suite green.

---

## Definition of Done (spec §51 acceptance mapping)

- Create/categorize/own controls with objective, description, type, implementation type, frequency (Tasks 3, 5, 8; DoD 1–7).
- Activate/deactivate/retire with strict transitions; retired rows preserved (Tasks 2, 5, 8, 9; DoD 8, 25).
- Central control library at `GET /controls` with §32 filters + search + pagination (Tasks 5, 8; DoD 9).
- Map controls ↔ requirements N:N, PRIMARY/SUPPORTING, FULL/PARTIAL, rationale, update, remove (Tasks 6, 8; DoD 10–17).
- Unmapped identification, requirement coverage, control coverage, both directions (Tasks 7, 8, 9; DoD 18–21).
- Audit history: 11 events asserted; existing audit endpoint serves per-resource history (Tasks 2, 4–6, 9; DoD 22).
- Permissions deferred with the auth system — tenant isolation + validation enforced regardless (Ruling 3; DoD 23).
- Tenant isolation on every entity and mutation; cross-tenant matrix (Tasks 4–6, 8, 9; DoD 24).
- Backend/API/security tests pass; full regression suite green (every task's Step 4 + Task 9 sweep; DoD 26–27). Frontend tests deferred with the frontend (Ruling 1).
