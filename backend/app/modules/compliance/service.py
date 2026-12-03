"""Compliance Framework & Requirement services (RF-05) plus control
management (RF-06): CRUD, lifecycle, tenant isolation, audit.

Follows the RF-01/RF-03/RF-04 pattern: tenant-scoped entity lookups
(unknown and cross-tenant ids are indistinguishable 404s), the state
machine validated *before* any mutation, governance events staged with
``AuditService.record_event`` in the same transaction, then a single
commit. Duplicate framework codes are pre-checked and race-safe via the
repository's IntegrityError fallback (Ruling 5).

``ComplianceControlService`` (RF-06) owns control categories now and
controls from Task 5; ``ComplianceControlMappingService`` (RF-06,
Task 6) owns requirement mappings and the coverage rollup.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.modules.audit.enums import AuditEventType
from app.modules.audit.service import AuditService
from app.modules.compliance import repository
from app.modules.compliance.enums import (
    CONTROL_TRANSITIONS,
    FRAMEWORK_TRANSITIONS,
    REQUIREMENT_TRANSITIONS,
    VERSION_TRANSITIONS,
    ComplianceControlStatus,
    ComplianceFrameworkStatus,
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementStatus,
)
from app.modules.compliance.errors import (
    ComplianceControlCategoryNotEmptyError,
    ComplianceControlCategoryNotFoundError,
    ComplianceControlNotFoundError,
    ComplianceControlRequirementMappingNotFoundError,
    ComplianceError,
    ComplianceFrameworkNotFoundError,
    ComplianceFrameworkVersionNotFoundError,
    ComplianceRequirementNotFoundError,
    ComplianceRequirementSectionNotEmptyError,
    ComplianceRequirementSectionNotFoundError,
    DuplicateComplianceControlCategoryError,
    DuplicateComplianceControlError,
    DuplicateComplianceControlRequirementMappingError,
    DuplicateComplianceFrameworkError,
    DuplicateComplianceFrameworkVersionError,
    DuplicateComplianceRequirementError,
    DuplicateComplianceRequirementSectionError,
    InvalidComplianceControlCategoryError,
    InvalidComplianceControlStatusError,
    InvalidComplianceFrameworkStatusError,
    InvalidComplianceFrameworkVersionStatusError,
    InvalidComplianceRequirementSectionError,
    InvalidComplianceRequirementStatusError,
)
from app.modules.compliance.models import (
    ComplianceControl,
    ComplianceControlCategory,
    ComplianceControlRequirementMapping,
    ComplianceFramework,
    ComplianceFrameworkVersion,
    ComplianceRequirement,
    ComplianceRequirementSection,
)
from app.modules.compliance.schemas import (
    ComplianceControlCategoryCreate,
    ComplianceControlCategoryFilter,
    ComplianceControlCategoryUpdate,
    ComplianceControlCreate,
    ComplianceControlFilter,
    ComplianceControlRequirementMappingCreate,
    ComplianceControlRequirementMappingFilter,
    ComplianceControlRequirementMappingUpdate,
    ComplianceControlUpdate,
    ComplianceFrameworkCreate,
    ComplianceFrameworkFilter,
    ComplianceFrameworkUpdate,
    ComplianceFrameworkVersionCreate,
    ComplianceFrameworkVersionFilter,
    ComplianceFrameworkVersionUpdate,
    ComplianceOverviewResponse,
    ComplianceRequirementApplicabilityUpdate,
    ComplianceRequirementControlFilter,
    ComplianceRequirementCreate,
    ComplianceRequirementFilter,
    ComplianceRequirementSectionCreate,
    ComplianceRequirementSectionFilter,
    ComplianceRequirementSectionUpdate,
    ComplianceRequirementUpdate,
)

logger = logging.getLogger("auditra.compliance")


def framework_audit_state(framework: ComplianceFramework) -> dict:
    """Governance-relevant projection of a framework for audit state."""
    return {
        "name": framework.name,
        "code": framework.code,
        "framework_type": framework.framework_type,
        "status": framework.status,
        "publisher": framework.publisher,
        "website_url": framework.website_url,
        "description": framework.description,
    }


def version_audit_state(version: ComplianceFrameworkVersion) -> dict:
    """Governance-relevant projection of a framework version for audit state."""
    return {
        "framework_id": version.framework_id,
        "version": version.version,
        "status": version.status,
        "release_date": version.release_date,
        "effective_date": version.effective_date,
        "retirement_date": version.retirement_date,
        "description": version.description,
    }


def section_audit_state(section: ComplianceRequirementSection) -> dict:
    """Governance-relevant projection of a requirement section for audit state."""
    return {
        "framework_version_id": section.framework_version_id,
        "parent_section_id": section.parent_section_id,
        "code": section.code,
        "name": section.name,
        "sort_order": section.sort_order,
    }


def requirement_audit_state(requirement: ComplianceRequirement) -> dict:
    """Governance-relevant projection of a requirement for audit state."""
    return {
        "framework_version_id": requirement.framework_version_id,
        "section_id": requirement.section_id,
        "code": requirement.code,
        "title": requirement.title,
        "status": requirement.status,
        "priority": requirement.priority,
        "applicability": requirement.applicability,
        "applicability_reason": requirement.applicability_reason,
    }


def control_category_audit_state(category: ComplianceControlCategory) -> dict:
    """Governance-relevant projection of a control category (spec §13:
    structure only — deliberately no ``created_by``)."""
    return {
        "code": category.code,
        "name": category.name,
        "description": category.description,
    }


def control_audit_state(control: ComplianceControl) -> dict:
    """Governance-relevant projection of a control for audit state."""
    return {
        "code": control.code,
        "name": control.name,
        "objective": control.objective,
        "description": control.description,
        "control_type": control.control_type,
        "implementation_type": control.implementation_type,
        "status": control.status,
        "owner": control.owner,
        "frequency": control.frequency,
        "scope_description": control.scope_description,
        "category_id": control.category_id,
    }


def control_requirement_mapping_audit_state(
    mapping: ComplianceControlRequirementMapping,
) -> dict:
    """Governance-relevant projection of a control↔requirement mapping
    (spec §40: the pair plus its classification is the whole story)."""
    return {
        "control_id": mapping.control_id,
        "requirement_id": mapping.requirement_id,
        "mapping_type": mapping.mapping_type,
        "coverage": mapping.coverage,
        "rationale": mapping.rationale,
    }


def rollup_requirement_coverage(counts: dict[str, int]) -> str:
    """Derive a requirement's coverage rollup from its mapping counts
    (spec §25, Ruling 12 — read-time only, never persisted).

    ``unmapped`` when nothing is mapped; ``full`` only when at least one
    PRIMARY mapping exists and no mapping is PARTIAL; anything else
    (supporting-only, or any partial) is ``partial`` — the conservative
    reading, since mapping coverage is never a compliance verdict
    (spec §25/§37).
    """
    if counts.get("total", 0) == 0:
        return "unmapped"
    if counts.get("primary", 0) >= 1 and counts.get("partial", 0) == 0:
        return "full"
    return "partial"


class ComplianceFrameworkService:
    """The RF-05 framework register and its draft → active → archived lifecycle.

    Authorization is tenant isolation plus validation (Ruling 3): there
    are no roles yet, so every lookup is tenant-scoped and the state
    machine runs regardless of who is calling.
    """

    def __init__(
        self,
        db: Session,
        tenant_id: UUID,
        request_id: str | None = None,
        actor: str | None = None,
        source: str = "api",
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.request_id = request_id
        self.actor = actor
        self.audit = AuditService(db, tenant_id, request_id=request_id, actor=actor, source=source)

    # --- create ---------------------------------------------------------------

    def create(self, payload: ComplianceFrameworkCreate) -> ComplianceFramework:
        if repository.find_framework_by_code(self.db, self.tenant_id, payload.code) is not None:
            raise DuplicateComplianceFrameworkError(
                f"framework code '{payload.code}' already exists"
            )

        framework = repository.create_framework(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            name=payload.name,
            code=payload.code,
            description=payload.description,
            publisher=payload.publisher,
            framework_type=payload.framework_type.value,
            status=ComplianceFrameworkStatus.DRAFT.value,
            website_url=payload.website_url,
            created_by=self.actor,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_FRAMEWORK_CREATED,
            resource_type="compliance_framework",
            resource_id=str(framework.id),
            after_state=framework_audit_state(framework),
        )
        repository.commit_framework(self.db)
        self._log("compliance framework created", framework, ["created"])
        return framework

    # --- read -----------------------------------------------------------------

    def get(self, framework_id: UUID) -> ComplianceFramework:
        return self._entity(framework_id)

    def list(self, filters: ComplianceFrameworkFilter) -> tuple[list[ComplianceFramework], int]:
        return repository.list_frameworks(self.db, self.tenant_id, filters)

    def get_overview(self) -> ComplianceOverviewResponse:
        """The spec §35 dashboard numbers for this tenant.

        Counts only; the UI derives percentages. Requirements are counted
        exclusively through active versions (Ruling 11), so retired and
        draft editions never inflate the metrics.
        """
        distribution = repository.requirement_applicability_distribution(self.db, self.tenant_id)
        return ComplianceOverviewResponse(
            active_frameworks=repository.count_active_frameworks(self.db, self.tenant_id),
            active_framework_versions=repository.count_active_versions(self.db, self.tenant_id),
            total_requirements=sum(distribution.values()),
            applicable_requirements=distribution.get(
                ComplianceRequirementApplicability.APPLICABLE.value, 0
            ),
            under_review_requirements=distribution.get(
                ComplianceRequirementApplicability.UNDER_REVIEW.value, 0
            ),
            not_applicable_requirements=distribution.get(
                ComplianceRequirementApplicability.NOT_APPLICABLE.value, 0
            ),
        )

    # --- update ---------------------------------------------------------------

    def update(self, framework_id: UUID, payload: ComplianceFrameworkUpdate) -> ComplianceFramework:
        framework = self._entity(framework_id)
        if (
            payload.code is not None
            and payload.code != framework.code
            and repository.find_framework_by_code(self.db, self.tenant_id, payload.code) is not None
        ):
            raise DuplicateComplianceFrameworkError(
                f"framework code '{payload.code}' already exists"
            )

        before_state = framework_audit_state(framework)
        changed: list[str] = []
        if payload.name is not None and payload.name != framework.name:
            framework.name = payload.name
            changed.append("name")
        if payload.code is not None and payload.code != framework.code:
            framework.code = payload.code
            changed.append("code")
        if payload.description is not None and payload.description != framework.description:
            framework.description = payload.description
            changed.append("description")
        if payload.publisher is not None and payload.publisher != framework.publisher:
            framework.publisher = payload.publisher
            changed.append("publisher")
        if (
            payload.framework_type is not None
            and payload.framework_type.value != framework.framework_type
        ):
            framework.framework_type = payload.framework_type.value
            changed.append("framework_type")
        if payload.website_url is not None and payload.website_url != framework.website_url:
            framework.website_url = payload.website_url
            changed.append("website_url")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_FRAMEWORK_UPDATED,
                resource_type="compliance_framework",
                resource_id=str(framework.id),
                before_state=before_state,
                after_state=framework_audit_state(framework),
                changed_fields=sorted(changed),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_framework(self.db)
        self._log("compliance framework updated", framework, changed)
        return framework

    # --- lifecycle ------------------------------------------------------------

    def activate(self, framework_id: UUID) -> ComplianceFramework:
        return self._transition(
            framework_id,
            ComplianceFrameworkStatus.ACTIVE,
            AuditEventType.COMPLIANCE_FRAMEWORK_ACTIVATED,
            "activated",
        )

    def archive(self, framework_id: UUID) -> ComplianceFramework:
        return self._transition(
            framework_id,
            ComplianceFrameworkStatus.ARCHIVED,
            AuditEventType.COMPLIANCE_FRAMEWORK_ARCHIVED,
            "archived",
        )

    # --- versions -------------------------------------------------------------

    def create_version(
        self, framework_id: UUID, payload: ComplianceFrameworkVersionCreate
    ) -> ComplianceFrameworkVersion:
        # The framework lookup is the tenant choke point: an unknown or
        # cross-tenant framework id is the same 404.
        self._entity(framework_id)
        if (
            repository.find_version(self.db, self.tenant_id, framework_id, payload.version)
            is not None
        ):
            raise DuplicateComplianceFrameworkVersionError(
                f"framework version '{payload.version}' already exists"
            )

        version = repository.create_version(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            framework_id=framework_id,
            version=payload.version,
            release_date=payload.release_date,
            effective_date=payload.effective_date,
            retirement_date=payload.retirement_date,
            description=payload.description,
            status=ComplianceFrameworkVersionStatus.DRAFT.value,
            created_by=self.actor,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_FRAMEWORK_VERSION_CREATED,
            resource_type="compliance_framework_version",
            resource_id=str(version.id),
            after_state=version_audit_state(version),
            metadata={"framework_id": str(framework_id)},
        )
        repository.commit_version(self.db)
        self._log_version("compliance framework version created", version, ["created"])
        return version

    def get_version(self, version_id: UUID) -> ComplianceFrameworkVersion:
        return self._version_entity(version_id)

    def list_versions(
        self, framework_id: UUID, filters: ComplianceFrameworkVersionFilter
    ) -> tuple[list[ComplianceFrameworkVersion], int]:
        # The framework 404 comes first, then the tenant-scoped page.
        self._entity(framework_id)
        return repository.list_versions(self.db, self.tenant_id, framework_id, filters)

    def update_version(
        self, version_id: UUID, payload: ComplianceFrameworkVersionUpdate
    ) -> ComplianceFrameworkVersion:
        version = self._version_entity(version_id)
        self._check_effective_dates(version, payload)

        before_state = version_audit_state(version)
        changed: list[str] = []
        # The nullable dates are clearable: an explicitly supplied ``null``
        # (present in ``model_fields_set``) removes the stored value, while
        # an omitted field keeps it (plan Ruling 16 amendment).
        for field in ("release_date", "effective_date", "retirement_date"):
            if field not in payload.model_fields_set:
                continue
            new_value = getattr(payload, field)
            if new_value != getattr(version, field):
                setattr(version, field, new_value)
                changed.append(field)
        if payload.description is not None and payload.description != version.description:
            version.description = payload.description
            changed.append("description")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_FRAMEWORK_VERSION_UPDATED,
                resource_type="compliance_framework_version",
                resource_id=str(version.id),
                before_state=before_state,
                after_state=version_audit_state(version),
                changed_fields=sorted(changed),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_version(self.db)
        self._log_version("compliance framework version updated", version, changed)
        return version

    def activate_version(self, version_id: UUID) -> ComplianceFrameworkVersion:
        return self._version_transition(
            version_id,
            ComplianceFrameworkVersionStatus.ACTIVE,
            AuditEventType.COMPLIANCE_FRAMEWORK_VERSION_ACTIVATED,
            "activated",
        )

    def retire_version(self, version_id: UUID) -> ComplianceFrameworkVersion:
        return self._version_transition(
            version_id,
            ComplianceFrameworkVersionStatus.RETIRED,
            AuditEventType.COMPLIANCE_FRAMEWORK_VERSION_RETIRED,
            "retired",
        )

    # --- internals ------------------------------------------------------------

    def _transition(
        self,
        framework_id: UUID,
        target: ComplianceFrameworkStatus,
        event_type: AuditEventType,
        verb: str,
    ) -> ComplianceFramework:
        framework = self._entity(framework_id)
        if target not in FRAMEWORK_TRANSITIONS[framework.status]:
            raise InvalidComplianceFrameworkStatusError(
                f"framework '{framework_id}' cannot move to '{target}' from '{framework.status}'"
            )

        before_state = framework_audit_state(framework)
        framework.status = target.value
        self.audit.record_event(
            event_type=event_type,
            resource_type="compliance_framework",
            resource_id=str(framework.id),
            before_state=before_state,
            after_state=framework_audit_state(framework),
            changed_fields=["status"],
        )
        repository.commit_framework(self.db)
        self._log(f"compliance framework {verb}", framework, ["status"])
        return framework

    def _entity(self, framework_id: UUID) -> ComplianceFramework:
        framework = repository.get_framework(self.db, self.tenant_id, framework_id)
        if framework is None:
            raise ComplianceFrameworkNotFoundError(f"framework '{framework_id}' not found")
        return framework

    def _log(self, message: str, framework: ComplianceFramework, changed: Sequence[str]) -> None:
        logger.info(
            message,
            extra={
                "compliance_framework_id": str(framework.id),
                "tenant_id": str(self.tenant_id),
                "code": framework.code,
                "status": framework.status,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )

    def _check_effective_dates(
        self,
        version: ComplianceFrameworkVersion,
        payload: ComplianceFrameworkVersionUpdate,
    ) -> None:
        """Payload-over-stored date rules (Ruling 10), checked before mutation.

        A PATCH supplies only some dates; the untouched ones keep their
        stored value, while an explicitly supplied ``null`` clears it. The
        effective values must still satisfy ``release_date <=
        effective_date <= retirement_date`` wherever both members of a
        pair are present.
        """

        def effective_value(field: str) -> date | None:
            if field in payload.model_fields_set:
                return getattr(payload, field)
            return getattr(version, field)

        release = effective_value("release_date")
        effective = effective_value("effective_date")
        retirement = effective_value("retirement_date")
        if release is not None and effective is not None and release > effective:
            raise ComplianceError("release_date must be on or before effective_date")
        if effective is not None and retirement is not None and effective > retirement:
            raise ComplianceError("effective_date must be on or before retirement_date")

    def _version_transition(
        self,
        version_id: UUID,
        target: ComplianceFrameworkVersionStatus,
        event_type: AuditEventType,
        verb: str,
    ) -> ComplianceFrameworkVersion:
        version = self._version_entity(version_id)
        if target not in VERSION_TRANSITIONS[version.status]:
            raise InvalidComplianceFrameworkVersionStatusError(
                f"framework version '{version_id}' cannot move to '{target}' "
                f"from '{version.status}'"
            )

        before_state = version_audit_state(version)
        version.status = target.value
        self.audit.record_event(
            event_type=event_type,
            resource_type="compliance_framework_version",
            resource_id=str(version.id),
            before_state=before_state,
            after_state=version_audit_state(version),
            changed_fields=["status"],
        )
        repository.commit_version(self.db)
        self._log_version(f"compliance framework version {verb}", version, ["status"])
        return version

    def _version_entity(self, version_id: UUID) -> ComplianceFrameworkVersion:
        version = repository.get_version(self.db, self.tenant_id, version_id)
        if version is None:
            raise ComplianceFrameworkVersionNotFoundError(
                f"framework version '{version_id}' not found"
            )
        return version

    def _log_version(
        self,
        message: str,
        version: ComplianceFrameworkVersion,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_framework_version_id": str(version.id),
                "compliance_framework_id": str(version.framework_id),
                "tenant_id": str(self.tenant_id),
                "version": version.version,
                "status": version.status,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )


class ComplianceRequirementService:
    """The RF-05 requirement catalog: the per-version section tree and,
    from Task 7, the requirements that hang off it.

    Authorization is tenant isolation plus validation (Ruling 3): every
    lookup is tenant-scoped, and references into another framework
    version — or another tenant — collapse into one indistinguishable 400
    (Ruling 9) so the response never leaks existence.
    """

    def __init__(
        self,
        db: Session,
        tenant_id: UUID,
        request_id: str | None = None,
        actor: str | None = None,
        source: str = "api",
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.request_id = request_id
        self.actor = actor
        self.audit = AuditService(db, tenant_id, request_id=request_id, actor=actor, source=source)

    # --- sections -------------------------------------------------------------

    def create_section(
        self,
        framework_version_id: UUID,
        payload: ComplianceRequirementSectionCreate,
    ) -> ComplianceRequirementSection:
        # The version lookup is the tenant choke point: unknown and
        # cross-tenant version ids are the same 404.
        self._version_entity(framework_version_id)
        if (
            payload.parent_section_id is not None
            and repository.get_section_in_version(
                self.db,
                self.tenant_id,
                framework_version_id,
                payload.parent_section_id,
            )
            is None
        ):
            raise InvalidComplianceRequirementSectionError(
                "parent section is not in this framework version"
            )
        if (
            repository.find_section(self.db, self.tenant_id, framework_version_id, payload.code)
            is not None
        ):
            raise DuplicateComplianceRequirementSectionError(
                f"section code '{payload.code}' already exists in this framework version"
            )

        section = repository.create_section(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            framework_version_id=framework_version_id,
            parent_section_id=payload.parent_section_id,
            code=payload.code,
            name=payload.name,
            description=payload.description,
            sort_order=payload.sort_order,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_REQUIREMENT_SECTION_CREATED,
            resource_type="compliance_requirement_section",
            resource_id=str(section.id),
            after_state=section_audit_state(section),
            metadata={
                "framework_version_id": str(framework_version_id),
                "parent_section_id": (
                    str(payload.parent_section_id)
                    if payload.parent_section_id is not None
                    else None
                ),
            },
        )
        repository.commit_section(self.db)
        self._log_section("compliance requirement section created", section, ["created"])
        return section

    def get_section(self, section_id: UUID) -> ComplianceRequirementSection:
        return self._section_entity(section_id)

    def list_sections(
        self,
        framework_version_id: UUID,
        filters: ComplianceRequirementSectionFilter,
    ) -> tuple[list[ComplianceRequirementSection], int]:
        # The version 404 comes first, then the tenant-scoped page.
        self._version_entity(framework_version_id)
        return repository.list_sections(self.db, self.tenant_id, framework_version_id, filters)

    def update_section(
        self,
        section_id: UUID,
        payload: ComplianceRequirementSectionUpdate,
    ) -> ComplianceRequirementSection:
        section = self._section_entity(section_id)

        parent_in_payload = "parent_section_id" in payload.model_fields_set
        new_parent_id = payload.parent_section_id
        if parent_in_payload and new_parent_id is not None:
            if (
                repository.get_section_in_version(
                    self.db,
                    self.tenant_id,
                    section.framework_version_id,
                    new_parent_id,
                )
                is None
            ):
                raise InvalidComplianceRequirementSectionError(
                    "parent section is not in this framework version"
                )
            self._check_section_cycle(section_id, new_parent_id)

        if (
            payload.code is not None
            and payload.code != section.code
            and repository.find_section(
                self.db, self.tenant_id, section.framework_version_id, payload.code
            )
            is not None
        ):
            raise DuplicateComplianceRequirementSectionError(
                f"section code '{payload.code}' already exists in this framework version"
            )

        before_state = section_audit_state(section)
        changed: list[str] = []
        if payload.code is not None and payload.code != section.code:
            section.code = payload.code
            changed.append("code")
        if payload.name is not None and payload.name != section.name:
            section.name = payload.name
            changed.append("name")
        if payload.description is not None and payload.description != section.description:
            section.description = payload.description
            changed.append("description")
        if payload.sort_order is not None and payload.sort_order != section.sort_order:
            section.sort_order = payload.sort_order
            changed.append("sort_order")
        # Ruling 16: an explicit null detaches the node to the root; an
        # omitted key leaves the stored parent untouched.
        if parent_in_payload and new_parent_id != section.parent_section_id:
            section.parent_section_id = new_parent_id
            changed.append("parent_section_id")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_REQUIREMENT_SECTION_UPDATED,
                resource_type="compliance_requirement_section",
                resource_id=str(section.id),
                before_state=before_state,
                after_state=section_audit_state(section),
                changed_fields=sorted(changed),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_section(self.db)
        self._log_section("compliance requirement section updated", section, changed)
        return section

    def delete_section(self, section_id: UUID) -> None:
        section = self._section_entity(section_id)
        requirement_count = repository.count_section_requirements(
            self.db, self.tenant_id, section_id
        )
        child_count = repository.count_section_children(self.db, self.tenant_id, section_id)
        if requirement_count or child_count:
            blockers: list[str] = []
            if requirement_count:
                blockers.append(f"{requirement_count} requirement(s)")
            if child_count:
                blockers.append(f"{child_count} child section(s)")
            raise ComplianceRequirementSectionNotEmptyError(
                f"section '{section_id}' cannot be deleted: still holds " + " and ".join(blockers)
            )

        # Capture the projection before the row disappears, and stage the
        # event before the delete so both ride the same transaction.
        before_state = section_audit_state(section)
        framework_version_id = section.framework_version_id
        code = section.code
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_REQUIREMENT_SECTION_DELETED,
            resource_type="compliance_requirement_section",
            resource_id=str(section_id),
            before_state=before_state,
        )
        repository.delete_section(self.db, section)
        repository.commit_section(self.db)
        self._log_section_values(
            "compliance requirement section deleted",
            section_id=section_id,
            framework_version_id=framework_version_id,
            code=code,
            changed=["deleted"],
        )

    # --- requirements ---------------------------------------------------------

    def create_requirement(
        self,
        framework_version_id: UUID,
        payload: ComplianceRequirementCreate,
    ) -> ComplianceRequirement:
        # The version lookup is the tenant choke point: unknown and
        # cross-tenant version ids are the same 404.
        self._version_entity(framework_version_id)
        if (
            payload.section_id is not None
            and repository.get_section_in_version(
                self.db,
                self.tenant_id,
                framework_version_id,
                payload.section_id,
            )
            is None
        ):
            raise InvalidComplianceRequirementSectionError(
                "section is not in this framework version"
            )
        if (
            repository.find_requirement(self.db, self.tenant_id, framework_version_id, payload.code)
            is not None
        ):
            raise DuplicateComplianceRequirementError(
                f"requirement code '{payload.code}' already exists in this framework version"
            )

        requirement = repository.create_requirement(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            framework_version_id=framework_version_id,
            section_id=payload.section_id,
            code=payload.code,
            title=payload.title,
            description=payload.description,
            requirement_text=payload.requirement_text,
            guidance=payload.guidance,
            priority=payload.priority.value,
            status=ComplianceRequirementStatus.DRAFT.value,
            # Ruling 8: applicability is assigned only through its dedicated
            # workflow; new requirements start undetermined.
            applicability=ComplianceRequirementApplicability.UNDER_REVIEW.value,
            created_by=self.actor,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_REQUIREMENT_CREATED,
            resource_type="compliance_requirement",
            resource_id=str(requirement.id),
            after_state=requirement_audit_state(requirement),
            metadata={
                "framework_version_id": str(framework_version_id),
                "section_id": (str(payload.section_id) if payload.section_id is not None else None),
            },
        )
        repository.commit_requirement(self.db)
        self._log_requirement("compliance requirement created", requirement, ["created"])
        return requirement

    def get_requirement(self, requirement_id: UUID) -> ComplianceRequirement:
        return self._requirement_entity(requirement_id)

    def list_requirements(
        self,
        framework_version_id: UUID,
        filters: ComplianceRequirementFilter,
    ) -> tuple[list[ComplianceRequirement], int]:
        # The version 404 comes first, then the tenant-scoped page.
        self._version_entity(framework_version_id)
        return repository.list_requirements(self.db, self.tenant_id, framework_version_id, filters)

    def update_requirement(
        self,
        requirement_id: UUID,
        payload: ComplianceRequirementUpdate,
    ) -> ComplianceRequirement:
        requirement = self._requirement_entity(requirement_id)
        # Retired is terminal: the row stays readable but immutable (spec §18).
        if requirement.status == ComplianceRequirementStatus.RETIRED.value:
            raise InvalidComplianceRequirementStatusError(
                f"requirement '{requirement_id}' is retired and cannot be updated"
            )

        section_in_payload = "section_id" in payload.model_fields_set
        new_section_id = payload.section_id
        if (
            section_in_payload
            and new_section_id is not None
            and repository.get_section_in_version(
                self.db,
                self.tenant_id,
                requirement.framework_version_id,
                new_section_id,
            )
            is None
        ):
            raise InvalidComplianceRequirementSectionError(
                "section is not in this framework version"
            )

        if (
            payload.code is not None
            and payload.code != requirement.code
            and repository.find_requirement(
                self.db,
                self.tenant_id,
                requirement.framework_version_id,
                payload.code,
            )
            is not None
        ):
            raise DuplicateComplianceRequirementError(
                f"requirement code '{payload.code}' already exists in this framework version"
            )

        before_state = requirement_audit_state(requirement)
        changed: list[str] = []
        if payload.code is not None and payload.code != requirement.code:
            requirement.code = payload.code
            changed.append("code")
        if payload.title is not None and payload.title != requirement.title:
            requirement.title = payload.title
            changed.append("title")
        if payload.description is not None and payload.description != requirement.description:
            requirement.description = payload.description
            changed.append("description")
        if (
            payload.requirement_text is not None
            and payload.requirement_text != requirement.requirement_text
        ):
            requirement.requirement_text = payload.requirement_text
            changed.append("requirement_text")
        if payload.guidance is not None and payload.guidance != requirement.guidance:
            requirement.guidance = payload.guidance
            changed.append("guidance")
        if payload.priority is not None and payload.priority.value != requirement.priority:
            requirement.priority = payload.priority.value
            changed.append("priority")
        # Ruling 16: an explicit null detaches the requirement to its
        # framework version (spec §11); an omitted key leaves it untouched.
        if section_in_payload and new_section_id != requirement.section_id:
            requirement.section_id = new_section_id
            changed.append("section_id")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_REQUIREMENT_UPDATED,
                resource_type="compliance_requirement",
                resource_id=str(requirement.id),
                before_state=before_state,
                after_state=requirement_audit_state(requirement),
                changed_fields=sorted(changed),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_requirement(self.db)
        self._log_requirement("compliance requirement updated", requirement, changed)
        return requirement

    def activate_requirement(self, requirement_id: UUID) -> ComplianceRequirement:
        return self._requirement_transition(
            requirement_id,
            ComplianceRequirementStatus.ACTIVE,
            AuditEventType.COMPLIANCE_REQUIREMENT_ACTIVATED,
            "activated",
        )

    def retire_requirement(self, requirement_id: UUID) -> ComplianceRequirement:
        return self._requirement_transition(
            requirement_id,
            ComplianceRequirementStatus.RETIRED,
            AuditEventType.COMPLIANCE_REQUIREMENT_RETIRED,
            "retired",
        )

    def set_applicability(
        self,
        requirement_id: UUID,
        payload: ComplianceRequirementApplicabilityUpdate,
    ) -> ComplianceRequirement:
        requirement = self._requirement_entity(requirement_id)
        # Ruling 8: terminals are immutable, including applicability.
        if requirement.status == ComplianceRequirementStatus.RETIRED.value:
            raise InvalidComplianceRequirementStatusError(
                f"requirement '{requirement_id}' is retired and its applicability is immutable"
            )

        before_state = requirement_audit_state(requirement)
        requirement.applicability = payload.applicability.value
        requirement.applicability_reason = payload.applicability_reason
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_REQUIREMENT_APPLICABILITY_CHANGED,
            resource_type="compliance_requirement",
            resource_id=str(requirement.id),
            before_state=before_state,
            after_state=requirement_audit_state(requirement),
            changed_fields=["applicability", "applicability_reason"],
        )
        repository.commit_requirement(self.db)
        self._log_requirement(
            "compliance requirement applicability changed",
            requirement,
            ["applicability", "applicability_reason"],
        )
        return requirement

    # --- internals ------------------------------------------------------------

    def _check_section_cycle(self, section_id: UUID, parent_id: UUID) -> None:
        """Walk the proposed parent's chain to the root (Ruling 9).

        Meeting the section itself means the move would close a cycle
        (self-parent included). The walk is bounded so a corrupt chain
        cannot spin forever.
        """
        current: UUID | None = parent_id
        hops = 0
        while current is not None:
            hops += 1
            if hops >= 100:
                raise InvalidComplianceRequirementSectionError(
                    f"section '{section_id}' parent chain exceeds the supported depth"
                )
            if current == section_id:
                raise InvalidComplianceRequirementSectionError(
                    f"section '{section_id}' cannot be moved under itself"
                )
            parent = repository.get_section(self.db, self.tenant_id, current)
            if parent is None:
                break
            current = parent.parent_section_id

    def _section_entity(self, section_id: UUID) -> ComplianceRequirementSection:
        section = repository.get_section(self.db, self.tenant_id, section_id)
        if section is None:
            raise ComplianceRequirementSectionNotFoundError(
                f"requirement section '{section_id}' not found"
            )
        return section

    def _version_entity(self, version_id: UUID) -> ComplianceFrameworkVersion:
        version = repository.get_version(self.db, self.tenant_id, version_id)
        if version is None:
            raise ComplianceFrameworkVersionNotFoundError(
                f"framework version '{version_id}' not found"
            )
        return version

    def _log_section(
        self,
        message: str,
        section: ComplianceRequirementSection,
        changed: Sequence[str],
    ) -> None:
        self._log_section_values(
            message,
            section_id=section.id,
            framework_version_id=section.framework_version_id,
            code=section.code,
            changed=changed,
        )

    def _log_section_values(
        self,
        message: str,
        *,
        section_id: UUID,
        framework_version_id: UUID,
        code: str,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_requirement_section_id": str(section_id),
                "compliance_framework_version_id": str(framework_version_id),
                "tenant_id": str(self.tenant_id),
                "code": code,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )

    def _requirement_transition(
        self,
        requirement_id: UUID,
        target: ComplianceRequirementStatus,
        event_type: AuditEventType,
        verb: str,
    ) -> ComplianceRequirement:
        requirement = self._requirement_entity(requirement_id)
        if target not in REQUIREMENT_TRANSITIONS[requirement.status]:
            raise InvalidComplianceRequirementStatusError(
                f"requirement '{requirement_id}' cannot move to '{target}' "
                f"from '{requirement.status}'"
            )

        before_state = requirement_audit_state(requirement)
        requirement.status = target.value
        self.audit.record_event(
            event_type=event_type,
            resource_type="compliance_requirement",
            resource_id=str(requirement.id),
            before_state=before_state,
            after_state=requirement_audit_state(requirement),
            changed_fields=["status"],
        )
        repository.commit_requirement(self.db)
        self._log_requirement(f"compliance requirement {verb}", requirement, ["status"])
        return requirement

    def _requirement_entity(self, requirement_id: UUID) -> ComplianceRequirement:
        requirement = repository.get_requirement(self.db, self.tenant_id, requirement_id)
        if requirement is None:
            raise ComplianceRequirementNotFoundError(f"requirement '{requirement_id}' not found")
        return requirement

    def _log_requirement(
        self,
        message: str,
        requirement: ComplianceRequirement,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_requirement_id": str(requirement.id),
                "compliance_framework_version_id": str(requirement.framework_version_id),
                "tenant_id": str(self.tenant_id),
                "code": requirement.code,
                "status": requirement.status,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )


class ComplianceControlService:
    """RF-06 control management: categories now (spec §12/§13), controls
    from Task 5.

    Authorization is tenant isolation plus validation (Ruling 3): every
    lookup is tenant-scoped, unknown and cross-tenant ids are the same
    404, and a category can only be deleted while it holds no controls
    (spec §13, Ruling 10).
    """

    def __init__(
        self,
        db: Session,
        tenant_id: UUID,
        request_id: str | None = None,
        actor: str | None = None,
        source: str = "api",
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.request_id = request_id
        self.actor = actor
        self.audit = AuditService(db, tenant_id, request_id=request_id, actor=actor, source=source)

    # --- categories -----------------------------------------------------------

    def create_category(
        self, payload: ComplianceControlCategoryCreate
    ) -> ComplianceControlCategory:
        if (
            repository.find_control_category_by_code(self.db, self.tenant_id, payload.code)
            is not None
        ):
            raise DuplicateComplianceControlCategoryError(
                f"control category code '{payload.code}' already exists"
            )

        # Structure, not authored content: no created_by (spec §13).
        category = repository.create_control_category(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            code=payload.code,
            name=payload.name,
            description=payload.description,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_CONTROL_CATEGORY_CREATED,
            resource_type="compliance_control_category",
            resource_id=str(category.id),
            after_state=control_category_audit_state(category),
        )
        repository.commit_control_category(self.db)
        self._log_category("compliance control category created", category, ["created"])
        return category

    def get_category(self, category_id: UUID) -> ComplianceControlCategory:
        return self._category_entity(category_id)

    def list_categories(
        self, filters: ComplianceControlCategoryFilter
    ) -> tuple[list[ComplianceControlCategory], int]:
        return repository.list_control_categories(self.db, self.tenant_id, filters)

    def update_category(
        self,
        category_id: UUID,
        payload: ComplianceControlCategoryUpdate,
    ) -> ComplianceControlCategory:
        category = self._category_entity(category_id)

        if (
            payload.code is not None
            and payload.code != category.code
            and repository.find_control_category_by_code(self.db, self.tenant_id, payload.code)
            is not None
        ):
            raise DuplicateComplianceControlCategoryError(
                f"control category code '{payload.code}' already exists"
            )

        before_state = control_category_audit_state(category)
        changed: list[str] = []
        if payload.code is not None and payload.code != category.code:
            category.code = payload.code
            changed.append("code")
        if payload.name is not None and payload.name != category.name:
            category.name = payload.name
            changed.append("name")
        if payload.description is not None and payload.description != category.description:
            category.description = payload.description
            changed.append("description")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_CONTROL_CATEGORY_UPDATED,
                resource_type="compliance_control_category",
                resource_id=str(category.id),
                before_state=before_state,
                after_state=control_category_audit_state(category),
                changed_fields=sorted(changed),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_control_category(self.db)
        self._log_category("compliance control category updated", category, changed)
        return category

    def delete_category(self, category_id: UUID) -> None:
        category = self._category_entity(category_id)
        control_count = repository.count_category_controls(self.db, self.tenant_id, category_id)
        if control_count:
            # Ruling 10: the message names the blocker.
            raise ComplianceControlCategoryNotEmptyError(
                f"control category '{category_id}' cannot be deleted: "
                f"still holds {control_count} control(s)"
            )

        # Capture the projection before the row disappears, and stage the
        # event before the delete so both ride the same transaction.
        before_state = control_category_audit_state(category)
        code = category.code
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_CONTROL_CATEGORY_DELETED,
            resource_type="compliance_control_category",
            resource_id=str(category_id),
            before_state=before_state,
        )
        repository.delete_control_category(self.db, category)
        repository.commit_control_category(self.db)
        self._log_category_values(
            "compliance control category deleted",
            category_id=category_id,
            code=code,
            changed=["deleted"],
        )

    # --- controls --------------------------------------------------------------

    def create_control(self, payload: ComplianceControlCreate) -> ComplianceControl:
        # A payload category reference is validated in the caller's
        # tenant: unknown and cross-tenant ids are the same 400 (the
        # Ruling 11 sibling for payload refs).
        if payload.category_id is not None:
            self._require_category(payload.category_id)
        if repository.find_control_by_code(self.db, self.tenant_id, payload.code) is not None:
            raise DuplicateComplianceControlError(f"control code '{payload.code}' already exists")

        control = repository.create_control(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            code=payload.code,
            name=payload.name,
            objective=payload.objective,
            description=payload.description,
            control_type=payload.control_type.value,
            implementation_type=payload.implementation_type.value,
            status=ComplianceControlStatus.DRAFT.value,
            owner=payload.owner,
            frequency=payload.frequency.value if payload.frequency is not None else None,
            scope_description=payload.scope_description,
            category_id=payload.category_id,
            created_by=self.actor,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_CONTROL_CREATED,
            resource_type="compliance_control",
            resource_id=str(control.id),
            after_state=control_audit_state(control),
            metadata={
                "category_id": (
                    str(payload.category_id) if payload.category_id is not None else None
                )
            },
        )
        repository.commit_control(self.db)
        self._log_control("compliance control created", control, ["created"])
        return control

    def get_control(self, control_id: UUID) -> ComplianceControl:
        return self._control_entity(control_id)

    def list_controls(
        self, filters: ComplianceControlFilter
    ) -> tuple[list[ComplianceControl], int]:
        return repository.list_controls(self.db, self.tenant_id, filters)

    def control_coverage(self, control_id: UUID) -> dict[str, int]:
        """The spec §27 coverage summary for one control: mapped
        requirements, their primary/supporting split, and how many
        distinct frameworks those requirements span."""
        self._control_entity(control_id)
        counts = repository.control_coverage_counts(
            self.db, self.tenant_id, [control_id]
        ).get(control_id, {"mapped": 0, "primary": 0, "supporting": 0, "frameworks": 0})
        return {
            "mapped_requirements": counts["mapped"],
            "primary_mappings": counts["primary"],
            "supporting_mappings": counts["supporting"],
            "frameworks_covered": counts["frameworks"],
        }

    def update_control(
        self,
        control_id: UUID,
        payload: ComplianceControlUpdate,
    ) -> ComplianceControl:
        control = self._control_entity(control_id)

        # Ruling 9: an explicit null clears a nullable field, so the
        # category reference is validated whenever it is present and
        # non-None (a null simply detaches).
        category_in_payload = "category_id" in payload.model_fields_set
        if category_in_payload and payload.category_id is not None:
            self._require_category(payload.category_id)
        if (
            payload.code is not None
            and payload.code != control.code
            and repository.find_control_by_code(self.db, self.tenant_id, payload.code) is not None
        ):
            raise DuplicateComplianceControlError(f"control code '{payload.code}' already exists")

        before_state = control_audit_state(control)
        changed: list[str] = []
        if payload.code is not None and payload.code != control.code:
            control.code = payload.code
            changed.append("code")
        if payload.name is not None and payload.name != control.name:
            control.name = payload.name
            changed.append("name")
        if payload.objective is not None and payload.objective != control.objective:
            control.objective = payload.objective
            changed.append("objective")
        if payload.control_type is not None and payload.control_type.value != control.control_type:
            control.control_type = payload.control_type.value
            changed.append("control_type")
        if (
            payload.implementation_type is not None
            and payload.implementation_type.value != control.implementation_type
        ):
            control.implementation_type = payload.implementation_type.value
            changed.append("implementation_type")
        # Nullable fields: applied only when explicitly present, so an
        # omitted key leaves the stored value and an explicit null clears
        # it (Ruling 9).
        if "description" in payload.model_fields_set and payload.description != control.description:
            control.description = payload.description
            changed.append("description")
        if "frequency" in payload.model_fields_set:
            new_frequency = payload.frequency.value if payload.frequency is not None else None
            if new_frequency != control.frequency:
                control.frequency = new_frequency
                changed.append("frequency")
        if "owner" in payload.model_fields_set and payload.owner != control.owner:
            control.owner = payload.owner
            changed.append("owner")
        if (
            "scope_description" in payload.model_fields_set
            and payload.scope_description != control.scope_description
        ):
            control.scope_description = payload.scope_description
            changed.append("scope_description")
        if category_in_payload and payload.category_id != control.category_id:
            control.category_id = payload.category_id
            changed.append("category_id")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_CONTROL_UPDATED,
                resource_type="compliance_control",
                resource_id=str(control.id),
                before_state=before_state,
                after_state=control_audit_state(control),
                changed_fields=sorted(changed),
                # Same category pointer the create event carries, so a
                # moved control stays traceable on both ends (Ruling 18).
                metadata={
                    "category_id": (
                        str(control.category_id) if control.category_id is not None else None
                    )
                },
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_control(self.db)
        self._log_control("compliance control updated", control, changed)
        return control

    # --- lifecycle --------------------------------------------------------------

    def activate_control(self, control_id: UUID) -> ComplianceControl:
        return self._transition(
            control_id,
            ComplianceControlStatus.ACTIVE,
            AuditEventType.COMPLIANCE_CONTROL_ACTIVATED,
            "activated",
        )

    def deactivate_control(self, control_id: UUID) -> ComplianceControl:
        return self._transition(
            control_id,
            ComplianceControlStatus.INACTIVE,
            AuditEventType.COMPLIANCE_CONTROL_DEACTIVATED,
            "deactivated",
        )

    def retire_control(self, control_id: UUID) -> ComplianceControl:
        return self._transition(
            control_id,
            ComplianceControlStatus.RETIRED,
            AuditEventType.COMPLIANCE_CONTROL_RETIRED,
            "retired",
        )

    def _transition(
        self,
        control_id: UUID,
        target: ComplianceControlStatus,
        event_type: AuditEventType,
        verb: str,
    ) -> ComplianceControl:
        control = self._control_entity(control_id)
        if target not in CONTROL_TRANSITIONS[control.status]:
            raise InvalidComplianceControlStatusError(
                f"control '{control_id}' cannot move to '{target}' from '{control.status}'"
            )

        before_state = control_audit_state(control)
        control.status = target.value
        self.audit.record_event(
            event_type=event_type,
            resource_type="compliance_control",
            resource_id=str(control.id),
            before_state=before_state,
            after_state=control_audit_state(control),
            changed_fields=["status"],
        )
        repository.commit_control(self.db)
        self._log_control(f"compliance control {verb}", control, ["status"])
        return control

    # --- helpers ---------------------------------------------------------------

    def _control_entity(self, control_id: UUID) -> ComplianceControl:
        control = repository.get_control(self.db, self.tenant_id, control_id)
        if control is None:
            raise ComplianceControlNotFoundError(f"control '{control_id}' not found")
        return control

    def _require_category(self, category_id: UUID) -> ComplianceControlCategory:
        category = repository.get_control_category(self.db, self.tenant_id, category_id)
        if category is None:
            # Constant message: unknown and cross-tenant references are
            # indistinguishable (Ruling 11's sibling for payload refs).
            raise InvalidComplianceControlCategoryError(
                "control category does not exist in this organization"
            )
        return category

    def _log_control(
        self,
        message: str,
        control: ComplianceControl,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_control_id": str(control.id),
                "tenant_id": str(self.tenant_id),
                "code": control.code,
                "status": control.status,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )

    def _category_entity(self, category_id: UUID) -> ComplianceControlCategory:
        category = repository.get_control_category(self.db, self.tenant_id, category_id)
        if category is None:
            raise ComplianceControlCategoryNotFoundError(
                f"control category '{category_id}' not found"
            )
        return category

    def _log_category(
        self,
        message: str,
        category: ComplianceControlCategory,
        changed: Sequence[str],
    ) -> None:
        self._log_category_values(
            message,
            category_id=category.id,
            code=category.code,
            changed=changed,
        )

    def _log_category_values(
        self,
        message: str,
        *,
        category_id: UUID,
        code: str,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_control_category_id": str(category_id),
                "tenant_id": str(self.tenant_id),
                "code": code,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )


class ComplianceControlMappingService:
    """RF-06 control ↔ requirement mapping (spec §14–§18, §30–§32).

    Same authorization shape as the other compliance services: tenant
    isolation plus validation (Ruling 3). A mapping may only be created
    while neither side is retired (Ruling 11 for the control, spec §42.4
    for the requirement) — a draft control maps fine because the
    recommended order is create → map → activate (spec §49).
    """

    def __init__(
        self,
        db: Session,
        tenant_id: UUID,
        request_id: str | None = None,
        actor: str | None = None,
        source: str = "api",
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.request_id = request_id
        self.actor = actor
        self.audit = AuditService(db, tenant_id, request_id=request_id, actor=actor, source=source)

    # --- create ----------------------------------------------------------------

    def create_mapping(
        self,
        control_id: UUID,
        payload: ComplianceControlRequirementMappingCreate,
    ) -> ComplianceControlRequirementMapping:
        control = self._control_entity(control_id)
        if control.status == ComplianceControlStatus.RETIRED.value:
            raise InvalidComplianceControlStatusError(
                f"control '{control_id}' is retired and cannot be mapped"
            )
        requirement = self._requirement_entity(payload.requirement_id)
        if requirement.status == ComplianceRequirementStatus.RETIRED.value:
            raise InvalidComplianceRequirementStatusError(
                f"requirement '{payload.requirement_id}' is retired and cannot be mapped"
            )
        if (
            repository.find_control_requirement_mapping(
                self.db, self.tenant_id, control_id, payload.requirement_id
            )
            is not None
        ):
            raise DuplicateComplianceControlRequirementMappingError(
                f"control '{control_id}' is already mapped to requirement "
                f"'{payload.requirement_id}'"
            )

        mapping = repository.create_control_requirement_mapping(
            self.db,
            id=uuid4(),
            tenant_id=self.tenant_id,
            control_id=control_id,
            requirement_id=payload.requirement_id,
            mapping_type=payload.mapping_type.value,
            coverage=payload.coverage.value,
            rationale=payload.rationale,
            created_by=self.actor,
        )
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_CONTROL_REQUIREMENT_MAPPED,
            resource_type="compliance_control_requirement_mapping",
            resource_id=str(mapping.id),
            after_state=control_requirement_mapping_audit_state(mapping),
            metadata=self._mapping_metadata(mapping),
        )
        repository.commit_control_requirement_mapping(self.db)
        self._log_mapping("compliance control requirement mapped", mapping, ["created"])
        return mapping

    # --- read ------------------------------------------------------------------

    def get_mapping(self, mapping_id: UUID) -> ComplianceControlRequirementMapping:
        return self._mapping_entity(mapping_id)

    def list_control_mappings(
        self,
        control_id: UUID,
        filters: ComplianceControlRequirementMappingFilter,
    ) -> tuple[list, int]:
        # The control is the choke point: an unknown or foreign control
        # is the same 404 before any page is built.
        self._control_entity(control_id)
        return repository.list_control_mappings(
            self.db, self.tenant_id, control_id, filters
        )

    def list_requirement_mappings(
        self,
        requirement_id: UUID,
        filters: ComplianceRequirementControlFilter,
    ) -> tuple[list, int]:
        self._requirement_entity(requirement_id)
        return repository.list_requirement_mappings(
            self.db, self.tenant_id, requirement_id, filters
        )

    def requirement_coverage(self, requirement_id: UUID) -> dict:
        """The spec §25 mapping-coverage rollup for one requirement.

        Counts every mapping row, then applies ``rollup_requirement_coverage``
        (Ruling 12) — read-time only, never persisted, and never phrased as
        a compliance verdict (spec §25/§37).
        """
        self._requirement_entity(requirement_id)
        counts = repository.requirement_mapping_counts(
            self.db, self.tenant_id, [requirement_id]
        ).get(
            requirement_id,
            {"total": 0, "primary": 0, "supporting": 0, "full": 0, "partial": 0},
        )
        return {
            "mapped_control_count": counts["total"],
            "primary_control_count": counts["primary"],
            "supporting_control_count": counts["supporting"],
            "full_coverage_count": counts["full"],
            "partial_coverage_count": counts["partial"],
            "coverage": rollup_requirement_coverage(counts),
        }

    def get_coverage_metrics(self) -> dict[str, int]:
        """The six RF-06 overview numbers (spec §37, Ruling 15)."""
        return repository.coverage_metrics(self.db, self.tenant_id)

    # --- update ----------------------------------------------------------------

    def update_mapping(
        self,
        mapping_id: UUID,
        payload: ComplianceControlRequirementMappingUpdate,
    ) -> ComplianceControlRequirementMapping:
        mapping = self._mapping_entity(mapping_id)

        before_state = control_requirement_mapping_audit_state(mapping)
        changed: list[str] = []
        if payload.mapping_type is not None and payload.mapping_type.value != mapping.mapping_type:
            mapping.mapping_type = payload.mapping_type.value
            changed.append("mapping_type")
        if payload.coverage is not None and payload.coverage.value != mapping.coverage:
            mapping.coverage = payload.coverage.value
            changed.append("coverage")
        # Ruling 9: the rationale is nullable, so an explicit null clears
        # it while an omitted key leaves the stored value alone.
        if "rationale" in payload.model_fields_set and payload.rationale != mapping.rationale:
            mapping.rationale = payload.rationale
            changed.append("rationale")

        if changed:
            self.audit.record_event(
                event_type=AuditEventType.COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_UPDATED,
                resource_type="compliance_control_requirement_mapping",
                resource_id=str(mapping.id),
                before_state=before_state,
                after_state=control_requirement_mapping_audit_state(mapping),
                changed_fields=sorted(changed),
                metadata=self._mapping_metadata(mapping),
            )
        # A no-op PATCH still commits (RF-04 behavior) but leaves no event.
        repository.commit_control_requirement_mapping(self.db)
        self._log_mapping(
            "compliance control requirement mapping updated", mapping, changed
        )
        return mapping

    # --- delete ----------------------------------------------------------------

    def delete_mapping(self, mapping_id: UUID) -> None:
        mapping = self._mapping_entity(mapping_id)

        # Capture the projection and stage the event before the row
        # disappears, so both ride the same transaction (spec §45).
        before_state = control_requirement_mapping_audit_state(mapping)
        metadata = self._mapping_metadata(mapping)
        control_id = mapping.control_id
        requirement_id = mapping.requirement_id
        mapping_type = mapping.mapping_type
        coverage = mapping.coverage
        self.audit.record_event(
            event_type=AuditEventType.COMPLIANCE_CONTROL_REQUIREMENT_UNMAPPED,
            resource_type="compliance_control_requirement_mapping",
            resource_id=str(mapping_id),
            before_state=before_state,
            metadata=metadata,
        )
        repository.delete_control_requirement_mapping(self.db, mapping)
        repository.commit_control_requirement_mapping(self.db)
        self._log_mapping_values(
            "compliance control requirement unmapped",
            mapping_id=mapping_id,
            control_id=control_id,
            requirement_id=requirement_id,
            mapping_type=mapping_type,
            coverage=coverage,
            changed=["deleted"],
        )

    # --- helpers ---------------------------------------------------------------

    def _mapping_entity(self, mapping_id: UUID) -> ComplianceControlRequirementMapping:
        mapping = repository.get_control_requirement_mapping(
            self.db, self.tenant_id, mapping_id
        )
        if mapping is None:
            raise ComplianceControlRequirementMappingNotFoundError(
                f"control requirement mapping '{mapping_id}' not found"
            )
        return mapping

    def _control_entity(self, control_id: UUID) -> ComplianceControl:
        control = repository.get_control(self.db, self.tenant_id, control_id)
        if control is None:
            raise ComplianceControlNotFoundError(f"control '{control_id}' not found")
        return control

    def _requirement_entity(self, requirement_id: UUID) -> ComplianceRequirement:
        requirement = repository.get_requirement(
            self.db, self.tenant_id, requirement_id
        )
        if requirement is None:
            raise ComplianceRequirementNotFoundError(
                f"requirement '{requirement_id}' not found"
            )
        return requirement

    @staticmethod
    def _mapping_metadata(mapping: ComplianceControlRequirementMapping) -> dict:
        # Spec §40: every mapping event carries enough to reconstruct
        # the pair and its classification.
        return {
            "control_id": str(mapping.control_id),
            "requirement_id": str(mapping.requirement_id),
            "mapping_type": mapping.mapping_type,
            "coverage": mapping.coverage,
        }

    def _log_mapping(
        self,
        message: str,
        mapping: ComplianceControlRequirementMapping,
        changed: Sequence[str],
    ) -> None:
        self._log_mapping_values(
            message,
            mapping_id=mapping.id,
            control_id=mapping.control_id,
            requirement_id=mapping.requirement_id,
            mapping_type=mapping.mapping_type,
            coverage=mapping.coverage,
            changed=changed,
        )

    def _log_mapping_values(
        self,
        message: str,
        *,
        mapping_id: UUID,
        control_id: UUID,
        requirement_id: UUID,
        mapping_type: str,
        coverage: str,
        changed: Sequence[str],
    ) -> None:
        logger.info(
            message,
            extra={
                "compliance_control_requirement_mapping_id": str(mapping_id),
                "tenant_id": str(self.tenant_id),
                "control_id": str(control_id),
                "requirement_id": str(requirement_id),
                "mapping_type": mapping_type,
                "coverage": coverage,
                "changed_fields": changed,
                "request_id": self.request_id,
            },
        )
