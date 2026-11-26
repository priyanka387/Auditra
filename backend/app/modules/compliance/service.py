"""Compliance Framework service (RF-05): CRUD, lifecycle, tenant isolation, audit.

Follows the RF-01/RF-03/RF-04 pattern: tenant-scoped entity lookups
(unknown and cross-tenant ids are indistinguishable 404s), the state
machine validated *before* any mutation, governance events staged with
``AuditService.record_event`` in the same transaction, then a single
commit. Duplicate framework codes are pre-checked and race-safe via the
repository's IntegrityError fallback (Ruling 5).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.modules.audit.enums import AuditEventType
from app.modules.audit.service import AuditService
from app.modules.compliance import repository
from app.modules.compliance.enums import FRAMEWORK_TRANSITIONS, ComplianceFrameworkStatus
from app.modules.compliance.errors import (
    ComplianceFrameworkNotFoundError,
    DuplicateComplianceFrameworkError,
    InvalidComplianceFrameworkStatusError,
)
from app.modules.compliance.models import ComplianceFramework
from app.modules.compliance.schemas import (
    ComplianceFrameworkCreate,
    ComplianceFrameworkFilter,
    ComplianceFrameworkUpdate,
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
