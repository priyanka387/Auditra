# Auditra — RF-06: Control Management & Requirement Mapping

## 1. Objective

Implement **Control Management & Requirement Mapping** as the sixth subfeature of Auditra's Risk & Compliance Management capability.

RF-06 allows an organization to:

- define reusable compliance controls
- categorize controls
- assign control owners
- manage control lifecycle
- define control objectives
- describe how controls operate
- map controls to one or more compliance requirements
- identify requirements with no mapped controls
- identify controls mapped to multiple frameworks
- maintain an auditable mapping history
- provide the foundation for future evidence collection and compliance assessment

The core domain becomes:

**Compliance Requirement → Control → Requirement Mapping**

RF-06 answers:

> "What organizational control addresses this compliance requirement?"

It does **not** answer yet:

> "Do we have evidence that this control is actually operating effectively?"

That belongs to RF-07.

---

# 2. Architectural Boundary

RF-06 owns:

```text
Control
Control Category
Control Owner
Control Lifecycle
Control Objective
Control Description
Requirement ↔ Control Mapping
Mapping Metadata
```

RF-06 does NOT implement:

```text
Evidence Collection
Evidence Validation
Control Testing
Compliance Assessment
Findings
Remediation
Continuous Monitoring
```

Those belong to RF-07, RF-08 and RF-09.

The final RF-06 boundary is:

**Requirement → Control Definition → Control Mapping**

---

# 3. Example

RF-05 created:

```text
Framework:
ISO/IEC 42001

Requirement:
A.5.1 — AI Policy
```

RF-06 can create:

```text
Control:
AI Governance Policy Control

Objective:
Ensure AI systems operate under an approved governance policy.

Description:
Maintain an approved AI governance policy covering ownership,
risk management, acceptable use and review requirements.

Owner:
AI Governance Team

Status:
ACTIVE
```

Then map:

```text
ISO-42001:A.5.1
        ↓
AI-GOV-CTRL-001
```

Later RF-07 can determine whether this control has sufficient evidence.

---

# 4. Control Model

Create:

`ComplianceControl`

Recommended fields:

```text
id
organization_id
code
name
description
objective
control_type
implementation_type
status
owner_id
frequency
scope
created_by
created_at
updated_at
```

Additional fields can be added only if existing Auditra conventions require them.

---

# 5. Control Code

Controls need stable identifiers.

Examples:

```text
AI-CTRL-001
AI-CTRL-002
SEC-CTRL-001
GOV-CTRL-001
```

Control code should be unique within an organization:

```text
organization_id + code
```

Do not make control codes globally unique across all organizations.

---

# 6. Control Type

Introduce a reusable control classification.

Initial values:

```text
PREVENTIVE
DETECTIVE
CORRECTIVE
```

These are intentionally simple.

Example:

```text
Preventive:
PII filtering before model invocation

Detective:
Periodic AI system access review

Corrective:
Incident response procedure
```

Do not introduce dozens of control categories at this stage.

---

# 7. Implementation Type

A control can be implemented in different ways.

Use:

```text
MANUAL
AUTOMATED
HYBRID
```

Examples:

```text
Manual:
Quarterly governance review

Automated:
Automated PII filtering

Hybrid:
Automated monitoring + human review
```

This field will become useful when evidence and control testing are introduced.

---

# 8. Control Lifecycle

Use:

```text
DRAFT
ACTIVE
INACTIVE
RETIRED
```

Lifecycle:

```text
DRAFT
  ↓
ACTIVE
  ↓
INACTIVE
  ↓
ACTIVE

ACTIVE
  ↓
RETIRED
```

A retired control should remain available for historical mappings and assessments.

Do not hard-delete controls once they have been mapped to requirements.

---

# 9. Control Frequency

Controls frequently operate on a recurring basis.

Initial values:

```text
CONTINUOUS
DAILY
WEEKLY
MONTHLY
QUARTERLY
ANNUALLY
AD_HOC
```

This is descriptive metadata only.

RF-06 must NOT create a control scheduling engine.

For example:

```text
Control:
Access Review

Frequency:
QUARTERLY
```

Later RF-07 can use this information when evaluating evidence.

---

# 10. Control Scope

A control may apply to:

- entire organization
- specific AI system
- business unit
- environment
- process

For the initial implementation, keep scope lightweight.

Recommended field:

```text
scope_description
```

Example:

```text
"Applies to all production AI systems processing customer data."
```

Do not create a complex polymorphic scope engine yet.

Future entity-level scope can be added once the existing Asset Discovery domain is integrated.

---

# 11. Control Objective

The objective should be stored separately from the implementation description.

Example:

```text
Objective:
Prevent unauthorized access to AI systems.

Description:
Access to production AI systems must require authenticated
identity and approved authorization.
```

This distinction is important for later control assessment.

---

# 12. Control Owner

Reuse the existing Auditra user/team ownership model.

Recommended:

```text
owner_id
```

If Auditra already supports team ownership, follow that existing pattern rather than inventing another owner system.

The owner must belong to the same organization.

---

# 13. Control Category

Create:

`ComplianceControlCategory`

Recommended fields:

```text
id
organization_id
code
name
description
created_at
updated_at
```

Examples:

```text
AI Governance
Security
Privacy
Access Management
Data Management
Model Risk
Incident Management
Third-Party Risk
```

Controls may optionally belong to one category.

Do not create an elaborate nested taxonomy unless the existing Auditra architecture already has one.

---

# 14. Control Requirement Mapping

Create:

`ComplianceControlRequirementMapping`

This is the central RF-06 entity.

Recommended fields:

```text
id
organization_id
control_id
requirement_id
mapping_type
coverage
rationale
created_by
created_at
updated_at
```

Relationship:

```text
Control N ←→ N Requirement
```

A single control can satisfy multiple requirements.

A single requirement can be addressed by multiple controls.

Example:

```text
Control:
Access Control

        ├── ISO-42001 A.6.1
        ├── SOC2 CC6.1
        └── Internal AI-GOV-07
```

And:

```text
ISO-42001 A.6.1
        ├── Access Control
        └── Quarterly Access Review
```

This many-to-many relationship is essential.

---

# 15. Mapping Type

Initial values:

```text
PRIMARY
SUPPORTING
```

Meaning:

### PRIMARY

The control directly addresses the requirement.

### SUPPORTING

The control contributes to satisfying the requirement but is not the primary control.

Example:

```text
Requirement:
AI Incident Management

Primary:
AI Incident Response Control

Supporting:
Security Monitoring Control
```

Keep this deliberately simple.

---

# 16. Mapping Coverage

Add:

```text
FULL
PARTIAL
```

This distinguishes:

```text
FULL:
Control directly covers the requirement.

PARTIAL:
Control addresses only part of the requirement.
```

This becomes very useful later when RF-07 calculates compliance coverage.

---

# 17. Mapping Rationale

Allow users to explain why the control maps to the requirement.

Example:

```text
rationale:
"This control requires quarterly review of AI system access,
directly addressing the access governance requirement."
```

Rationale should be optional for simple mappings but recommended.

Do not require an LLM-generated mapping explanation.

---

# 18. Mapping Uniqueness

Prevent duplicate mappings.

Unique constraint:

```text
organization_id
control_id
requirement_id
```

The same control should not be mapped twice to the same requirement.

If the mapping needs to change:

```text
mapping_type
coverage
rationale
```

should be updated instead.

---

# 19. Cross-Framework Mapping

Controls should be reusable across frameworks.

Example:

```text
Control:
AI Access Management

Mapped to:

ISO 42001 A.6.1
SOC 2 CC6.1
NIST AI RMF GOVERN
Internal AI-GOV-04
```

Do NOT duplicate the control for each framework.

This is one of the major benefits of a centralized control library.

---

# 20. Database Design

Add:

```text
compliance_control_categories
compliance_controls
compliance_control_requirement_mappings
```

Relationships:

```text
Organization
   │
   ├── Control Categories
   │
   └── Controls
          │
          └── Control ↔ Requirement Mapping
                         │
                         ▼
                 RF-05 Requirement
```

Existing:

```text
ComplianceFramework
ComplianceFrameworkVersion
ComplianceRequirement
```

remain unchanged.

---

# 21. Database Constraints

### Control

```text
organization_id + code
```

must be unique.

### Category

```text
organization_id + code
```

must be unique.

### Mapping

```text
organization_id + control_id + requirement_id
```

must be unique.

### Foreign-key consistency

A mapping must only reference:

```text
Control from current organization
Requirement from current organization
```

Never allow cross-tenant mappings.

---

# 22. Indexes

### compliance_controls

```text
organization_id
status
control_type
implementation_type
owner_id
category_id
code
```

### compliance_control_categories

```text
organization_id
code
```

### compliance_control_requirement_mappings

```text
organization_id
control_id
requirement_id
mapping_type
coverage
```

These support both control-centric and requirement-centric views.

---

# 23. Control Service

Create:

`ComplianceControlService`

Responsibilities:

```text
create_control()
get_control()
list_controls()
update_control()
activate_control()
deactivate_control()
retire_control()
```

Category operations:

```text
create_category()
get_category()
list_categories()
update_category()
delete_category()
```

Keep lifecycle rules inside the service/domain layer.

---

# 24. Mapping Service

Create:

`ComplianceControlMappingService`

Responsibilities:

```text
create_mapping()
get_mapping()
list_control_mappings()
list_requirement_mappings()
update_mapping()
delete_mapping()
```

Important query directions:

### Control-centric

```text`
Control
    ↓
Requirements it addresses
```

### Requirement-centric

```text
Requirement
    ↓
Controls addressing it
```

Both are required.

---

# 25. Mapping Coverage Calculation

RF-06 should expose basic structural coverage.

For a requirement:

```text
Total mapped controls
Primary controls
Supporting controls
Fully covered mappings
Partially covered mappings
```

Example:

```text
Requirement:
AI Governance Policy

Controls:
3

Primary:
1

Supporting:
2

Coverage:
PARTIAL
```

This is **mapping coverage**, not compliance status.

Do not call this "compliant".

---

# 26. Unmapped Requirements

One of the most important RF-06 capabilities is identifying requirements without controls.

Query:

```text
Requirements
WHERE no active control mapping exists
```

Expose this in:

- requirement list
- framework detail
- compliance dashboard
- filtering

Example:

```text
ISO 42001

Total Requirements: 38
Mapped: 31
Unmapped: 7
```

This does NOT mean the organization is non-compliant. It means:

> No control has yet been mapped to the requirement.

That distinction must be reflected in the UI.

---

# 27. Control Coverage Summary

For each control:

```text
Mapped Requirements
Primary Mappings
Supporting Mappings
Frameworks Covered
```

Example:

```text
AI Access Control

Requirements: 5
Primary: 3
Supporting: 2
Frameworks: 3
```

---

# 28. API Design

Follow existing Auditra API conventions.

## Controls

```http
GET    /api/v1/compliance/controls
POST   /api/v1/compliance/controls
GET    /api/v1/compliance/controls/{control_id}
PATCH  /api/v1/compliance/controls/{control_id}
POST   /api/v1/compliance/controls/{control_id}/activate
POST   /api/v1/compliance/controls/{control_id}/deactivate
POST   /api/v1/compliance/controls/{control_id}/retire
```

## Categories

```http
GET    /api/v1/compliance/control-categories
POST   /api/v1/compliance/control-categories
GET    /api/v1/compliance/control-categories/{category_id}
PATCH  /api/v1/compliance/control-categories/{category_id}
DELETE /api/v1/compliance/control-categories/{category_id}
```

## Control mappings

```http
GET    /api/v1/compliance/controls/{control_id}/requirements
POST   /api/v1/compliance/controls/{control_id}/requirements

GET    /api/v1/compliance/requirements/{requirement_id}/controls

GET    /api/v1/compliance/control-mappings/{mapping_id}
PATCH  /api/v1/compliance/control-mappings/{mapping_id}
DELETE /api/v1/compliance/control-mappings/{mapping_id}
```

---

# 29. Create Control Example

```http
POST /api/v1/compliance/controls
```

```json
{
  "code": "AI-CTRL-001",
  "name": "AI Governance Policy Control",
  "objective": "Ensure AI systems operate under an approved governance policy.",
  "description": "Maintain and periodically review an approved AI governance policy.",
  "control_type": "PREVENTIVE",
  "implementation_type": "MANUAL",
  "frequency": "ANNUALLY",
  "owner_id": "user-123",
  "scope_description": "Applies to all production AI systems."
}
```

---

# 30. Create Mapping Example

```http
POST /api/v1/compliance/controls/{control_id}/requirements
```

```json
{
  "requirement_id": "requirement-123",
  "mapping_type": "PRIMARY",
  "coverage": "FULL",
  "rationale": "This control directly addresses the AI policy requirement."
}
```

---

# 31. Pydantic Schemas

Create according to existing Auditra schema organization:

```text
ComplianceControlCreate
ComplianceControlUpdate
ComplianceControlResponse
ComplianceControlListResponse

ComplianceControlCategoryCreate
ComplianceControlCategoryUpdate
ComplianceControlCategoryResponse

ComplianceControlRequirementMappingCreate
ComplianceControlRequirementMappingUpdate
ComplianceControlRequirementMappingResponse
```

Do not duplicate service-level business rules unnecessarily in schemas.

Use schemas for structural validation and services for domain rules.

---

# 32. Filtering

Control list should support:

```text
category_id
status
control_type
implementation_type
owner_id
frequency
search
```

Search:

- control code
- name
- objective
- description

Requirement mapping list should support:

```text
framework_id
framework_version_id
mapping_type
coverage
```

Pagination must follow existing conventions.

---

# 33. Requirement Detail Integration

Extend the RF-05 requirement detail page.

Add:

## Controls

```text
Control                  Type          Coverage       Mapping
----------------------------------------------------------------
AI Governance Policy     Preventive    Full           Primary
Access Review            Detective     Partial        Supporting
```

Also show:

```text
Mapped Controls: 2
Primary: 1
Supporting: 1
```

And prominently:

```text
No controls mapped
```

when applicable.

Again:

**No controls mapped ≠ non-compliant.**

---

# 34. Control Detail Page

Create a dedicated control detail view.

Sections:

### Overview

- code
- name
- objective
- description
- type
- implementation type
- frequency
- owner
- category
- status
- scope

### Requirements

```text
Framework | Requirement | Mapping | Coverage
```

### Summary

```text
Mapped Requirements
Primary Mappings
Supporting Mappings
Frameworks Covered
```

### Audit History

Use the existing audit system.

---

# 35. Control Library

Add a central:

**Control Library**

Display:

```text
Code
Name
Category
Type
Implementation
Owner
Status
Mapped Requirements
```

Filters:

```text
category
status
control type
implementation type
owner
framework
search
```

This should become the reusable control catalog for Auditra.

---

# 36. Requirement Coverage View

Add a view allowing users to see:

```text
Requirement
Framework
Status
Mapped Controls
Primary Controls
Coverage
```

Useful filters:

```text
Unmapped
Partially mapped
Fully mapped
Framework
Version
```

This gives RF-06 a meaningful operational workflow.

---

# 37. Dashboard

Add minimal RF-06 metrics:

```text
Total Controls
Active Controls
Total Requirements
Mapped Requirements
Unmapped Requirements
Partially Covered Requirements
Controls Without Mappings
```

Example:

```text
Control Coverage

Requirements:        100
Mapped:               82
Unmapped:              9
Partial:               9
```

Do not label these as compliance scores.

---

# 38. Security and Multi-Tenancy

All control and mapping queries must be organization scoped.

Organization A must never be able to:

- read Organization B's controls
- update Organization B's controls
- map its control to Organization B's requirement
- read Organization B's mappings
- delete Organization B's mapping

Validate ownership through the existing tenant context.

Never trust client-supplied:

```text
organization_id
```

---

# 39. Permissions

Reuse the existing permission system.

Suggested permissions:

```text
compliance.control.view
compliance.control.create
compliance.control.update
compliance.control.activate
compliance.control.deactivate
compliance.control.retire

compliance.control_category.view
compliance.control_category.create
compliance.control_category.update
compliance.control_category.delete

compliance.control_mapping.view
compliance.control_mapping.create
compliance.control_mapping.update
compliance.control_mapping.delete
```

Do not create a second authorization system.

---

# 40. Audit Events

Use the existing audit infrastructure.

Suggested events:

```text
compliance.control_created
compliance.control_updated
compliance.control_activated
compliance.control_deactivated
compliance.control_retired

compliance.control_category_created
compliance.control_category_updated
compliance.control_category_deleted

compliance.control_requirement_mapped
compliance.control_requirement_mapping_updated
compliance.control_requirement_unmapped
```

Audit events should include enough context to reconstruct what happened.

For mappings, include:

```text
control_id
requirement_id
mapping_type
coverage
```

---

# 41. Validation Rules

### Control

```text
code required
name required
objective required
organization scoped
owner must belong to organization
category must belong to organization
```

### Control lifecycle

Reject invalid transitions.

For example:

```text
DRAFT → ACTIVE
ACTIVE → INACTIVE
INACTIVE → ACTIVE
ACTIVE → RETIRED
INACTIVE → RETIRED
```

Do not allow:

```text
RETIRED → ACTIVE
```

unless a future explicit restore workflow is introduced.

---

# 42. Mapping Validation

When creating a mapping:

1. Control must exist.
2. Requirement must exist.
3. Both must belong to current organization.
4. Requirement must not be retired unless historical mapping is explicitly supported.
5. Duplicate mapping must be rejected.
6. Mapping type must be valid.
7. Coverage must be valid.

Do not allow a cross-tenant mapping.

---

# 43. Control Retirement Rules

A control that has existing mappings should not be deleted.

Instead:

```text
ACTIVE → RETIRED
```

Existing mappings remain for historical purposes.

Future compliance views can distinguish:

```text
Active Control
Retired Control
```

This is important for audit history.

---

# 44. Category Deletion Rules

A category can only be deleted if:

```text
no controls reference it
```

Otherwise either:

- reassign controls
- deactivate the category

Do not cascade-delete controls.

---

# 45. Mapping Deletion

Mappings may be removed when a relationship is no longer valid.

The mapping itself should be auditable.

Therefore:

```text
DELETE mapping
```

must emit:

```text
compliance.control_requirement_unmapped
```

before/while removing the mapping.

Do not silently remove mappings.

---

# 46. Testing Strategy

## Control model tests

Test:

- control creation
- duplicate code rejection
- update
- lifecycle transitions
- owner validation
- category validation
- retirement
- tenant isolation

## Category tests

Test:

- category creation
- duplicate code
- update
- deletion with no controls
- deletion blocked when referenced

## Mapping tests

Test:

- create mapping
- duplicate mapping rejected
- full coverage
- partial coverage
- primary mapping
- supporting mapping
- mapping update
- mapping deletion
- tenant isolation
- cross-tenant mapping rejection

## Coverage tests

Test:

```text
requirement with zero controls
requirement with one primary control
requirement with primary + supporting controls
requirement with partial coverage
```

Verify counts.

---

# 47. API Tests

Cover:

```text
POST /controls
GET /controls
GET /controls/{id}
PATCH /controls/{id}

POST /control-categories
GET /control-categories

POST /controls/{id}/requirements
GET /controls/{id}/requirements

GET /requirements/{id}/controls

PATCH /control-mappings/{id}
DELETE /control-mappings/{id}
```

Test:

- authentication
- authorization
- validation
- pagination
- filtering
- tenant isolation

---

# 48. Frontend Tests

Test:

### Control Library

- renders controls
- filters controls
- search works
- pagination works
- create control
- edit control

### Control Detail

- displays control metadata
- displays mappings
- add mapping
- edit mapping
- remove mapping

### Requirement Detail

- displays mapped controls
- displays mapping counts
- displays unmapped state

### Permissions

Unauthorized users must not see mutation actions.

---

# 49. End-to-End Scenario

The most important E2E scenario should be:

```text
Create Framework
      ↓
Create Framework Version
      ↓
Create Requirement
      ↓
Create Control
      ↓
Assign Control Owner
      ↓
Map Control → Requirement
      ↓
Set PRIMARY + FULL
      ↓
Open Requirement
      ↓
See mapped Control
      ↓
Open Control
      ↓
See Requirement
      ↓
Update Mapping
      ↓
Audit Event Created
```

Also test:

```text
Requirement
      ↓
No Mapping
      ↓
Appears in "Unmapped Requirements"
```

---

# 50. Implementation Sequence

Implement RF-06 in this exact order.

## Step 1 — Inspect Existing Auditra Code

Before writing anything, inspect:

```text
RF-01 Risk Register
RF-02 Risk Assessment
RF-03 Risk Scoring
RF-04 Risk Treatment
RF-05 Compliance Framework & Requirements
```

Specifically identify:

- SQLAlchemy model conventions
- Pydantic conventions
- enums
- migrations
- organization/tenant handling
- authentication
- permissions
- audit events
- user/team ownership
- service patterns
- repository patterns
- API routers
- frontend layout
- test organization

**Do not create duplicate infrastructure.**

---

## Step 2 — Define Domain Enums

Create:

```text
ControlType
ControlImplementationType
ControlStatus
ControlFrequency
ControlMappingType
ControlMappingCoverage
```

Follow existing Auditra enum conventions.

---

## Step 3 — Create Control Category Model

Implement:

```text
ComplianceControlCategory
```

Add:

- tenant ownership
- code uniqueness
- indexes
- timestamps

---

## Step 4 — Create Control Model

Implement:

```text
ComplianceControl
```

Add:

- category relationship
- owner relationship
- lifecycle
- indexes
- foreign keys
- tenant isolation

---

## Step 5 — Create Mapping Model

Implement:

```text
ComplianceControlRequirementMapping
```

Connect:

```text
ComplianceControl
        ↕
ComplianceRequirement
```

Add:

- uniqueness
- mapping type
- coverage
- rationale
- audit metadata

---

## Step 6 — Create Alembic Migration

Generate migration for:

```text
compliance_control_categories
compliance_controls
compliance_control_requirement_mappings
```

Verify:

```text
upgrade
downgrade
upgrade
```

Do not modify previous RF-05 migrations.

---

## Step 7 — Implement Category Service

Implement:

```text
create
get
list
update
delete
```

Enforce deletion rules.

---

## Step 8 — Implement Control Service

Implement:

```text
create
get
list
update
activate
deactivate
retire
```

Add ownership and lifecycle validation.

---

## Step 9 — Implement Mapping Service

Implement:

```text
create_mapping
get_mapping
list_control_mappings
list_requirement_mappings
update_mapping
delete_mapping
```

Add:

- cross-tenant validation
- duplicate detection
- mapping lifecycle
- audit events

---

## Step 10 — Add Coverage Queries

Implement service/query methods for:

```text
mapped requirement count
unmapped requirement count
primary mapping count
supporting mapping count
full coverage count
partial coverage count
```

Keep this as query logic.

Do not create a persisted compliance score.

---

## Step 11 — Add API Routes

Implement:

```text
control routes
category routes
mapping routes
requirement → controls route
control → requirements route
```

Follow existing API structure.

---

## Step 12 — Add Permissions

Integrate with the existing authorization system.

Test every mutation.

---

## Step 13 — Add Audit Events

Ensure all lifecycle and mapping changes are auditable.

---

## Step 14 — Backend Tests

Run focused tests:

```text
control tests
category tests
mapping tests
coverage tests
security tests
API tests
```

Then run the complete backend suite.

---

## Step 15 — Extend RF-05 Requirement UI

Add:

```text
Mapped Controls
Primary Controls
Supporting Controls
Coverage
```

to the requirement detail page.

---

## Step 16 — Build Control Library

Implement:

```text
Control List
Control Filters
Control Search
Create Control
Edit Control
```

---

## Step 17 — Build Control Detail

Implement:

```text
Overview
Owner
Lifecycle
Requirements
Mappings
Coverage
Audit History
```

---

## Step 18 — Build Requirement Mapping UI

Allow authorized users to:

```text
Select Requirement
Select Mapping Type
Select Coverage
Add Rationale
Save Mapping
```

Prevent duplicate mappings.

---

## Step 19 — Add Coverage View

Create:

```text
Mapped Requirements
Unmapped Requirements
Partial Coverage
```

with framework/version filters.

---

## Step 20 — E2E Verification

Run the complete workflow:

```text
RF-05 Requirement
       ↓
Create RF-06 Control
       ↓
Map Control
       ↓
View Requirement
       ↓
View Control
       ↓
Verify Coverage
       ↓
Verify Audit Event
```

Then verify tenant isolation.

---

# 51. Definition of Done

RF-06 is complete when an authorized user can:

1. Create a control.
2. Categorize a control.
3. Assign a control owner.
4. Define control objective and description.
5. Define control type.
6. Define implementation type.
7. Define control frequency.
8. Activate/deactivate/retire a control.
9. View the central control library.
10. Map a control to an RF-05 requirement.
11. Map one control to multiple requirements.
12. Map multiple controls to one requirement.
13. Mark mappings as PRIMARY or SUPPORTING.
14. Mark mappings as FULL or PARTIAL.
15. Add mapping rationale.
16. Update mappings.
17. Remove mappings.
18. Identify unmapped requirements.
19. View requirement coverage.
20. View control coverage.
21. See mappings from both control and requirement perspectives.
22. Maintain audit history.
23. Enforce permissions.
24. Enforce tenant isolation.
25. Preserve retired controls for historical records.
26. Pass backend/API/security/frontend tests.
27. Pass the existing full regression suite.

---

# 52. Non-Functional Requirements

RF-06 must remain:

- API-first
- modular
- multi-tenant
- auditable
- deterministic
- testable
- reusable
- framework-agnostic
- cloud-neutral

Do NOT introduce:

- microservices
- Redis
- queues
- background workers
- LLM-based control mapping
- RAG
- vector databases
- evidence ingestion
- automated control testing
- compliance scoring
- workflow engines

Those are outside the RF-06 boundary.

---

# 53. Future AI-Assisted Mapping

A future Auditra capability may suggest:

```text
Requirement
     ↓
LLM
     ↓
Candidate Controls
     ↓
Human Approval
     ↓
Control Mapping
```

RF-06 should make this possible later.

However, **do not implement AI-assisted mapping now**.

The current source of truth must remain:

```text
Human-created Control
+
Human-approved Requirement Mapping
```

This keeps the governance model auditable.

---

# 54. Relationship With Previous Subfeatures

The complete Risk & Compliance progression is now:

```text
RF-01
Risk Register & Taxonomy
        ↓
RF-02
AI Risk Assessment
        ↓
RF-03
Risk Scoring & Prioritization
        ↓
RF-04
Risk Treatment & Mitigation
        ↓
RF-05
Compliance Framework & Requirements
        ↓
RF-06
Control Management & Requirement Mapping
        ↓
RF-07
Evidence & Compliance Assessment
        ↓
RF-08
Findings & Remediation
        ↓
RF-09
Compliance Monitoring & Reporting
```

RF-06 is therefore the critical bridge:

```text
Risk
 ↓
Treatment
 ↓
Compliance Requirement
 ↓
Control
 ↓
[RF-07 Evidence]
```

---

# 55. Final RF-06 Architecture

The completed RF-06 domain should look like:

```text
                  Compliance Framework
                          │
                          ▼
                  Framework Version
                          │
                          ▼
                    Requirement
                          │
                          │ N
                          │
                          ▼
                Control ↔ Requirement
                     Mapping
                          ▲
                          │
                          │ N
                          │
                       Control
                          │
             ┌────────────┼────────────┐
             ▼            ▼            ▼
          Category      Owner       Lifecycle
```

The central principle is:

**RF-05 defines what must be satisfied. RF-06 defines the controls intended to satisfy it. RF-07 will determine whether those controls are actually supported by evidence and operating effectively.**

---

# 56. Commit Boundary

When RF-06 is fully implemented and the entire regression suite passes:

```text
feat(compliance): implement control management and requirement mapping
```

Do not include RF-07 evidence functionality in this commit.
