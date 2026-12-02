# Auditra

AI governance backend. **Model Registration V1** — register, update, query, and archive
models under a stable canonical identity. **Model Versioning V1** — version those models
with immutable identity, lifecycle transitions, and optimistic concurrency.
**Model Deployment V1** — record where each version is deployed and how it is reached.
**Model Usage V1** — persist immutable model-call usage events (tokens, latency, errors,
inventory correlation) with LangChain/LangGraph telemetry callbacks and usage statistics.
**Audit V1** — append-only, same-transaction audit event trail for model, deployment, and
endpoint changes with a read-only query API and sanitized before/after state.
Specs: `docs/features/model-inventory/spec.md`, `docs/features/model-inventory/versioning-spec.md`,
`docs/features/model-inventory/model-deployment.md`,
`docs/features/model-inventory/usage-spec.md`, `docs/features/model-inventory/model-usage.md`,
`docs/features/model-inventory/audit.md`.

## AI Model Inventory status

```text
  [x] Model Registration
  [x] Model Versioning
  [x] Model Deployment
  [x] Agent Association
  [x] Model Usage
  [x] Model Discovery
  [x] Audit
```

## Risk & Compliance status

```text
  [x] RF-01 Risk Register & Taxonomy
  [x] RF-02 AI Risk Assessment
  [x] RF-03 Risk Scoring & Prioritization
  [x] RF-04 Risk Treatment & Mitigation
  [x] RF-05 Compliance Framework & Requirements
  [x] RF-06 Control Management & Requirement Mapping
```

## Prerequisites

- Docker (with Compose)
- [uv](https://docs.astral.sh/uv/)

## Quickstart

Run from the repository root, then stay in `backend/`:

```powershell
# 1. Start PostgreSQL (container maps host port 5433 — the host machine's own PostgreSQL 18 occupies 5432)
docker compose up -d

cd backend

# 2. Install dependencies
uv sync

# 3. Configure (pydantic resolves env_file=".env" against the working directory, so it belongs in backend/)
Copy-Item ..\.env.example .\.env

# 4. Create schema and seed reference data (13 providers, 15 model types; safe to re-run)
uv run alembic upgrade head
uv run python -m app.seed

# 5. Run the API — http://127.0.0.1:8000
uv run uvicorn app.main:app --reload

# 6. Test suite (recreates its own auditra_test database automatically)
uv run pytest -v
```

Endpoints: `/health`, `/api/v1/models`, `/api/v1/models/{model_id}`,
`/api/v1/models/{model_id}/versions`, `/api/v1/models/{model_id}/versions/{version_id}`,
`/api/v1/models/{model_id}/versions/{version_id}/lifecycle`,
`/api/v1/model-providers`, `/api/v1/model-types`,
`/api/v1/model-versions/{model_version_id}/deployments`, `/api/v1/deployments`,
`/api/v1/deployments/{deployment_id}`, `/api/v1/deployments/{deployment_id}/transition`,
`/api/v1/deployments/{deployment_id}/endpoints`,
`/api/v1/deployment-endpoints/{endpoint_id}`,
`/api/v1/applications`, `/api/v1/applications/{application_id}/agents`,
`/api/v1/agents/{agent_id}/models`,
`/api/v1/model-usage/events`, `/api/v1/model-usage/events/{event_id}`,
`/api/v1/model-usage/stats`, `/api/v1/audit/events`,
`/api/v1/audit/events/{event_id}`, `/api/v1/risks`,
`/api/v1/risks/{risk_id}`, `/api/v1/risk-categories`,
`/api/v1/risk-categories/{category_id}`, `/api/v1/risk-assessments`,
`/api/v1/risk-assessments/{assessment_id}`,
`/api/v1/risk-assessments/{assessment_id}/responses/{question_id}`,
`/api/v1/risk-assessments/{assessment_id}/submit`,
`/api/v1/risk-assessments/{assessment_id}/start-review`,
`/api/v1/risk-assessments/{assessment_id}/approve`,
`/api/v1/risk-assessments/{assessment_id}/reject`,
`/api/v1/risk-assessments/{assessment_id}/revision`,
`/api/v1/assessment-templates`, `/api/v1/assessment-templates/{template_id}`,
`/api/v1/risk-scoring/frameworks`,
`/api/v1/risk-scoring/frameworks/{framework_id}`,
`/api/v1/risk-scoring/overview`,
`/api/v1/risks/{risk_id}/scores`, `/api/v1/risks/{risk_id}/scores/current`,
`/api/v1/risks/{risk_id}/scores/recalculate`,
`/api/v1/risks/{risk_id}/scores/override`,
`/api/v1/risks/{risk_id}/treatments`, `/api/v1/treatments/overview`,
`/api/v1/treatments/{treatment_id}`, `/api/v1/treatments/{treatment_id}/complete`,
`/api/v1/treatments/{treatment_id}/cancel`, `/api/v1/treatments/{treatment_id}/actions`,
`/api/v1/treatments/{treatment_id}/residual-assessments`,
`/api/v1/treatment-actions/{action_id}`,
`/api/v1/treatment-actions/{action_id}/complete`,
`/api/v1/treatment-actions/{action_id}/cancel`,
`/api/v1/compliance/frameworks`,
`/api/v1/compliance/frameworks/{framework_id}`,
`/api/v1/compliance/frameworks/{framework_id}/activate`,
`/api/v1/compliance/frameworks/{framework_id}/archive`,
`/api/v1/compliance/frameworks/{framework_id}/versions`,
`/api/v1/compliance/framework-versions/{version_id}`,
`/api/v1/compliance/framework-versions/{version_id}/activate`,
`/api/v1/compliance/framework-versions/{version_id}/retire`,
`/api/v1/compliance/framework-versions/{version_id}/sections`,
`/api/v1/compliance/framework-versions/{version_id}/requirements`,
`/api/v1/compliance/sections/{section_id}`,
`/api/v1/compliance/requirements/{requirement_id}`,
`/api/v1/compliance/requirements/{requirement_id}/activate`,
`/api/v1/compliance/requirements/{requirement_id}/retire`,
`/api/v1/compliance/requirements/{requirement_id}/applicability`,
`/api/v1/compliance/overview`,
`/api/v1/compliance/controls`,
`/api/v1/compliance/controls/{control_id}`,
`/api/v1/compliance/controls/{control_id}/activate`,
`/api/v1/compliance/controls/{control_id}/deactivate`,
`/api/v1/compliance/controls/{control_id}/retire`,
`/api/v1/compliance/controls/{control_id}/requirements`,
`/api/v1/compliance/control-categories`,
`/api/v1/compliance/control-categories/{category_id}`,
`/api/v1/compliance/control-mappings/{mapping_id}`,
`/api/v1/compliance/requirements/{requirement_id}/controls`,
`/api/v1/compliance/requirement-coverage`
(OpenAPI at `/docs`).

Risk & Compliance Management: RF-01 ships the risk register and its
per-tenant taxonomy — risks are created, reviewed, searched and soft-archived
against the 21 seeded system categories and discovered AI assets, with every
mutation recorded in the audit trail.

RF-02 adds the AI risk assessment workflow: answer the seeded General AI
Risk Assessment questionnaire against a risk, submit it, run the strict
review state machine (draft → in_progress → submitted → under_review →
approved | rejected), fork rejected assessments into revisions that carry
the answers forward, and browse completion percentages with list filters —
all tenant-isolated and fully audited. A custom template catalog
(create/patch) complements the seeded system template.

RF-03 adds configurable, versioned risk scoring & prioritization: score a
risk against a per-tenant framework (likelihood × impact scales, severity
thresholds and priorities are configuration, not code) with a seeded
5×5 Standard AI Risk Matrix, keep immutable score history with a single
current score, override with a mandatory justification while preserving
the calculated result, filter and sort the register by score/severity/
priority, and read the prioritization overview (distribution, heat-map
cells, top risks) — every scoring decision recorded in the audit trail.

RF-04 adds risk treatment & mitigation: choose a strategy (mitigate,
accept, avoid, transfer) for a risk with an owner, rationale and target
dates — acceptance requires a documented rationale — plan the work as
tracked actions with derived progress and overdue flags (computed at
response time, never stored), complete or cancel treatments and actions
with recorded reasons, snapshot the *expected* residual risk through the
RF-03 engine (20 Critical → expected 8 Medium, never claimed as actual),
filter the register by treatment state, and read the treatment overview —
every treatment decision captured in the governance audit trail.

RF-05 adds the compliance requirement catalog: framework → version →
requirement with hierarchical sections, applicability (`not_applicable`
requires a reason), priority, search/filter, per-framework and overview
counts, an idempotent synthetic AI-GOV seed, and a full audit trail —
tenant-isolated throughout.

RF-06 adds the control management library: categorize and own controls
(type, implementation, frequency, scope), drive the draft → active →
inactive → retired lifecycle, map controls ↔ requirements N:N with
PRIMARY/SUPPORTING and FULL/PARTIAL coverage plus rationale, and read
requirement coverage, control coverage and unmapped identification with
six overview metrics — every mutation recorded in the audit trail,
tenant-isolated throughout.

Lint: `uv run ruff check .` and `uv run ruff format .` (from `backend/`).
