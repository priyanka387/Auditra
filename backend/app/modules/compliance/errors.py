"""Domain errors for RF-05 compliance framework and RF-06 control operations."""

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


# --- RF-06 control management ---------------------------------------------


class ComplianceControlNotFoundError(ComplianceError):
    """Unknown and cross-tenant control ids raise the same 404 so the
    response never leaks whether another organization holds a control."""

    code = "COMPLIANCE_CONTROL_NOT_FOUND"
    http_status = 404


class DuplicateComplianceControlError(ComplianceError):
    """A control code already exists in the tenant (spec §10)."""

    code = "COMPLIANCE_CONTROL_DUPLICATE"
    http_status = 409


class InvalidComplianceControlStatusError(ComplianceError):
    """The requested control status transition is not in the state
    machine (Ruling 6): retired is terminal."""

    code = "COMPLIANCE_CONTROL_STATUS_INVALID"
    http_status = 409


class ComplianceControlCategoryNotFoundError(ComplianceError):
    """Unknown and cross-tenant control-category ids raise the same 404."""

    code = "COMPLIANCE_CONTROL_CATEGORY_NOT_FOUND"
    http_status = 404


class DuplicateComplianceControlCategoryError(ComplianceError):
    """A category code already exists in the tenant (spec §12)."""

    code = "COMPLIANCE_CONTROL_CATEGORY_DUPLICATE"
    http_status = 409


class ComplianceControlCategoryNotEmptyError(ComplianceError):
    """A category still holds controls and cannot be deleted (spec §13)."""

    code = "COMPLIANCE_CONTROL_CATEGORY_NOT_EMPTY"
    http_status = 409


class InvalidComplianceControlCategoryError(ComplianceError):
    """The payload's category reference is nonexistent or belongs to
    another tenant (spec §14) — a 400, not a 404, because the client
    supplied the bad reference."""

    code = "COMPLIANCE_CONTROL_CATEGORY_INVALID"
    http_status = 400


class ComplianceControlRequirementMappingNotFoundError(ComplianceError):
    """Unknown and cross-tenant mapping ids raise the same 404."""

    code = "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_NOT_FOUND"
    http_status = 404


class DuplicateComplianceControlRequirementMappingError(ComplianceError):
    """The control↔requirement pair is already mapped for the tenant
    (spec §17)."""

    code = "COMPLIANCE_CONTROL_REQUIREMENT_MAPPING_DUPLICATE"
    http_status = 409
