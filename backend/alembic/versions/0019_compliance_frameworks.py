"""compliance frameworks and requirements (RF-05)

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-26 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # RF-05: four brand-new tables, empty on upgrade, created in
    # parent→child order. A framework owns dated versions; versions own
    # a self-referencing section tree and their requirements. Published
    # history is never deleted, so every FK is RESTRICT.
    op.create_table(
        "compliance_frameworks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("publisher", sa.String(length=255), nullable=True),
        sa.Column("framework_type", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column("website_url", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_compliance_frameworks_tenant_code"),
        sa.CheckConstraint(
            "framework_type IN "
            "('regulatory', 'standard', 'certification', 'internal', 'contractual', 'other')",
            name="ck_compliance_frameworks_type",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name="ck_compliance_frameworks_status",
        ),
    )
    op.create_index(
        "ix_compliance_frameworks_tenant",
        "compliance_frameworks",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_frameworks_tenant_status",
        "compliance_frameworks",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_frameworks_tenant_type",
        "compliance_frameworks",
        ["tenant_id", "framework_type"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_frameworks_tenant_publisher",
        "compliance_frameworks",
        ["tenant_id", "publisher"],
        unique=False,
    )

    op.create_table(
        "compliance_framework_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("framework_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("retirement_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["framework_id"],
            ["compliance_frameworks.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "framework_id",
            "version",
            name="uq_compliance_framework_versions_framework_version",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_compliance_framework_versions_status",
        ),
        sa.CheckConstraint(
            "(release_date IS NULL OR effective_date IS NULL "
            "OR release_date <= effective_date) "
            "AND (retirement_date IS NULL OR effective_date IS NULL "
            "OR effective_date <= retirement_date)",
            name="ck_compliance_framework_versions_dates",
        ),
    )
    op.create_index(
        "ix_compliance_framework_versions_tenant",
        "compliance_framework_versions",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_framework_versions_tenant_framework",
        "compliance_framework_versions",
        ["tenant_id", "framework_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_framework_versions_tenant_status",
        "compliance_framework_versions",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_framework_versions_tenant_effective",
        "compliance_framework_versions",
        ["tenant_id", "effective_date"],
        unique=False,
    )

    op.create_table(
        "compliance_requirement_sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("framework_version_id", sa.Uuid(), nullable=False),
        sa.Column("parent_section_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "sort_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["framework_version_id"],
            ["compliance_framework_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_section_id"],
            ["compliance_requirement_sections.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "framework_version_id",
            "code",
            name="uq_compliance_requirement_sections_version_code",
        ),
    )
    op.create_index(
        "ix_compliance_requirement_sections_tenant",
        "compliance_requirement_sections",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirement_sections_version",
        "compliance_requirement_sections",
        ["framework_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirement_sections_parent",
        "compliance_requirement_sections",
        ["parent_section_id"],
        unique=False,
    )

    op.create_table(
        "compliance_requirements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("framework_version_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("requirement_text", sa.Text(), nullable=False),
        sa.Column("guidance", sa.Text(), nullable=True),
        sa.Column(
            "priority",
            sa.String(length=32),
            server_default=sa.text("'medium'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column(
            "applicability",
            sa.String(length=32),
            server_default=sa.text("'under_review'"),
            nullable=False,
        ),
        sa.Column("applicability_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["framework_version_id"],
            ["compliance_framework_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["section_id"],
            ["compliance_requirement_sections.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "framework_version_id", "code", name="uq_compliance_requirements_version_code"
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_compliance_requirements_priority",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_compliance_requirements_status",
        ),
        sa.CheckConstraint(
            "applicability IN ('applicable', 'not_applicable', 'under_review')",
            name="ck_compliance_requirements_applicability",
        ),
        sa.CheckConstraint(
            "applicability <> 'not_applicable' OR applicability_reason IS NOT NULL",
            name="ck_compliance_requirements_applicability_reason",
        ),
    )
    op.create_index(
        "ix_compliance_requirements_tenant",
        "compliance_requirements",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirements_version",
        "compliance_requirements",
        ["framework_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirements_section",
        "compliance_requirements",
        ["section_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirements_tenant_status",
        "compliance_requirements",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirements_tenant_applicability",
        "compliance_requirements",
        ["tenant_id", "applicability"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_requirements_tenant_priority",
        "compliance_requirements",
        ["tenant_id", "priority"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_compliance_requirements_tenant_priority",
        table_name="compliance_requirements",
    )
    op.drop_index(
        "ix_compliance_requirements_tenant_applicability",
        table_name="compliance_requirements",
    )
    op.drop_index(
        "ix_compliance_requirements_tenant_status",
        table_name="compliance_requirements",
    )
    op.drop_index("ix_compliance_requirements_section", table_name="compliance_requirements")
    op.drop_index("ix_compliance_requirements_version", table_name="compliance_requirements")
    op.drop_index("ix_compliance_requirements_tenant", table_name="compliance_requirements")
    op.drop_table("compliance_requirements")

    op.drop_index(
        "ix_compliance_requirement_sections_parent",
        table_name="compliance_requirement_sections",
    )
    op.drop_index(
        "ix_compliance_requirement_sections_version",
        table_name="compliance_requirement_sections",
    )
    op.drop_index(
        "ix_compliance_requirement_sections_tenant",
        table_name="compliance_requirement_sections",
    )
    op.drop_table("compliance_requirement_sections")

    op.drop_index(
        "ix_compliance_framework_versions_tenant_effective",
        table_name="compliance_framework_versions",
    )
    op.drop_index(
        "ix_compliance_framework_versions_tenant_status",
        table_name="compliance_framework_versions",
    )
    op.drop_index(
        "ix_compliance_framework_versions_tenant_framework",
        table_name="compliance_framework_versions",
    )
    op.drop_index(
        "ix_compliance_framework_versions_tenant",
        table_name="compliance_framework_versions",
    )
    op.drop_table("compliance_framework_versions")

    op.drop_index("ix_compliance_frameworks_tenant_publisher", table_name="compliance_frameworks")
    op.drop_index("ix_compliance_frameworks_tenant_type", table_name="compliance_frameworks")
    op.drop_index("ix_compliance_frameworks_tenant_status", table_name="compliance_frameworks")
    op.drop_index("ix_compliance_frameworks_tenant", table_name="compliance_frameworks")
    op.drop_table("compliance_frameworks")
