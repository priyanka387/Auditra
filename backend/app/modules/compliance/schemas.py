"""Pydantic schemas for RF-05 compliance frameworks & requirements.

Validation follows the RF-01/RF-04 conventions: ``extra="forbid"`` on
every input payload so out-of-scope fields (lifecycle ``status`` on
create/update, client-supplied ``tenant_id``/``organization_id``) cannot
sneak in, code fields are trimmed and upper-cased, blank optional text
becomes ``None``, payload date pairs must not contradict each other, and
response timestamps must be timezone-aware.

Deliberately absent from create payloads: framework ``status`` (always
``draft``, Ruling 6) and requirement ``applicability``/``status``
(assigned through their dedicated workflows, Ruling 8). A
``not_applicable`` requirement always carries a non-blank reason
(spec §19).

RF-06 (control management) follows the same conventions: control
``status`` is absent from create/update payloads and moves only through
its state machine (Rulings 6/8), ``owner`` is free text rather than a
user id (Ruling 4), and update payloads use fields-set semantics so an
explicit ``null`` clears a nullable field (Ruling 9).
"""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.compliance.enums import (
    ComplianceControlFrequency,
    ComplianceControlImplementationType,
    ComplianceControlMappingCoverage,
    ComplianceControlMappingType,
    ComplianceControlStatus,
    ComplianceControlType,
    ComplianceFrameworkStatus,
    ComplianceFrameworkType,
    ComplianceFrameworkVersionStatus,
    ComplianceRequirementApplicability,
    ComplianceRequirementPriority,
    ComplianceRequirementStatus,
)

MAX_NAME = 255
MAX_CODE = 64
MAX_DESCRIPTION = 10000
MAX_PUBLISHER = 255
MAX_WEBSITE_URL = 500
MAX_VERSION = 64
MAX_REQUIREMENT_TEXT = 50000
MAX_SEARCH = 255


def _strip_or_none(value: object) -> object:
    """Blank optional text means 'unset', not an empty label."""
    if isinstance(value, str):
        stripped = value.strip()
        return None if stripped == "" else stripped
    return value


def _strip_text(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    return value


def _normalize_code(value: object) -> object:
    """Codes are case-insensitive identifiers: trim and upper-case."""
    if isinstance(value, str):
        return value.strip().upper()
    return value


def _lower_enum(value: object) -> object:
    """Enum inputs are case-insensitive at parse and stored lower-case."""
    if isinstance(value, str):
        return value.strip().lower()
    return value


class ComplianceFrameworkCreate(BaseModel):
    """Create a compliance framework (spec §4).

    ``status`` is intentionally absent: every framework starts at
    ``draft`` and moves through the state machine (Ruling 6).
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_NAME)
    code: str = Field(min_length=1, max_length=MAX_CODE)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    publisher: str | None = Field(default=None, max_length=MAX_PUBLISHER)
    framework_type: ComplianceFrameworkType
    website_url: str | None = Field(default=None, max_length=MAX_WEBSITE_URL)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_framework_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("framework_type", mode="before")
    @classmethod
    def _lower_framework_type(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("description", "publisher", "website_url", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceFrameworkUpdate(BaseModel):
    """Partial framework update — ``status`` moves only through the
    state machine (Ruling 16)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    publisher: str | None = Field(default=None, max_length=MAX_PUBLISHER)
    framework_type: ComplianceFrameworkType | None = None
    website_url: str | None = Field(default=None, max_length=MAX_WEBSITE_URL)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_framework_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("framework_type", mode="before")
    @classmethod
    def _lower_framework_type(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("description", "publisher", "website_url", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceFrameworkVersionCreate(BaseModel):
    """Create a dated version of a framework (spec §5).

    Dates are optional, but a payload pair must not contradict itself:
    ``release_date <= effective_date`` and
    ``effective_date <= retirement_date`` (spec §39).
    """

    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1, max_length=MAX_VERSION)
    release_date: date | None = None
    effective_date: date | None = None
    retirement_date: date | None = None
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("version", mode="before")
    @classmethod
    def _strip_version(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)

    @model_validator(mode="after")
    def _check_dates(self) -> "ComplianceFrameworkVersionCreate":
        if (
            self.release_date is not None
            and self.effective_date is not None
            and self.release_date > self.effective_date
        ):
            raise ValueError("release_date must be on or before effective_date")
        if (
            self.effective_date is not None
            and self.retirement_date is not None
            and self.effective_date > self.retirement_date
        ):
            raise ValueError("effective_date must be on or before retirement_date")
        return self


class ComplianceFrameworkVersionUpdate(BaseModel):
    """Partial version update — the ``version`` label and ``status`` are
    never editable here (Ruling 16)."""

    model_config = ConfigDict(extra="forbid")

    release_date: date | None = None
    effective_date: date | None = None
    retirement_date: date | None = None
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)

    @model_validator(mode="after")
    def _check_dates(self) -> "ComplianceFrameworkVersionUpdate":
        if (
            self.release_date is not None
            and self.effective_date is not None
            and self.release_date > self.effective_date
        ):
            raise ValueError("release_date must be on or before effective_date")
        if (
            self.effective_date is not None
            and self.retirement_date is not None
            and self.effective_date > self.retirement_date
        ):
            raise ValueError("effective_date must be on or before retirement_date")
        return self


class ComplianceRequirementSectionCreate(BaseModel):
    """Create a node in a framework version's section tree (spec §6)."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=MAX_CODE)
    name: str = Field(min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    sort_order: int = 0
    parent_section_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_section_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceRequirementSectionUpdate(BaseModel):
    """Partial section update. ``parent_section_id`` is applied with
    fields-set semantics by the service, so an explicit ``null`` moves
    the node to the root (Ruling 16)."""

    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    sort_order: int | None = None
    parent_section_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_section_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceRequirementCreate(BaseModel):
    """Create a requirement within a framework version (spec §7).

    ``applicability`` and ``status`` are intentionally absent: they are
    assigned through their dedicated workflows (Ruling 8).
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=MAX_CODE)
    title: str = Field(min_length=1, max_length=MAX_NAME)
    requirement_text: str = Field(min_length=1, max_length=MAX_REQUIREMENT_TEXT)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    guidance: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    priority: ComplianceRequirementPriority = ComplianceRequirementPriority.MEDIUM
    section_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_requirement_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("priority", mode="before")
    @classmethod
    def _lower_priority(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("title", "requirement_text", mode="before")
    @classmethod
    def _strip_required_text(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", "guidance", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceRequirementUpdate(BaseModel):
    """Partial requirement update — ``status`` and applicability fields
    have their own endpoints (Ruling 16)."""

    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    title: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    requirement_text: str | None = Field(
        default=None, min_length=1, max_length=MAX_REQUIREMENT_TEXT
    )
    guidance: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    priority: ComplianceRequirementPriority | None = None
    section_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_requirement_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("priority", mode="before")
    @classmethod
    def _lower_priority(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("title", "requirement_text", mode="before")
    @classmethod
    def _strip_required_text(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", "guidance", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceRequirementApplicabilityUpdate(BaseModel):
    """Set whether a requirement applies to the organization (spec §8).

    ``not_applicable`` always explains why (spec §19).
    """

    model_config = ConfigDict(extra="forbid")

    applicability: ComplianceRequirementApplicability
    applicability_reason: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("applicability", mode="before")
    @classmethod
    def _lower_applicability(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("applicability_reason", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)

    @model_validator(mode="after")
    def _require_reason_when_not_applicable(
        self,
    ) -> "ComplianceRequirementApplicabilityUpdate":
        if (
            self.applicability == ComplianceRequirementApplicability.NOT_APPLICABLE
            and self.applicability_reason is None
        ):
            raise ValueError("applicability_reason is required when not_applicable")
        return self


# --- responses ---------------------------------------------------------------


class ComplianceFrameworkVersionSummary(BaseModel):
    """Version row embedded in a framework detail response (spec §5)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: str
    effective_date: date | None = None
    status: ComplianceFrameworkVersionStatus
    requirement_count: int


class ComplianceFrameworkResponse(BaseModel):
    """A framework with derived counters. ``versions`` is populated on
    detail responses only."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    code: str
    description: str | None = None
    publisher: str | None = None
    framework_type: ComplianceFrameworkType
    status: ComplianceFrameworkStatus
    website_url: str | None = None
    created_by: str | None = None
    current_version: str | None = None
    requirement_count: int = 0
    applicable_count: int = 0
    under_review_count: int = 0
    not_applicable_count: int = 0
    retired_count: int = 0
    # RF-06 (Ruling 16): control-mapping coverage — detail responses only
    mapped_requirement_count: int = 0
    unmapped_requirement_count: int = 0
    versions: list[ComplianceFrameworkVersionSummary] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceFrameworkVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    framework_id: UUID
    version: str
    release_date: date | None = None
    effective_date: date | None = None
    retirement_date: date | None = None
    status: ComplianceFrameworkVersionStatus
    description: str | None = None
    created_by: str | None = None
    requirement_count: int = 0
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceRequirementSectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    framework_version_id: UUID
    parent_section_id: UUID | None
    code: str
    name: str
    description: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceRequirementResponse(BaseModel):
    """A requirement with derived labels populated on detail responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    framework_version_id: UUID
    section_id: UUID | None
    code: str
    title: str
    description: str | None = None
    requirement_text: str
    guidance: str | None = None
    priority: ComplianceRequirementPriority
    status: ComplianceRequirementStatus
    applicability: ComplianceRequirementApplicability
    applicability_reason: str | None = None
    created_by: str | None = None
    framework_name: str | None = None
    framework_code: str | None = None
    framework_version: str | None = None
    section_code: str | None = None
    section_name: str | None = None
    # RF-06 (Ruling 16): how controls cover this requirement
    mapped_control_count: int = 0
    primary_control_count: int = 0
    supporting_control_count: int = 0
    full_coverage_count: int = 0
    partial_coverage_count: int = 0
    coverage: str = "unmapped"
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceOverviewResponse(BaseModel):
    """Compliance dashboard numbers (spec §35) — data only, no UI."""

    model_config = ConfigDict(extra="forbid")

    active_frameworks: int = 0
    active_framework_versions: int = 0
    total_requirements: int = 0
    applicable_requirements: int = 0
    under_review_requirements: int = 0
    not_applicable_requirements: int = 0
    # RF-06 (Ruling 15): control coverage rollup
    total_controls: int = 0
    active_controls: int = 0
    mapped_requirements: int = 0
    unmapped_requirements: int = 0
    partially_covered_requirements: int = 0
    controls_without_mappings: int = 0


# --- list wrappers -----------------------------------------------------------


class ComplianceFrameworkListResponse(BaseModel):
    items: list[ComplianceFrameworkResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceFrameworkVersionListResponse(BaseModel):
    items: list[ComplianceFrameworkVersionResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceRequirementSectionListResponse(BaseModel):
    items: list[ComplianceRequirementSectionResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceRequirementListResponse(BaseModel):
    items: list[ComplianceRequirementResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


# --- filters -----------------------------------------------------------------


class ComplianceFrameworkFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    framework_type: ComplianceFrameworkType | None = None
    status: ComplianceFrameworkStatus | None = None
    publisher: str | None = Field(default=None, max_length=MAX_PUBLISHER)
    search: str | None = Field(default=None, max_length=MAX_SEARCH)
    sort_by: str = "created_at"
    sort_order: str = "desc"

    @field_validator("framework_type", "status", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceFrameworkVersionFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    status: ComplianceFrameworkVersionStatus | None = None
    sort_by: str = "created_at"
    sort_order: str = "desc"

    @field_validator("status", mode="before")
    @classmethod
    def _lower_status(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceRequirementSectionFilter(BaseModel):
    """Pagination only: the section tree has no user-facing sort order
    beyond the stored ``sort_order`` (Ruling 15)."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    parent_section_id: UUID | None = None


class ComplianceRequirementFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    section_id: UUID | None = None
    status: ComplianceRequirementStatus | None = None
    applicability: ComplianceRequirementApplicability | None = None
    priority: ComplianceRequirementPriority | None = None
    code: str | None = Field(default=None, max_length=MAX_CODE)
    search: str | None = Field(default=None, max_length=MAX_SEARCH)
    sort_by: str = "code"
    sort_order: str = "asc"

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_filter_code(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().upper()
            if normalized == "":
                raise ValueError("code must not be blank")
            return normalized
        return value

    @field_validator("status", "applicability", "priority", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


# --- RF-06 control management inputs ----------------------------------------


class ComplianceControlCreate(BaseModel):
    """Create a control (spec §10).

    ``status`` is intentionally absent (always ``draft``, Ruling 8) and
    ``owner`` is free text rather than a user id (Ruling 4). ``code`` is
    the tenant-unique short identifier (spec §41).
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=MAX_CODE)
    name: str = Field(min_length=1, max_length=MAX_NAME)
    objective: str = Field(min_length=1, max_length=MAX_DESCRIPTION)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    control_type: ComplianceControlType = ComplianceControlType.PREVENTIVE
    implementation_type: ComplianceControlImplementationType = (
        ComplianceControlImplementationType.MANUAL
    )
    frequency: ComplianceControlFrequency | None = None
    owner: str | None = Field(default=None, max_length=MAX_NAME)
    scope_description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    category_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_control_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", "objective", mode="before")
    @classmethod
    def _strip_required_text(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", "owner", "scope_description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)

    @field_validator("control_type", "implementation_type", "frequency", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceControlUpdate(BaseModel):
    """Partial control update — ``status`` moves only through the state
    machine (Ruling 6), and nullable fields are applied with fields-set
    semantics so an explicit ``null`` clears them (Ruling 9)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    objective: str | None = Field(default=None, min_length=1, max_length=MAX_DESCRIPTION)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    control_type: ComplianceControlType | None = None
    implementation_type: ComplianceControlImplementationType | None = None
    frequency: ComplianceControlFrequency | None = None
    owner: str | None = Field(default=None, max_length=MAX_NAME)
    scope_description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    category_id: UUID | None = None

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_control_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", "objective", mode="before")
    @classmethod
    def _strip_required_text(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", "owner", "scope_description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)

    @field_validator("control_type", "implementation_type", "frequency", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceControlCategoryCreate(BaseModel):
    """Create a tenant control category (spec §12) — structure only, so
    no ``created_by`` (spec §13)."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=MAX_CODE)
    name: str = Field(min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_category_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceControlCategoryUpdate(BaseModel):
    """Partial category update — ``control_count`` is derived, never an
    input."""

    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("code", mode="before")
    @classmethod
    def _normalize_category_code(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceControlRequirementMappingCreate(BaseModel):
    """Map a control to a requirement (spec §30).

    The direction pair (control↔requirement) is fixed by the route, so
    only the classification is payload: omitted fields default to the
    straightforward ``primary``/``full`` mapping.
    """

    model_config = ConfigDict(extra="forbid")

    requirement_id: UUID
    mapping_type: ComplianceControlMappingType = ComplianceControlMappingType.PRIMARY
    coverage: ComplianceControlMappingCoverage = ComplianceControlMappingCoverage.FULL
    rationale: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("mapping_type", "coverage", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("rationale", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


class ComplianceControlRequirementMappingUpdate(BaseModel):
    """Partial mapping update — the only updatable fields are the
    classification and the rationale (spec §18); the mapped pair itself
    is immutable."""

    model_config = ConfigDict(extra="forbid")

    mapping_type: ComplianceControlMappingType | None = None
    coverage: ComplianceControlMappingCoverage | None = None
    rationale: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("mapping_type", "coverage", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)

    @field_validator("rationale", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return _strip_or_none(value)


# --- RF-06 control management responses --------------------------------------


class ComplianceControlResponse(BaseModel):
    """A control with derived category labels and mapping counters.

    ``category_code``/``category_name``/``mapped_requirements`` appear on
    list and detail responses (§35); the detail-only counters
    (``primary_mappings``/``supporting_mappings``/``frameworks_covered``,
    §27) stay at their defaults on list rows.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    description: str | None = None
    objective: str
    control_type: ComplianceControlType
    implementation_type: ComplianceControlImplementationType
    status: ComplianceControlStatus
    owner: str | None = None
    frequency: ComplianceControlFrequency | None = None
    scope_description: str | None = None
    category_id: UUID | None = None
    created_by: str | None = None
    category_code: str | None = None
    category_name: str | None = None
    mapped_requirements: int = 0
    primary_mappings: int = 0
    supporting_mappings: int = 0
    frameworks_covered: int = 0
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceControlCategoryResponse(BaseModel):
    """A category with its derived control count (§44 UX)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    description: str | None = None
    control_count: int = 0
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceControlRequirementMappingResponse(BaseModel):
    """A control↔requirement mapping with direction-dependent labels.

    Control-centric responses carry ``requirement_*``/``framework_*``
    labels; requirement-centric responses carry ``control_*`` labels.
    The route builder fills the relevant set (RF-05 label pattern); the
    unused side stays ``None``.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    control_id: UUID
    requirement_id: UUID
    mapping_type: ComplianceControlMappingType
    coverage: ComplianceControlMappingCoverage
    rationale: str | None = None
    created_by: str | None = None
    # control-centric labels
    requirement_code: str | None = None
    requirement_title: str | None = None
    requirement_status: str | None = None
    framework_id: UUID | None = None
    framework_code: str | None = None
    framework_name: str | None = None
    framework_version: str | None = None
    # requirement-centric labels
    control_code: str | None = None
    control_name: str | None = None
    control_type: str | None = None
    control_status: str | None = None
    control_owner: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return value


class ComplianceRequirementCoverageItem(BaseModel):
    """One requirement's control-coverage row (Ruling 12: ``coverage`` is
    ``unmapped`` | ``partial`` | ``full``)."""

    model_config = ConfigDict(from_attributes=True)

    requirement_id: UUID
    requirement_code: str
    requirement_title: str
    requirement_status: str
    framework_id: UUID
    framework_code: str | None = None
    framework_name: str | None = None
    framework_version: str | None = None
    mapped_controls: int = 0
    primary_controls: int = 0
    supporting_controls: int = 0
    coverage: str = "unmapped"


# --- RF-06 list wrappers ------------------------------------------------------


class ComplianceControlListResponse(BaseModel):
    items: list[ComplianceControlResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceControlCategoryListResponse(BaseModel):
    items: list[ComplianceControlCategoryResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceControlRequirementMappingListResponse(BaseModel):
    items: list[ComplianceControlRequirementMappingResponse]
    page: int
    page_size: int
    total: int
    total_pages: int


class ComplianceRequirementCoverageListResponse(BaseModel):
    items: list[ComplianceRequirementCoverageItem]
    page: int
    page_size: int
    total: int
    total_pages: int


# --- RF-06 filters -------------------------------------------------------------


class ComplianceControlFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    category_id: UUID | None = None
    status: ComplianceControlStatus | None = None
    control_type: ComplianceControlType | None = None
    implementation_type: ComplianceControlImplementationType | None = None
    frequency: ComplianceControlFrequency | None = None
    owner: str | None = Field(default=None, max_length=MAX_NAME)
    framework_id: UUID | None = None
    search: str | None = Field(default=None, max_length=MAX_SEARCH)
    sort_by: str = "created_at"
    sort_order: str = "desc"

    @field_validator("status", "control_type", "implementation_type", "frequency", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceControlCategoryFilter(BaseModel):
    """Pagination and sort only: spec §28 defines no category text
    filters."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort_by: str = "created_at"
    sort_order: str = "desc"


class ComplianceControlRequirementMappingFilter(BaseModel):
    """Control-centric mapping list (spec §31): mappings of one control,
    optionally narrowed by framework."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    framework_id: UUID | None = None
    framework_version_id: UUID | None = None
    mapping_type: ComplianceControlMappingType | None = None
    coverage: ComplianceControlMappingCoverage | None = None
    sort_by: str = "created_at"
    sort_order: str = "desc"

    @field_validator("mapping_type", "coverage", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceRequirementControlFilter(BaseModel):
    """Requirement-centric mapping list (spec §32): mappings of one
    requirement — no framework fields, because a requirement belongs to
    exactly one framework version (Ruling 17)."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    mapping_type: ComplianceControlMappingType | None = None
    coverage: ComplianceControlMappingCoverage | None = None
    sort_by: str = "created_at"
    sort_order: str = "desc"

    @field_validator("mapping_type", "coverage", mode="before")
    @classmethod
    def _lower_enums(cls, value: object) -> object:
        return _lower_enum(value)


class ComplianceRequirementCoverageFilter(BaseModel):
    """Requirement coverage rollup (spec §33). ``coverage`` is a plain
    string validated against the three rollup values; an unknown value
    raises a schema ``ValidationError`` (the route surfaces it as 400
    ``COMPLIANCE_QUERY_INVALID``)."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    framework_id: UUID | None = None
    framework_version_id: UUID | None = None
    coverage: str | None = None
    sort_by: str = "code"
    sort_order: str = "asc"

    @field_validator("coverage", mode="before")
    @classmethod
    def _validate_coverage(cls, value: object) -> object:
        value = _lower_enum(value)
        if value is not None and value not in ("unmapped", "partial", "full"):
            raise ValueError("coverage must be one of: unmapped, partial, full")
        return value
