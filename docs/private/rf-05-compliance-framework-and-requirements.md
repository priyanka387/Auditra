
# Auditra — RF-05: Compliance Framework & Requirements

## 1. Objective

Implement **Compliance Framework & Requirements** as the fifth subfeature of Auditra's Risk & Compliance Management capability.

RF-05 allows an organization to:

- define and manage compliance frameworks
- maintain framework versions
- define compliance requirements within each framework
- organize requirements into logical sections/categories
- assign applicability to the organization
- enable/disable frameworks and requirements
- search and filter requirements
- view framework coverage and requirement counts
- maintain an auditable history of framework and requirement changes

The core domain becomes:

**Framework → Framework Version → Requirement**

RF-05 should establish the compliance requirement catalog that later subfeatures will map controls and evidence against.

---

# 2. Architectural Boundary

RF-05 is responsible for:

**Compliance Framework**
→ **Framework Version**
→ **Requirement Categories/Sections**
→ **Compliance Requirements**
→ **Applicability**

RF-05 is NOT responsible for:

- control implementation
- control-to-requirement mapping
- evidence collection
- compliance assessments
- findings
- remediation
- automated compliance monitoring
- LLM-based compliance interpretation

Those belong to RF-06 through RF-09.

The final RF-05 boundary is:

**Framework → Version → Requirement Catalog → Applicability**

---

# 3. Example

An organization may enable:

### Framework
ISO/IEC 42001

### Version
2023

### Section
A.5 — AI Policy

### Requirement
"Establish and maintain an AI management system policy."

Auditra stores this as structured compliance data.

Later:

**RF-06**
→ maps an Auditra control to this requirement.

**RF-07**
→ attaches evidence and assesses whether the requirement is satisfied.

**RF-08**
→ creates findings if the requirement/control is deficient.

RF-05 itself should stop before all of that.

---

# 4. Supported Framework Model

Create a reusable framework catalog rather than hard-coding individual standards.

Initial framework attributes:

- `id`
- `organization_id`
- `name`
- `code`
- `description`
- `publisher`
- `framework_type`
- `status`
- `website_url`
- `created_by`
- `created_at`
- `updated_at`

### Framework type

Start with:

```text
REGULATORY
STANDARD
CERTIFICATION
INTERNAL
CONTRACTUAL
OTHER
```

This should be an enum or equivalent domain type following existing Auditra conventions.

### Framework status

Use:

```text
DRAFT
ACTIVE
ARCHIVED
```

A framework should not be deleted casually once requirements or assessments eventually reference it.

Prefer lifecycle/status management over destructive deletion.

---

# 5. Framework Version

Compliance standards change over time, so versioning must be explicit.

Create:

`ComplianceFrameworkVersion`

Recommended fields:

- `id`
- `organization_id`
- `framework_id`
- `version`
- `release_date`
- `effective_date`
- `retirement_date`
- `status`
- `description`
- `created_by`
- `created_at`
- `updated_at`

### Version status

```text
DRAFT
ACTIVE
RETIRED
```

Example:

```text
Framework:
ISO/IEC 42001

Versions:
2023 → ACTIVE
2027 → DRAFT
```

Do not overwrite an existing version when a new edition is introduced.

---

# 6. Requirement Category / Section

Frameworks commonly contain hierarchical sections.

Create a reusable section entity:

`ComplianceRequirementSection`

Recommended fields:

- `id`
- `organization_id`
- `framework_version_id`
- `parent_section_id`
- `code`
- `name`
- `description`
- `sort_order`
- `created_at`
- `updated_at`

This supports structures such as:

```text
A.5 AI Policy
    A.5.1 Policy Requirements
    A.5.2 Policy Review

A.6 Internal Organization
    A.6.1 Roles
    A.6.2 Responsibilities
```

`parent_section_id` should allow hierarchical sections.

Do not create a separate arbitrary taxonomy system for this feature.

---

# 7. Compliance Requirement

Create:

`ComplianceRequirement`

Recommended fields:

- `id`
- `organization_id`
- `framework_version_id`
- `section_id`
- `code`
- `title`
- `description`
- `requirement_text`
- `guidance`
- `priority`
- `status`
- `applicability`
- `created_by`
- `created_at`
- `updated_at`

### Requirement priority

```text
LOW
MEDIUM
HIGH
CRITICAL
```

This is organizational prioritization and must not be confused with the risk severity system from RF-03.

### Requirement status

```text
DRAFT
ACTIVE
RETIRED
```

---

# 8. Applicability

Not every compliance requirement necessarily applies to every organization, AI system, product, geography, or business process.

RF-05 should therefore support basic applicability.

Start with:

```text
APPLICABLE
NOT_APPLICABLE
UNDER_REVIEW
```

Do not build a sophisticated rules engine yet.

The requirement should additionally support:

`applicability_reason`

Example:

```text
status: NOT_APPLICABLE

reason:
"The organization does not provide services in jurisdictions
covered by this requirement."
```

This becomes important later when compliance assessments are performed.

---

# 9. Requirement Identifiers

Framework requirements should have stable human-readable identifiers.

Examples:

```text
A.5.1
A.5.2
ISO42001-A.5.1
SOC2-CC6.1
```

Use:

```text
framework_version_id + code
```

as the logical uniqueness boundary.

A requirement code should therefore be unique within a framework version.

Do not require global uniqueness across every framework.

---

# 10. Requirement Text and Guidance

Separate the normative requirement from explanatory material.

### Requirement text

What the organization is required to satisfy.

### Guidance

Optional explanatory implementation guidance.

Example:

```text
requirement_text:
"The organization shall establish an AI policy."

guidance:
"The policy should define governance responsibilities,
risk management principles and review procedures."
```

This distinction becomes useful when controls are later mapped against requirements.

---

# 11. Database Design

Add:

```text
compliance_frameworks
compliance_framework_versions
compliance_requirement_sections
compliance_requirements
```

Relationships:

```text
Organization
   │
   └── ComplianceFramework
           │
           └── ComplianceFrameworkVersion
                   │
                   ├── ComplianceRequirementSection
                   │       └── child sections
                   │
                   └── ComplianceRequirement
```

Requirement relationships:

```text
FrameworkVersion 1 ── N Requirements

FrameworkVersion 1 ── N Sections

Section 1 ── N child Sections

Section 1 ── N Requirements
```

A requirement may optionally belong directly to the framework version if no section exists.

---

# 12. Database Constraints

Implement database-level constraints wherever practical.

Examples:

### Framework

```text
organization_id + code
```

should be unique.

### Framework version

```text
framework_id + version
```

should be unique.

### Section

```text
framework_version_id + code
```

should be unique.

### Requirement

```text
framework_version_id + code
```

should be unique.

Foreign keys should use existing Auditra conventions.

---

# 13. Indexes

At minimum:

### compliance_frameworks

```text
organization_id
status
framework_type
code
```

### compliance_framework_versions

```text
organization_id
framework_id
status
effective_date
```

### compliance_requirement_sections

```text
organization_id
framework_version_id
parent_section_id
code
```

### compliance_requirements

```text
organization_id
framework_version_id
section_id
status
applicability
priority
code
```

These should support future compliance-register queries.

---

# 14. Framework Service

Create a domain service following existing Auditra service patterns.

Suggested:

`ComplianceFrameworkService`

Responsibilities:

```text
create_framework()
get_framework()
list_frameworks()
update_framework()
activate_framework()
archive_framework()
```

Version operations:

```text
create_version()
get_version()
list_versions()
update_version()
activate_version()
retire_version()
```

Do not put business logic directly into route handlers.

---

# 15. Requirement Service

Create:

`ComplianceRequirementService`

Responsibilities:

```text
create_section()
update_section()
list_sections()
delete_section()
```

and:

```text
create_requirement()
get_requirement()
list_requirements()
update_requirement()
activate_requirement()
retire_requirement()
set_applicability()
```

Keep section management and requirement management logically separate even if they share a module.

---

# 16. Framework Lifecycle

Framework:

```text
DRAFT
  ↓
ACTIVE
  ↓
ARCHIVED
```

Allowed examples:

```text
DRAFT → ACTIVE
ACTIVE → ARCHIVED
```

Do not allow:

```text
ARCHIVED → ACTIVE
```

unless an explicit restore workflow is intentionally introduced later.

---

# 17. Framework Version Lifecycle

```text
DRAFT
  ↓
ACTIVE
  ↓
RETIRED
```

Only one version of a framework should normally be considered the organization's current active version unless existing business requirements explicitly support multiple concurrent active versions.

Do not silently deactivate another version when activating one unless that behavior is explicitly defined in the existing product conventions.

If multiple active versions are allowed, the API/UI should make that state explicit.

---

# 18. Requirement Lifecycle

```text
DRAFT
  ↓
ACTIVE
  ↓
RETIRED
```

Retired requirements should remain queryable for historical/audit purposes.

Do not hard-delete requirements that may later be referenced by controls, evidence, assessments or findings.

---

# 19. Applicability Rules

Basic validation:

### APPLICABLE

Requirement is in scope.

### NOT_APPLICABLE

A reason should be provided.

### UNDER_REVIEW

Requirement applicability has not yet been determined.

Example:

```text
applicability = NOT_APPLICABLE
applicability_reason = null
```

should be rejected.

This prevents meaningless compliance records.

---

# 20. API Design

Follow the existing Auditra API versioning and naming conventions.

Suggested endpoints:

### Frameworks

```http
GET    /api/v1/compliance/frameworks
POST   /api/v1/compliance/frameworks
GET    /api/v1/compliance/frameworks/{framework_id}
PATCH  /api/v1/compliance/frameworks/{framework_id}
POST   /api/v1/compliance/frameworks/{framework_id}/activate
POST   /api/v1/compliance/frameworks/{framework_id}/archive
```

### Versions

```http
GET    /api/v1/compliance/frameworks/{framework_id}/versions
POST   /api/v1/compliance/frameworks/{framework_id}/versions
GET    /api/v1/compliance/framework-versions/{version_id}
PATCH  /api/v1/compliance/framework-versions/{version_id}
POST   /api/v1/compliance/framework-versions/{version_id}/activate
POST   /api/v1/compliance/framework-versions/{version_id}/retire
```

### Sections

```http
GET    /api/v1/compliance/framework-versions/{version_id}/sections
POST   /api/v1/compliance/framework-versions/{version_id}/sections
GET    /api/v1/compliance/sections/{section_id}
PATCH  /api/v1/compliance/sections/{section_id}
DELETE /api/v1/compliance/sections/{section_id}
```

### Requirements

```http
GET    /api/v1/compliance/framework-versions/{version_id}/requirements
POST   /api/v1/compliance/framework-versions/{version_id}/requirements
GET    /api/v1/compliance/requirements/{requirement_id}
PATCH  /api/v1/compliance/requirements/{requirement_id}
POST   /api/v1/compliance/requirements/{requirement_id}/activate
POST   /api/v1/compliance/requirements/{requirement_id}/retire
POST   /api/v1/compliance/requirements/{requirement_id}/applicability
```

---

# 21. Requirement Filtering

The requirement list should support practical filters.

At minimum:

```text
framework_version_id
section_id
status
applicability
priority
code
search
```

Search should cover:

- requirement code
- title
- requirement text

Pagination must follow existing Auditra conventions.

Do not load an entire large framework into memory.

---

# 22. Example Framework Creation

```http
POST /api/v1/compliance/frameworks
```

```json
{
  "name": "ISO/IEC 42001",
  "code": "ISO-42001",
  "description": "Artificial intelligence management system standard.",
  "publisher": "ISO",
  "framework_type": "STANDARD"
}
```

---

# 23. Example Version Creation

```http
POST /api/v1/compliance/frameworks/{framework_id}/versions
```

```json
{
  "version": "2023",
  "release_date": "2023-12-18",
  "effective_date": "2023-12-18",
  "description": "Initial published version."
}
```

---

# 24. Example Section

```http
POST /api/v1/compliance/framework-versions/{version_id}/sections
```

```json
{
  "code": "A.5",
  "name": "AI Policy",
  "description": "Requirements related to AI policy.",
  "sort_order": 5
}
```

---

# 25. Example Requirement

```http
POST /api/v1/compliance/framework-versions/{version_id}/requirements
```

```json
{
  "section_id": "section-123",
  "code": "A.5.1",
  "title": "AI Policy",
  "requirement_text": "The organization shall establish an AI policy.",
  "guidance": "The policy should define governance responsibilities.",
  "priority": "HIGH"
}
```

---

# 26. Applicability Example

```http
POST /api/v1/compliance/requirements/{requirement_id}/applicability
```

```json
{
  "applicability": "NOT_APPLICABLE",
  "applicability_reason": "The requirement does not apply to the organization's current operating jurisdiction."
}
```

---

# 27. Pydantic Schemas

Create request/response schemas according to the existing Auditra schema organization.

Suggested:

```text
ComplianceFrameworkCreate
ComplianceFrameworkUpdate
ComplianceFrameworkResponse
ComplianceFrameworkListResponse

ComplianceFrameworkVersionCreate
ComplianceFrameworkVersionUpdate
ComplianceFrameworkVersionResponse

ComplianceRequirementSectionCreate
ComplianceRequirementSectionUpdate
ComplianceRequirementSectionResponse

ComplianceRequirementCreate
ComplianceRequirementUpdate
ComplianceRequirementResponse
ComplianceRequirementApplicabilityUpdate
```

Do not duplicate validation logic between schemas and services unnecessarily.

---

# 28. Security and Multi-Tenancy

This is critical.

Every RF-05 entity must be tenant scoped.

A user from Organization A must never be able to:

- read Organization B's framework
- modify Organization B's version
- create requirements under Organization B's version
- modify Organization B's applicability
- delete Organization B's section

Never trust:

```text
organization_id
```

provided by the client.

Derive organization context from the authenticated request/session using existing Auditra mechanisms.

---

# 29. Permissions

Reuse the existing authorization model.

Suggested permissions:

```text
compliance.framework.view
compliance.framework.create
compliance.framework.update
compliance.framework.archive

compliance.framework_version.view
compliance.framework_version.create
compliance.framework_version.update
compliance.framework_version.activate
compliance.framework_version.retire

compliance.requirement.view
compliance.requirement.create
compliance.requirement.update
compliance.requirement.retire
compliance.requirement.applicability
```

Do not create another permission/authentication system.

---

# 30. Audit Events

All important mutations must be auditable.

Suggested events:

```text
compliance.framework_created
compliance.framework_updated
compliance.framework_activated
compliance.framework_archived

compliance.framework_version_created
compliance.framework_version_updated
compliance.framework_version_activated
compliance.framework_version_retired

compliance.requirement_section_created
compliance.requirement_section_updated
compliance.requirement_section_deleted

compliance.requirement_created
compliance.requirement_updated
compliance.requirement_activated
compliance.requirement_retired
compliance.requirement_applicability_changed
```

Reuse the existing Auditra audit-event infrastructure.

Do not create another audit-log table.

---

# 31. UI — Compliance Framework Register

Add a dedicated compliance area.

Primary page:

**Compliance Frameworks**

Display:

| Framework | Type | Current Version | Status | Requirements | Applicable | Actions |
|---|---|---|---|---:|---:|---|

Example:

```text
ISO/IEC 42001
STANDARD
2023
ACTIVE
38 requirements
32 applicable
```

Filters:

- framework type
- status
- publisher
- search

---

# 32. Framework Detail

Framework detail should show:

### Overview

- name
- code
- publisher
- type
- description
- status

### Versions

```text
Version | Effective Date | Status | Requirements
```

### Summary

```text
Total requirements
Applicable
Not applicable
Under review
Retired
```

---

# 33. Framework Version Detail

Display:

```text
Framework
Version
Release date
Effective date
Status
```

Then show the requirement hierarchy.

Example:

```text
A.5 AI Policy
    A.5.1 AI Policy
    A.5.2 Policy Review

A.6 Internal Organization
    A.6.1 Roles
    A.6.2 Responsibilities
```

Clicking a requirement opens its detail view.

---

# 34. Requirement Detail

Display:

- framework
- version
- section
- code
- title
- requirement text
- guidance
- priority
- status
- applicability
- applicability reason
- created/updated metadata
- audit history

Important future-facing indicator:

```text
Mapped Controls: 0
Evidence: 0
Findings: 0
```

However, RF-05 should **not implement those relationships yet**.

If the existing UI architecture needs placeholders, keep them read-only and clearly future-facing.

---

# 35. Compliance Dashboard

A minimal dashboard can be added to the compliance area.

Metrics:

```text
Active Frameworks
Active Framework Versions
Total Requirements
Applicable Requirements
Requirements Under Review
Not Applicable Requirements
```

Useful visualization:

```text
Requirement Applicability
-------------------------
Applicable       82%
Under Review    10%
Not Applicable   8%
```

Do not build a complex executive compliance dashboard yet.

That belongs more naturally to RF-09.

---

# 36. Framework Import Consideration

Frameworks often contain hundreds of requirements.

The architecture should therefore make future bulk import possible.

However:

**Do NOT build a generic import engine in RF-05 unless the existing product already has one.**

For the initial implementation:

- create framework manually
- create version manually
- create sections manually
- create requirements manually

The domain model should remain import-friendly.

Later we can add:

```text
JSON/CSV framework import
```

without changing the underlying model.

---

# 37. Seed Data

Add a small development/test framework dataset.

Do not copy large copyrighted standards into the repository.

Use synthetic/example requirements such as:

```text
AI-GOV-01
AI Governance Policy

AI-GOV-02
AI Risk Assessment

AI-GOV-03
AI System Inventory
```

This allows the UI and API to be demonstrated without distributing copyrighted framework text.

---

# 38. Testing Strategy

### Framework tests

Test:

- create framework
- duplicate framework code rejected
- framework lifecycle
- update framework
- tenant isolation
- permission enforcement

### Version tests

Test:

- create version
- duplicate version rejected
- lifecycle transitions
- invalid transitions rejected
- framework ownership validation

### Section tests

Test:

- create section
- nested sections
- invalid parent from another framework version
- duplicate section code
- section deletion rules

### Requirement tests

Test:

- create requirement
- duplicate requirement code
- section ownership
- requirement status lifecycle
- applicability changes
- NOT_APPLICABLE requires reason
- tenant isolation
- unauthorized mutation

### API tests

Cover:

```text
POST framework
GET framework
PATCH framework

POST version
GET version

POST section
PATCH section

POST requirement
GET requirements
PATCH requirement

POST applicability
```

### Security tests

Explicitly test:

```text
Organization A
    cannot access
Organization B framework
```

for every major entity.

---

# 39. Important Validation Rules

Implement these explicitly.

### Framework

```text
name required
code required
code normalized consistently
```

### Version

```text
framework must belong to current organization
version required
release_date <= effective_date
```

If retirement date exists:

```text
effective_date <= retirement_date
```

### Section

```text
parent_section must belong to same framework version
section code unique within version
```

Prevent circular parent relationships.

### Requirement

```text
code required
title required
requirement_text required
section must belong to same framework version
```

### Applicability

```text
NOT_APPLICABLE → reason required
APPLICABLE → reason optional
UNDER_REVIEW → reason optional
```

---

# 40. Deletion Rules

Avoid destructive deletion wherever future compliance records may depend on the object.

Recommended:

### Framework

No hard delete once versions exist.

### Framework Version

No hard delete once requirements exist.

### Requirement

Prefer retirement over deletion.

### Section

Deletion only when it has no requirements and no child sections.

This protects future compliance history.

---

# 41. Service Layer Rules

The route layer should not contain domain decisions such as:

```python
if requirement.applicability == ...
```

Put those rules inside services/domain validation.

The architecture should remain:

```text
API Router
    ↓
Pydantic Schema
    ↓
Service
    ↓
Repository / SQLAlchemy
    ↓
PostgreSQL
```

Use the exact repository/data-access pattern already established in Auditra.

Do not introduce a new persistence abstraction merely for RF-05.

---

# 42. Frontend Architecture

Follow the existing frontend conventions.

Suggested structure:

```text
Compliance
├── FrameworkList
├── FrameworkDetail
├── FrameworkVersionDetail
├── RequirementTree
├── RequirementList
├── RequirementDetail
├── FrameworkForm
├── FrameworkVersionForm
└── RequirementForm
```

Reuse existing:

- tables
- filters
- pagination
- modals/drawers
- form components
- notifications
- permission guards
- loading/error states

Do not introduce a new UI framework.

---

# 43. Implementation Sequence

Implement RF-05 in this exact order.

### Step 1 — Inspect existing Auditra implementation

Before writing code, inspect:

```text
RF-01
RF-02
RF-03
RF-04
```

Specifically identify:

- existing SQLAlchemy model conventions
- enums
- migrations
- organization/tenant handling
- user ownership
- permission system
- audit event system
- service layer
- repository patterns
- API router structure
- Pydantic conventions
- frontend page structure
- test structure

Do not duplicate existing infrastructure.

---

### Step 2 — Create domain enums

Add:

```text
FrameworkType
FrameworkStatus
FrameworkVersionStatus
RequirementStatus
RequirementApplicability
RequirementPriority
```

Follow existing enum conventions.

---

### Step 3 — Create database models

Implement:

```text
ComplianceFramework
ComplianceFrameworkVersion
ComplianceRequirementSection
ComplianceRequirement
```

Add:

- foreign keys
- constraints
- indexes
- relationships
- tenant isolation

---

### Step 4 — Create migration

Generate an Alembic migration.

Verify:

```text
upgrade
downgrade
upgrade
```

works cleanly.

Do not modify existing migrations.

---

### Step 5 — Implement framework service

Implement:

```text
create
get
list
update
activate
archive
```

Add validation and audit events.

---

### Step 6 — Implement version service

Implement:

```text
create
get
list
update
activate
retire
```

Validate framework ownership.

---

### Step 7 — Implement section service

Implement:

```text
create
get
list
update
delete
```

Validate hierarchy.

---

### Step 8 — Implement requirement service

Implement:

```text
create
get
list
update
activate
retire
set_applicability
```

Validate section/framework relationships.

---

### Step 9 — Add API routes

Implement framework, version, section and requirement endpoints.

Use existing authentication and authorization dependencies.

---

### Step 10 — Add audit events

Ensure all important mutations emit events.

---

### Step 11 — Add backend tests

Run focused RF-05 tests first.

Then run the complete backend suite.

---

### Step 12 — Implement frontend

Build:

```text
Compliance Framework List
Framework Detail
Version Detail
Requirement Tree/List
Requirement Detail
Create/Edit forms
Applicability controls
```

---

### Step 13 — Add dashboard summary

Add only the RF-05 metrics.

Do not implement the later compliance reporting system.

---

### Step 14 — End-to-end verification

Test the complete flow:

```text
Create Framework
      ↓
Create Version
      ↓
Activate Version
      ↓
Create Section
      ↓
Create Requirement
      ↓
Set Applicability
      ↓
View Framework
      ↓
View Requirement
      ↓
Audit Event
```

Also verify cross-tenant access is impossible.

---

# 44. Definition of Done

RF-05 is complete when an authorized user can:

1. Create a compliance framework.
2. View and edit the framework.
3. Create a framework version.
4. Activate/retire versions.
5. Create hierarchical sections.
6. Create compliance requirements.
7. Organize requirements under sections.
8. Search and filter requirements.
9. Set requirement priority.
10. Set applicability.
11. Require a reason for `NOT_APPLICABLE`.
12. Retire requirements without destroying historical data.
13. View framework/version/requirement details.
14. See requirement counts and applicability summaries.
15. View audit history.
16. Operate entirely within the user's organization.
17. Be prevented from accessing another organization's compliance data.
18. Have all mutations permission-checked.
19. Pass backend/API/security tests.
20. Pass the existing full regression suite.

---

# 45. Non-Functional Requirements

RF-05 must remain:

- API-first
- modular
- multi-tenant
- auditable
- deterministic
- testable
- extensible
- cloud-neutral

Do NOT introduce:

- microservices
- Redis
- queues
- background workers
- LLM calls
- vector databases
- compliance RAG
- workflow engines
- external compliance APIs

unless an existing Auditra architectural requirement already requires them.

---

# 46. Future Compatibility

RF-05 must make these future relationships possible:

```text
Requirement
    ↓
Control                  ← RF-06
    ↓
Evidence                 ← RF-07
    ↓
Assessment
    ↓
Finding                  ← RF-08
    ↓
Remediation
```

and eventually:

```text
Framework
    ↓
Requirement
    ↓
Control
    ↓
Evidence
    ↓
Compliance Status
    ↓
Monitoring / Reporting  ← RF-09
```

Do not prematurely implement those relationships.

---

# 47. Final RF-05 Architecture

The completed feature should conceptually look like:

```text
                    Organization
                         │
                         ▼
              Compliance Framework
                         │
                         ▼
                Framework Version
                         │
              ┌──────────┴──────────┐
              ▼                     ▼
       Requirement Sections     Requirements
              │                     │
              └─────────┬───────────┘
                        ▼
                  Applicability
                        │
                        ▼
                   Audit History
```

The important architectural principle is:

**RF-05 defines what compliance requirements exist and whether they apply. It does not yet determine whether those requirements are actually satisfied.**

That distinction is essential because RF-06/07 will introduce controls, evidence, and assessments.

---

# 48. Recommended Commit Boundary

When the entire subfeature is implemented and regression-tested:

```text
feat(compliance): implement framework and requirements management
```

Do not mix RF-06 work into this commit.

RF-05 should remain a clean, independently understandable feature boundary.
