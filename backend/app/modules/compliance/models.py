"""RF-05 compliance framework, version, section and requirement models.

A framework (spec §4) is the external instrument — regulation, standard,
certification, internal policy or contract. Its versions (spec §5) carry
the dated snapshots; requirements (spec §7) belong to a version, are
grouped by an optional self-referencing section tree (spec §6), and
record whether they apply to the organization (spec §8). Nothing here
stores implementation or evidence status — that belongs to later
compliance workflows. Every FK is RESTRICT so published history is never
deleted from under its children.

RF-06 adds controls (spec §10), their optional categories (spec §12) and
the requirement mappings (spec §17) that record how a control satisfies
a requirement.
"""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class ComplianceFramework(Base):
    """One compliance framework an organization tracks (spec §4).

    ``code`` is the tenant-unique short identifier; ``framework_type``
    classifies the instrument and ``status`` follows the draft → active
    → archived lifecycle (Ruling 6).
    """

    __tablename__ = "compliance_frameworks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_compliance_frameworks_tenant_code"),
        CheckConstraint(
            "framework_type IN "
            "('regulatory', 'standard', 'certification', 'internal', 'contractual', 'other')",
            name="ck_compliance_frameworks_type",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name="ck_compliance_frameworks_status",
        ),
        Index("ix_compliance_frameworks_tenant", "tenant_id"),
        Index("ix_compliance_frameworks_tenant_status", "tenant_id", "status"),
        Index("ix_compliance_frameworks_tenant_type", "tenant_id", "framework_type"),
        Index("ix_compliance_frameworks_tenant_publisher", "tenant_id", "publisher"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    name: Mapped[str] = mapped_column(String(255))
    code: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(String(255))
    framework_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    website_url: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceFrameworkVersion(Base):
    """One dated version of a compliance framework (spec §5).

    ``version`` is the human label (e.g. ``"2022"`` or ``"v4.0"``) and is
    unique per framework. ``release_date``, ``effective_date`` and
    ``retirement_date`` are optional but must not contradict each other
    (DB check). The lifecycle is draft → active → retired (Ruling 6).
    """

    __tablename__ = "compliance_framework_versions"
    __table_args__ = (
        UniqueConstraint(
            "framework_id",
            "version",
            name="uq_compliance_framework_versions_framework_version",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_compliance_framework_versions_status",
        ),
        CheckConstraint(
            "(release_date IS NULL OR effective_date IS NULL "
            "OR release_date <= effective_date) "
            "AND (retirement_date IS NULL OR effective_date IS NULL "
            "OR effective_date <= retirement_date)",
            name="ck_compliance_framework_versions_dates",
        ),
        Index("ix_compliance_framework_versions_tenant", "tenant_id"),
        Index("ix_compliance_framework_versions_tenant_framework", "tenant_id", "framework_id"),
        Index("ix_compliance_framework_versions_tenant_status", "tenant_id", "status"),
        Index("ix_compliance_framework_versions_tenant_effective", "tenant_id", "effective_date"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    framework_id: Mapped[UUID] = mapped_column(
        ForeignKey("compliance_frameworks.id", ondelete="RESTRICT")
    )
    version: Mapped[str] = mapped_column(String(64))
    release_date: Mapped[date | None] = mapped_column(Date)
    effective_date: Mapped[date | None] = mapped_column(Date)
    retirement_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceRequirementSection(Base):
    """A node in a framework version's section tree (spec §6).

    Sections group requirements hierarchically through
    ``parent_section_id`` (self-FK, RESTRICT). They deliberately carry no
    ``created_by`` — the spec treats sections as structure, not authored
    content.
    """

    __tablename__ = "compliance_requirement_sections"
    __table_args__ = (
        UniqueConstraint(
            "framework_version_id",
            "code",
            name="uq_compliance_requirement_sections_version_code",
        ),
        Index("ix_compliance_requirement_sections_tenant", "tenant_id"),
        Index("ix_compliance_requirement_sections_version", "framework_version_id"),
        Index("ix_compliance_requirement_sections_parent", "parent_section_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    framework_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("compliance_framework_versions.id", ondelete="RESTRICT")
    )
    parent_section_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("compliance_requirement_sections.id", ondelete="RESTRICT")
    )
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceRequirement(Base):
    """One requirement within a framework version (spec §7).

    ``requirement_text`` is the normative statement and is mandatory;
    ``guidance`` is optional interpretation help. ``priority`` is the
    organization's own triage (separate from RF-03 risk severity), while
    ``applicability`` records whether the requirement applies — a
    ``not_applicable`` requirement always keeps an
    ``applicability_reason`` (DB backstop, spec §19).
    """

    __tablename__ = "compliance_requirements"
    __table_args__ = (
        UniqueConstraint(
            "framework_version_id", "code", name="uq_compliance_requirements_version_code"
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_compliance_requirements_priority",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_compliance_requirements_status",
        ),
        CheckConstraint(
            "applicability IN ('applicable', 'not_applicable', 'under_review')",
            name="ck_compliance_requirements_applicability",
        ),
        CheckConstraint(
            "applicability <> 'not_applicable' OR applicability_reason IS NOT NULL",
            name="ck_compliance_requirements_applicability_reason",
        ),
        Index("ix_compliance_requirements_tenant", "tenant_id"),
        Index("ix_compliance_requirements_version", "framework_version_id"),
        Index("ix_compliance_requirements_section", "section_id"),
        Index("ix_compliance_requirements_tenant_status", "tenant_id", "status"),
        Index("ix_compliance_requirements_tenant_applicability", "tenant_id", "applicability"),
        Index("ix_compliance_requirements_tenant_priority", "tenant_id", "priority"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    framework_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("compliance_framework_versions.id", ondelete="RESTRICT")
    )
    section_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("compliance_requirement_sections.id", ondelete="RESTRICT")
    )
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    requirement_text: Mapped[str] = mapped_column(Text)
    guidance: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(
        String(32), default="medium", server_default=text("'medium'")
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    applicability: Mapped[str] = mapped_column(
        String(32), default="under_review", server_default=text("'under_review'")
    )
    applicability_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceControlCategory(Base):
    """A tenant-level grouping for controls (spec §12).

    Categories are structure, not authored content, so they carry no
    ``created_by`` (spec §13). A category can only be deleted while it
    is empty (spec §13, enforced by the service).
    """

    __tablename__ = "compliance_control_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_compliance_control_categories_tenant_code"),
        Index("ix_compliance_control_categories_tenant", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceControl(Base):
    """One control the organization operates (spec §10).

    ``objective`` is the mandatory statement of what the control
    achieves (spec §41); ``owner`` is a free-text name (Ruling 4), not a
    user FK; ``scope_description`` is the free-text scope (the field is
    deliberately not called ``scope``). ``status`` follows the
    draft → active ⇄ inactive → retired machine (Ruling 6), and the
    optional ``category_id`` links to a tenant category (RESTRICT).
    """

    __tablename__ = "compliance_controls"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_compliance_controls_tenant_code"),
        CheckConstraint(
            "control_type IN ('preventive', 'detective', 'corrective')",
            name="ck_compliance_controls_type",
        ),
        CheckConstraint(
            "implementation_type IN ('manual', 'automated', 'hybrid')",
            name="ck_compliance_controls_implementation",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'inactive', 'retired')",
            name="ck_compliance_controls_status",
        ),
        CheckConstraint(
            "frequency IS NULL OR frequency IN "
            "('continuous', 'daily', 'weekly', 'monthly', 'quarterly', 'annually', 'ad_hoc')",
            name="ck_compliance_controls_frequency",
        ),
        Index("ix_compliance_controls_tenant", "tenant_id"),
        Index("ix_compliance_controls_tenant_status", "tenant_id", "status"),
        Index("ix_compliance_controls_tenant_type", "tenant_id", "control_type"),
        Index("ix_compliance_controls_tenant_implementation", "tenant_id", "implementation_type"),
        Index("ix_compliance_controls_tenant_owner", "tenant_id", "owner"),
        Index("ix_compliance_controls_category", "category_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    objective: Mapped[str] = mapped_column(Text)
    control_type: Mapped[str] = mapped_column(
        String(32), default="preventive", server_default=text("'preventive'")
    )
    implementation_type: Mapped[str] = mapped_column(
        String(32), default="manual", server_default=text("'manual'")
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", server_default=text("'draft'"))
    owner: Mapped[str | None] = mapped_column(String(255))
    frequency: Mapped[str | None] = mapped_column(String(32))
    scope_description: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("compliance_control_categories.id", ondelete="RESTRICT")
    )
    created_by: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ComplianceControlRequirementMapping(Base):
    """One control↔requirement link (spec §17).

    ``mapping_type`` records whether the control primarily or only
    partly satisfies the requirement (spec §15) and ``coverage`` how
    much of the requirement this single mapping covers (spec §16).
    A tenant maps a control to a requirement at most once (unique
    triple).
    """

    __tablename__ = "compliance_control_requirement_mappings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "control_id",
            "requirement_id",
            name="uq_compliance_control_requirement_mappings_tenant_ctrl_req",
        ),
        CheckConstraint(
            "mapping_type IN ('primary', 'supporting')",
            name="ck_compliance_control_requirement_mappings_mapping_type",
        ),
        CheckConstraint(
            "coverage IN ('full', 'partial')",
            name="ck_compliance_control_requirement_mappings_coverage",
        ),
        Index("ix_compliance_control_requirement_mappings_tenant", "tenant_id"),
        Index("ix_compliance_control_requirement_mappings_control", "control_id"),
        Index("ix_compliance_control_requirement_mappings_requirement", "requirement_id"),
        Index(
            "ix_compliance_control_requirement_mappings_tenant_mapping_type",
            "tenant_id",
            "mapping_type",
        ),
        Index(
            "ix_compliance_control_requirement_mappings_tenant_coverage",
            "tenant_id",
            "coverage",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()

    control_id: Mapped[UUID] = mapped_column(
        ForeignKey("compliance_controls.id", ondelete="RESTRICT")
    )
    requirement_id: Mapped[UUID] = mapped_column(
        ForeignKey("compliance_requirements.id", ondelete="RESTRICT")
    )
    mapping_type: Mapped[str] = mapped_column(
        String(32), default="primary", server_default=text("'primary'")
    )
    coverage: Mapped[str] = mapped_column(String(32), default="full", server_default=text("'full'"))
    rationale: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
