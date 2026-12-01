"""control management and requirement mapping (RF-06)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # RF-06: three brand-new tables, empty on upgrade, created in
    # parent→child order. Controls optionally belong to a tenant
    # category; mappings link controls to RF-05 requirements. Nothing
    # is ever deleted from under its children, so every FK is RESTRICT.
    op.create_table(
        "compliance_control_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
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
        sa.UniqueConstraint(
            "tenant_id", "code", name="uq_compliance_control_categories_tenant_code"
        ),
    )
    op.create_index(
        "ix_compliance_control_categories_tenant",
        "compliance_control_categories",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "compliance_controls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column(
            "control_type",
            sa.String(length=32),
            server_default=sa.text("'preventive'"),
            nullable=False,
        ),
        sa.Column(
            "implementation_type",
            sa.String(length=32),
            server_default=sa.text("'manual'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column("owner", sa.String(length=255), nullable=True),
        sa.Column("frequency", sa.String(length=32), nullable=True),
        sa.Column("scope_description", sa.Text(), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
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
            ["category_id"],
            ["compliance_control_categories.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_compliance_controls_tenant_code"),
        sa.CheckConstraint(
            "control_type IN ('preventive', 'detective', 'corrective')",
            name="ck_compliance_controls_type",
        ),
        sa.CheckConstraint(
            "implementation_type IN ('manual', 'automated', 'hybrid')",
            name="ck_compliance_controls_implementation",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'inactive', 'retired')",
            name="ck_compliance_controls_status",
        ),
        sa.CheckConstraint(
            "frequency IS NULL OR frequency IN "
            "('continuous', 'daily', 'weekly', 'monthly', 'quarterly', 'annually', 'ad_hoc')",
            name="ck_compliance_controls_frequency",
        ),
    )
    op.create_index(
        "ix_compliance_controls_tenant",
        "compliance_controls",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_controls_tenant_status",
        "compliance_controls",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_controls_tenant_type",
        "compliance_controls",
        ["tenant_id", "control_type"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_controls_tenant_implementation",
        "compliance_controls",
        ["tenant_id", "implementation_type"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_controls_tenant_owner",
        "compliance_controls",
        ["tenant_id", "owner"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_controls_category",
        "compliance_controls",
        ["category_id"],
        unique=False,
    )

    op.create_table(
        "compliance_control_requirement_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("control_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column(
            "mapping_type",
            sa.String(length=32),
            server_default=sa.text("'primary'"),
            nullable=False,
        ),
        sa.Column(
            "coverage",
            sa.String(length=32),
            server_default=sa.text("'full'"),
            nullable=False,
        ),
        sa.Column("rationale", sa.Text(), nullable=True),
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
            ["control_id"],
            ["compliance_controls.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requirement_id"],
            ["compliance_requirements.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "control_id",
            "requirement_id",
            name="uq_compliance_control_requirement_mappings_tenant_ctrl_req",
        ),
        sa.CheckConstraint(
            "mapping_type IN ('primary', 'supporting')",
            name="ck_compliance_control_requirement_mappings_mapping_type",
        ),
        sa.CheckConstraint(
            "coverage IN ('full', 'partial')",
            name="ck_compliance_control_requirement_mappings_coverage",
        ),
    )
    op.create_index(
        "ix_compliance_control_requirement_mappings_tenant",
        "compliance_control_requirement_mappings",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_control_requirement_mappings_control",
        "compliance_control_requirement_mappings",
        ["control_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_control_requirement_mappings_requirement",
        "compliance_control_requirement_mappings",
        ["requirement_id"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_control_requirement_mappings_tenant_mapping_type",
        "compliance_control_requirement_mappings",
        ["tenant_id", "mapping_type"],
        unique=False,
    )
    op.create_index(
        "ix_compliance_control_requirement_mappings_tenant_coverage",
        "compliance_control_requirement_mappings",
        ["tenant_id", "coverage"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_compliance_control_requirement_mappings_tenant_coverage",
        table_name="compliance_control_requirement_mappings",
    )
    op.drop_index(
        "ix_compliance_control_requirement_mappings_tenant_mapping_type",
        table_name="compliance_control_requirement_mappings",
    )
    op.drop_index(
        "ix_compliance_control_requirement_mappings_requirement",
        table_name="compliance_control_requirement_mappings",
    )
    op.drop_index(
        "ix_compliance_control_requirement_mappings_control",
        table_name="compliance_control_requirement_mappings",
    )
    op.drop_index(
        "ix_compliance_control_requirement_mappings_tenant",
        table_name="compliance_control_requirement_mappings",
    )
    op.drop_table("compliance_control_requirement_mappings")

    op.drop_index("ix_compliance_controls_category", table_name="compliance_controls")
    op.drop_index("ix_compliance_controls_tenant_owner", table_name="compliance_controls")
    op.drop_index("ix_compliance_controls_tenant_implementation", table_name="compliance_controls")
    op.drop_index("ix_compliance_controls_tenant_type", table_name="compliance_controls")
    op.drop_index("ix_compliance_controls_tenant_status", table_name="compliance_controls")
    op.drop_index("ix_compliance_controls_tenant", table_name="compliance_controls")
    op.drop_table("compliance_controls")

    op.drop_index(
        "ix_compliance_control_categories_tenant",
        table_name="compliance_control_categories",
    )
    op.drop_table("compliance_control_categories")
