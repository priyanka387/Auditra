"""Domain errors for RF-05 compliance framework operations."""

from app.modules.model_inventory.domain.errors import DomainError


class ComplianceError(DomainError):
    """Base error for Compliance (RF-05) operations — also the mapped
    target for stray IntegrityErrors."""

    code = "COMPLIANCE_ERROR"
    http_status = 400


class ComplianceFrameworkNotFoundError(ComplianceError):
    """Unknown and cross-tenant framework ids raise the same 404 so the
    response never leaks whether another organization holds a framework."""

    code = "COMPLIANCE_FRAMEWORK_NOT_FOUND"
    http_status = 404


class DuplicateComplianceFrameworkError(ComplianceError):
    """A framework code already exists in the tenant (spec §4)."""

    code = "COMPLIANCE_FRAMEWORK_DUPLICATE"
    http_status = 409


class InvalidComplianceFrameworkStatusError(ComplianceError):
    """The requested framework status transition is not in the state
    machine (Ruling 6): terminals are immutable."""

    code = "COMPLIANCE_FRAMEWORK_STATUS_INVALID"
    http_status = 409


class ComplianceFrameworkVersionNotFoundError(ComplianceError):
    """Unknown and cross-tenant framework-version ids raise the same 404."""

    code = "COMPLIANCE_FRAMEWORK_VERSION_NOT_FOUND"
    http_status = 404


class DuplicateComplianceFrameworkVersionError(ComplianceError):
    """A version label already exists for the framework (spec §5)."""

    code = "COMPLIANCE_FRAMEWORK_VERSION_DUPLICATE"
    http_status = 409


class InvalidComplianceFrameworkVersionStatusError(ComplianceError):
    """The requested framework-version status transition is not in the
    state machine (Ruling 6)."""

    code = "COMPLIANCE_FRAMEWORK_VERSION_STATUS_INVALID"
    http_status = 409


class ComplianceRequirementSectionNotFoundError(ComplianceError):
    """Unknown and cross-tenant requirement-section ids raise the same 404."""

    code = "COMPLIANCE_REQUIREMENT_SECTION_NOT_FOUND"
    http_status = 404


class DuplicateComplianceRequirementSectionError(ComplianceError):
    """A section code already exists in the framework version (spec §6)."""

    code = "COMPLIANCE_REQUIREMENT_SECTION_DUPLICATE"
    http_status = 409


class ComplianceRequirementSectionNotEmptyError(ComplianceError):
    """A section still holds requirements or child sections and cannot be
    deleted (spec §6)."""

    code = "COMPLIANCE_REQUIREMENT_SECTION_NOT_EMPTY"
    http_status = 409


class InvalidComplianceRequirementSectionError(ComplianceError):
    """Section rejected: parent/section belongs to another framework
    version's scope, or the move would create a cycle (spec §6)."""

    code = "COMPLIANCE_REQUIREMENT_SECTION_INVALID"
    http_status = 400


class ComplianceRequirementNotFoundError(ComplianceError):
    """Unknown and cross-tenant requirement ids raise the same 404."""

    code = "COMPLIANCE_REQUIREMENT_NOT_FOUND"
    http_status = 404


class DuplicateComplianceRequirementError(ComplianceError):
    """A requirement code already exists in the framework version (spec §7)."""

    code = "COMPLIANCE_REQUIREMENT_DUPLICATE"
    http_status = 409


class InvalidComplianceRequirementStatusError(ComplianceError):
    """The requested requirement status transition is not in the state
    machine (Ruling 6)."""

    code = "COMPLIANCE_REQUIREMENT_STATUS_INVALID"
    http_status = 409


class InvalidComplianceQueryError(ComplianceError):
    """A list-endpoint query parameter is not supported (all four list
    endpoints)."""

    code = "COMPLIANCE_QUERY_INVALID"
    http_status = 400
