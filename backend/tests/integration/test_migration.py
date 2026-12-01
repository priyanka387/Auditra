from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from app.core.config import settings


def test_model_versioning_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        assert sa.inspect(engine).has_table("model_versions")
        try:
            command.downgrade(cfg, "0001")
            insp = sa.inspect(engine)
            assert not insp.has_table("model_versions")
            assert insp.has_table("models")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("model_versions")
    finally:
        engine.dispose()


def test_model_deployment_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("model_deployments")
        assert insp.has_table("deployment_endpoints")
        try:
            command.downgrade(cfg, "0002")
            insp = sa.inspect(engine)
            assert not insp.has_table("model_deployments")
            assert not insp.has_table("deployment_endpoints")
            assert insp.has_table("model_versions")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        assert insp.has_table("model_deployments")
        assert insp.has_table("deployment_endpoints")
        deployment_indexes = {i["name"]: i for i in insp.get_indexes("model_deployments")}
        for expected in (
            "ix_model_deployments_tenant_model_version_env",
            "ix_model_deployments_tenant_status",
            "ix_model_deployments_tenant_environment_status",
            "ix_model_deployments_tenant_target_type",
            "ix_model_deployments_tenant_last_seen_at",
            "ix_model_deployments_tenant_created_at",
        ):
            assert expected in deployment_indexes
        endpoint_indexes = {i["name"]: i for i in insp.get_indexes("deployment_endpoints")}
        primary = endpoint_indexes.get("uq_deployment_endpoints_primary_inference")
        assert primary is not None and primary["unique"] is True
        fks = insp.get_foreign_keys("model_deployments")
        assert any(
            fk["referred_table"] == "model_versions" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        )
    finally:
        engine.dispose()


def test_application_agent_association_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        for table in ("applications", "agents", "agent_model_associations"):
            assert insp.has_table(table)
        indexes = {i["name"]: i for i in insp.get_indexes("agent_model_associations")}
        for name in (
            "uq_agent_model_associations_agent_role_priority",
            "uq_agent_model_associations_agent_model_role",
        ):
            assert name in indexes and indexes[name]["unique"] is True
        agent_fks = insp.get_foreign_keys("agents")
        assert any(
            fk["referred_table"] == "applications" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in agent_fks
        )
        association_fks = insp.get_foreign_keys("agent_model_associations")
        assert any(
            fk["referred_table"] == "agents" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in association_fks
        )
        try:
            command.downgrade(cfg, "0003")
            insp = sa.inspect(engine)
            for table in ("applications", "agents", "agent_model_associations"):
                assert not insp.has_table(table)
            assert insp.has_table("model_deployments")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        for table in ("applications", "agents", "agent_model_associations"):
            assert insp.has_table(table)
        indexes = {i["name"]: i for i in insp.get_indexes("agent_model_associations")}
        assert indexes["uq_agent_model_associations_agent_role_priority"]["unique"] is True
    finally:
        engine.dispose()


def test_model_usage_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("model_usage_events")
        indexes = {i["name"]: i for i in insp.get_indexes("model_usage_events")}
        for name in (
            "ix_model_usage_events_tenant_started_at",
            "ix_model_usage_events_tenant_model_started_at",
            "ix_model_usage_events_tenant_status_started_at",
            "ix_model_usage_events_event_id",
        ):
            assert name in indexes, name
        assert indexes["ix_model_usage_events_event_id"]["unique"] is True
        fks = {fk["referred_table"]: fk for fk in insp.get_foreign_keys("model_usage_events")}
        assert set(fks) == {
            "models",
            "model_versions",
            "model_deployments",
            "applications",
            "agents",
        }
        assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in fks.values())
        checks = {c["name"] for c in insp.get_check_constraints("model_usage_events")}
        assert "ck_model_usage_events_status" in checks
        assert "ck_model_usage_events_source" in checks
        assert "ck_model_usage_events_tokens_non_negative" in checks
        try:
            command.downgrade(cfg, "0004")
            assert not sa.inspect(engine).has_table("model_usage_events")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("model_usage_events")
    finally:
        engine.dispose()


def test_audit_events_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("audit_events")
        indexes = {i["name"]: i for i in insp.get_indexes("audit_events")}
        for name in (
            "ix_audit_events_tenant_resource_type_resource_id_sequence",
            "ix_audit_events_tenant_event_type_sequence",
            "ix_audit_events_tenant_occurred_at_sequence",
            "ix_audit_events_tenant_actor_sequence",
            "ix_audit_events_tenant_source_sequence",
        ):
            assert name in indexes, name
        unique = {c["name"]: c for c in insp.get_unique_constraints("audit_events")}
        assert "uq_audit_events_sequence_no" in unique
        assert unique["uq_audit_events_sequence_no"]["column_names"] == ["sequence_no"]
        checks = {c["name"] for c in insp.get_check_constraints("audit_events")}
        assert "ck_audit_events_schema_version_positive" in checks
        assert not insp.get_foreign_keys("audit_events")
        try:
            command.downgrade(cfg, "0006")
            assert not sa.inspect(engine).has_table("audit_events")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("audit_events")
    finally:
        engine.dispose()


def test_model_discovery_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("model_discovery")
        indexes = {i["name"]: i for i in insp.get_indexes("model_discovery")}
        for name in (
            "uq_model_discovery_tenant_source_identity",
            "ix_model_discovery_tenant_canonical_identity",
            "ix_model_discovery_tenant_status",
            "ix_model_discovery_tenant_source_type",
            "ix_model_discovery_tenant_provider",
            "ix_model_discovery_matched_model_id",
            "ix_model_discovery_tenant_last_seen_at",
        ):
            assert name in indexes, name
        assert indexes["uq_model_discovery_tenant_source_identity"]["unique"] is True
        fks = insp.get_foreign_keys("model_discovery")
        assert any(
            fk["referred_table"] == "models" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        )
        checks = {c["name"] for c in insp.get_check_constraints("model_discovery")}
        assert "ck_model_discovery_status" in checks
        assert "ck_model_discovery_source_type" in checks
        assert "ck_model_discovery_observation_count" in checks
        try:
            command.downgrade(cfg, "0005")
            insp = sa.inspect(engine)
            assert not insp.has_table("model_discovery")
            assert insp.has_table("model_usage_events")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("model_discovery")
    finally:
        engine.dispose()


def test_discovery_sources_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovery_sources")
        indexes = {i["name"]: i for i in insp.get_indexes("discovery_sources")}
        for name in (
            "uq_discovery_sources_tenant_name",
            "ix_discovery_sources_tenant_status",
            "ix_discovery_sources_tenant_source_type",
        ):
            assert name in indexes, name
        assert indexes["uq_discovery_sources_tenant_name"]["unique"] is True
        checks = {c["name"] for c in insp.get_check_constraints("discovery_sources")}
        assert "ck_discovery_sources_source_type" in checks
        assert "ck_discovery_sources_status" in checks
        assert not insp.get_foreign_keys("discovery_sources")
        try:
            command.downgrade(cfg, "0007")
            assert not sa.inspect(engine).has_table("discovery_sources")
            assert sa.inspect(engine).has_table("model_discovery")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("discovery_sources")
    finally:
        engine.dispose()


def test_discovery_runs_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovery_runs")
        indexes = {i["name"] for i in insp.get_indexes("discovery_runs")}
        for name in (
            "ix_discovery_runs_tenant_source_started_at",
            "ix_discovery_runs_tenant_status",
            "ix_discovery_runs_tenant_started_at",
        ):
            assert name in indexes, name
        fks = insp.get_foreign_keys("discovery_runs")
        assert any(
            fk["referred_table"] == "discovery_sources"
            and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        )
        checks = {c["name"] for c in insp.get_check_constraints("discovery_runs")}
        assert "ck_discovery_runs_status" in checks
        assert "ck_discovery_runs_counts_non_negative" in checks
        assert "ck_discovery_runs_asset_counts" in checks
        try:
            command.downgrade(cfg, "0008")
            assert not sa.inspect(engine).has_table("discovery_runs")
            assert sa.inspect(engine).has_table("discovery_sources")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("discovery_runs")
    finally:
        engine.dispose()


def test_discovered_assets_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovered_assets")
        indexes = {i["name"] for i in insp.get_indexes("discovered_assets")}
        for name in (
            "ix_discovered_assets_tenant_source",
            "ix_discovered_assets_tenant_asset_type",
            "ix_discovered_assets_tenant_status",
            "ix_discovered_assets_tenant_last_seen_at",
        ):
            assert name in indexes, name
        unique = {c["name"]: c for c in insp.get_unique_constraints("discovered_assets")}
        identity = unique.get("uq_discovered_assets_source_identity")
        assert identity is not None
        assert identity["column_names"] == ["tenant_id", "source_id", "normalized_identity"]
        fks = insp.get_foreign_keys("discovered_assets")
        assert any(
            fk["referred_table"] == "discovery_sources"
            and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        )
        assert any(
            fk["referred_table"] == "discovery_runs" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        )
        checks = {c["name"] for c in insp.get_check_constraints("discovered_assets")}
        assert "ck_discovered_assets_asset_type" in checks
        assert "ck_discovered_assets_status" in checks
        try:
            command.downgrade(cfg, "0009")
            assert not sa.inspect(engine).has_table("discovered_assets")
            assert sa.inspect(engine).has_table("discovery_runs")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("discovered_assets")
    finally:
        engine.dispose()


def test_discovered_asset_runs_migration_downgrade_and_upgrade(database):
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovered_asset_runs")
        indexes = {i["name"]: i for i in insp.get_indexes("discovered_asset_runs")}
        unique = indexes.get("uq_discovered_asset_runs_asset_run")
        assert unique is not None and unique["unique"] is True
        assert unique["column_names"] == ["discovered_asset_id", "discovery_run_id"]
        assert "ix_discovered_asset_runs_tenant_run" in indexes
        fks = {fk["referred_table"]: fk for fk in insp.get_foreign_keys("discovered_asset_runs")}
        assert set(fks) == {"discovered_assets", "discovery_runs"}
        assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in fks.values())
        try:
            command.downgrade(cfg, "0010")
            insp = sa.inspect(engine)
            assert not insp.has_table("discovered_asset_runs")
            assert insp.has_table("discovered_assets")
        finally:
            command.upgrade(cfg, "head")
        assert sa.inspect(engine).has_table("discovered_asset_runs")
    finally:
        engine.dispose()


def test_asset_reconciliation_migration_downgrade_and_upgrade(database):
    """SF7 adds reconciliation state to discovered_assets (columns only)."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovered_assets")
        columns = {c["name"]: c for c in insp.get_columns("discovered_assets")}
        for name in (
            "reconciliation_status",
            "reconciliation_reason",
            "reconciled_model_id",
        ):
            assert name in columns, name
        # pre-existing rows must be representable as unreconciled
        assert "'UNMATCHED'" in (columns["reconciliation_status"].get("default") or "")
        assert columns["reconciliation_reason"].get("default") is None
        assert columns["reconciled_model_id"].get("default") is None

        fks = insp.get_foreign_keys("discovered_assets")
        assert any(
            fk["referred_table"] == "models" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in fks
        ), "reconciled_model_id must reference models RESTRICT"

        checks = {c["name"] for c in insp.get_check_constraints("discovered_assets")}
        assert "ck_discovered_assets_reconciliation_status" in checks
        assert "ck_discovered_assets_reconciliation_reason" in checks
        assert "ck_discovered_assets_reconciled_model" in checks

        indexes = {i["name"] for i in insp.get_indexes("discovered_assets")}
        assert "ix_discovered_assets_tenant_reconciliation_status" in indexes
        try:
            command.downgrade(cfg, "0011")
            insp = sa.inspect(engine)
            assert insp.has_table("discovered_assets")
            dropped_columns = {c["name"] for c in insp.get_columns("discovered_assets")}
            assert "reconciliation_status" not in dropped_columns
            assert "reconciled_model_id" not in dropped_columns
            dropped_checks = {c["name"] for c in insp.get_check_constraints("discovered_assets")}
            assert "ck_discovered_assets_reconciled_model" not in dropped_checks
            dropped_indexes = {i["name"] for i in insp.get_indexes("discovered_assets")}
            assert "ix_discovered_assets_tenant_reconciliation_status" not in dropped_indexes
            assert not any(
                fk["referred_table"] == "models"
                for fk in insp.get_foreign_keys("discovered_assets")
            )
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        assert "reconciliation_status" in {c["name"] for c in insp.get_columns("discovered_assets")}
    finally:
        engine.dispose()


def test_asset_lifecycle_migration_downgrade_and_upgrade(database):
    """SF8 widens the discovered asset status vocabulary (constraint only)."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    asset_id, source_id, tenant_id = uuid4(), uuid4(), uuid4()
    try:
        insp = sa.inspect(engine)
        checks = {c["name"]: c for c in insp.get_check_constraints("discovered_assets")}
        constraint = checks["ck_discovered_assets_status"]
        definition = constraint.get("definition") or constraint.get("sqltext") or ""
        for state in ("ACTIVE", "STALE", "DISAPPEARED", "IGNORED"):
            assert state in definition, state

        # a row in a lifecycle state must remain representable, and must
        # collapse back to ACTIVE when the pre-SF8 vocabulary is restored
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO discovery_sources (id, tenant_id, name, source_type, config, status) "
                    "VALUES (:source, :tenant, 'lifecycle-migration-source', 'repository', '{}', 'active')"
                ),
                {"source": source_id, "tenant": tenant_id},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO discovered_assets "
                    "(id, tenant_id, source_id, asset_type, name, normalized_identity, status, "
                    "first_seen_at, last_seen_at) "
                    "VALUES (:asset, :tenant, :source, 'MODEL_REFERENCE', 'gpt-4o', "
                    "'MODEL_REFERENCE|gpt-4o', 'STALE', now(), now())"
                ),
                {"asset": asset_id, "tenant": tenant_id, "source": source_id},
            )

        try:
            command.downgrade(cfg, "0012")
            insp = sa.inspect(engine)
            checks = {c["name"]: c for c in insp.get_check_constraints("discovered_assets")}
            old_definition = (
                checks["ck_discovered_assets_status"].get("definition")
                or checks["ck_discovered_assets_status"].get("sqltext")
                or ""
            )
            for state in ("STALE", "DISAPPEARED", "IGNORED"):
                assert state not in old_definition, state
            with engine.connect() as conn:
                status = conn.execute(
                    sa.text("SELECT status FROM discovered_assets WHERE id = :asset"),
                    {"asset": asset_id},
                ).scalar_one()
            assert status == "ACTIVE"  # rows stay valid under the old constraint
        finally:
            command.upgrade(cfg, "head")
            insp = sa.inspect(engine)
            checks = {c["name"]: c for c in insp.get_check_constraints("discovered_assets")}
            new_definition = (
                checks["ck_discovered_assets_status"].get("definition")
                or checks["ck_discovered_assets_status"].get("sqltext")
                or ""
            )
            assert "DISAPPEARED" in new_definition
    finally:
        with engine.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM discovered_assets WHERE id = :asset"), {"asset": asset_id}
            )
            conn.execute(
                sa.text("DELETE FROM discovery_sources WHERE id = :source"), {"source": source_id}
            )
        engine.dispose()


def test_risk_register_migration_downgrade_and_upgrade(database):
    """RF-01 adds the risk register tables (risk_categories, risks)."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("risk_categories")
        assert insp.has_table("risks")

        category_columns = {c["name"] for c in insp.get_columns("risk_categories")}
        for name in ("id", "tenant_id", "name", "description", "slug", "is_system", "is_active"):
            assert name in category_columns, name
        risk_columns = {c["name"] for c in insp.get_columns("risks")}
        for name in (
            "id",
            "tenant_id",
            "title",
            "description",
            "category_id",
            "source",
            "asset_id",
            "owner",
            "team",
            "status",
            "created_by",
            "updated_by",
            "archived_at",
        ):
            assert name in risk_columns, name

        unique = {c["name"]: c for c in insp.get_unique_constraints("risk_categories")}
        assert unique["uq_risk_categories_tenant_slug"]["column_names"] == ["tenant_id", "slug"]

        indexes = {i["name"] for i in insp.get_indexes("risks")}
        for name in (
            "ix_risks_tenant_status",
            "ix_risks_tenant_category",
            "ix_risks_tenant_asset",
            "ix_risks_tenant_owner",
            "ix_risks_tenant_archived",
            "ix_risks_tenant_updated",
        ):
            assert name in indexes, name

        fks = {fk["referred_table"]: fk for fk in insp.get_foreign_keys("risks")}
        assert set(fks) == {"risk_categories", "discovered_assets"}
        assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in fks.values())

        checks = {c["name"] for c in insp.get_check_constraints("risks")}
        assert "ck_risks_status" in checks
        assert "ck_risks_source" in checks

        try:
            command.downgrade(cfg, "0014")
            insp = sa.inspect(engine)
            assert not insp.has_table("risks")
            assert not insp.has_table("risk_categories")
            assert insp.has_table("discovery_evidence")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        assert insp.has_table("risks")
        assert insp.has_table("risk_categories")
    finally:
        engine.dispose()


def test_assessment_tables_exist(database):
    """RF-02 adds the AI risk assessment tables (migration 0016)."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    assessment_tables = (
        "assessment_templates",
        "assessment_sections",
        "assessment_questions",
        "risk_assessments",
        "assessment_responses",
    )
    try:
        insp = sa.inspect(engine)
        for table in assessment_tables:
            assert insp.has_table(table), table

        template_columns = {c["name"] for c in insp.get_columns("assessment_templates")}
        for name in (
            "id",
            "tenant_id",
            "key",
            "name",
            "description",
            "assessment_type",
            "version",
            "is_system",
            "is_active",
        ):
            assert name in template_columns, name

        section_columns = {c["name"] for c in insp.get_columns("assessment_sections")}
        for name in ("id", "template_id", "title", "display_order", "is_active"):
            assert name in section_columns, name

        question_columns = {c["name"] for c in insp.get_columns("assessment_questions")}
        for name in (
            "id",
            "section_id",
            "key",
            "question_text",
            "question_type",
            "required",
            "display_order",
            "options",
            "validation_rules",
            "help_text",
        ):
            assert name in question_columns, name

        assessment_columns = {c["name"] for c in insp.get_columns("risk_assessments")}
        for name in (
            "id",
            "tenant_id",
            "risk_id",
            "template_id",
            "template_version",
            "assessment_type",
            "status",
            "assessor",
            "reviewer",
            "submitted_at",
            "reviewed_at",
            "approved_at",
            "rejected_at",
            "rejection_reason",
            "revision_number",
            "original_assessment_id",
        ):
            assert name in assessment_columns, name

        response_columns = {c["name"] for c in insp.get_columns("assessment_responses")}
        for name in (
            "id",
            "assessment_id",
            "question_id",
            "response_value",
            "answered_by",
        ):
            assert name in response_columns, name

        unique = {c["name"]: c for c in insp.get_unique_constraints("assessment_responses")}
        assert unique["uq_assessment_responses_assessment_question"]["column_names"] == [
            "assessment_id",
            "question_id",
        ]
        template_unique = {
            c["name"]: c for c in insp.get_unique_constraints("assessment_templates")
        }
        assert template_unique["uq_assessment_templates_tenant_key"]["column_names"] == [
            "tenant_id",
            "key",
        ]
        question_unique = {
            c["name"]: c for c in insp.get_unique_constraints("assessment_questions")
        }
        assert question_unique["uq_assessment_questions_section_key"]["column_names"] == [
            "section_id",
            "key",
        ]

        assessment_fks = {
            fk["referred_table"]: fk for fk in insp.get_foreign_keys("risk_assessments")
        }
        assert set(assessment_fks) == {"risks", "assessment_templates", "risk_assessments"}
        assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in assessment_fks.values())
        response_fks = {
            fk["referred_table"] for fk in insp.get_foreign_keys("assessment_responses")
        }
        assert response_fks == {"risk_assessments", "assessment_questions"}

        checks = {c["name"] for c in insp.get_check_constraints("risk_assessments")}
        assert "ck_risk_assessments_status" in checks
        assert "ck_risk_assessments_type" in checks
        assert "ck_risk_assessments_revision" in checks
        question_checks = {c["name"] for c in insp.get_check_constraints("assessment_questions")}
        assert "ck_assessment_questions_type" in question_checks

        indexes = {i["name"] for i in insp.get_indexes("risk_assessments")}
        for name in (
            "ix_risk_assessments_tenant_risk",
            "ix_risk_assessments_tenant_status",
            "ix_risk_assessments_tenant_template",
            "ix_risk_assessments_tenant_assessor",
            "ix_risk_assessments_tenant_reviewer",
            "ix_risk_assessments_tenant_created",
            "ix_risk_assessments_original",
        ):
            assert name in indexes, name

        try:
            command.downgrade(cfg, "0015")
            insp = sa.inspect(engine)
            for table in assessment_tables:
                assert not insp.has_table(table), table
            assert insp.has_table("risks")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        for table in assessment_tables:
            assert insp.has_table(table), table
    finally:
        engine.dispose()


def test_discovery_evidence_migration_downgrade_and_upgrade(database):
    """SF9 adds the append-only discovery evidence table."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    try:
        insp = sa.inspect(engine)
        assert insp.has_table("discovery_evidence")
        indexes = {i["name"]: i for i in insp.get_indexes("discovery_evidence")}
        unique = indexes.get("uq_discovery_evidence_observation")
        assert unique is not None and unique["unique"] is True
        assert unique["column_names"] == [
            "discovered_asset_id",
            "discovery_run_id",
            "detection_rule",
            "file_path",
            "line_number",
        ]
        for name in (
            "ix_discovery_evidence_tenant_asset_observed_at",
            "ix_discovery_evidence_tenant_run",
        ):
            assert name in indexes, name
        fks = {fk["referred_table"]: fk for fk in insp.get_foreign_keys("discovery_evidence")}
        assert set(fks) == {"discovered_assets", "discovery_sources", "discovery_runs"}
        assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in fks.values())
        checks = {c["name"] for c in insp.get_check_constraints("discovery_evidence")}
        assert "ck_discovery_evidence_evidence_type" in checks
        assert "ck_discovery_evidence_line_number" in checks
        try:
            command.downgrade(cfg, "0013")
            insp = sa.inspect(engine)
            assert not insp.has_table("discovery_evidence")
            assert insp.has_table("discovered_asset_runs")
        finally:
            command.upgrade(cfg, "head")
            assert sa.inspect(engine).has_table("discovery_evidence")
    finally:
        engine.dispose()


def test_assessment_migration_downgrade_and_upgrade(database):
    """RF-02 adds the AI risk assessment tables (migration 0016)."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    assessment_tables = (
        "assessment_templates",
        "assessment_sections",
        "assessment_questions",
        "risk_assessments",
        "assessment_responses",
    )
    try:
        insp = sa.inspect(engine)
        for table in assessment_tables:
            assert insp.has_table(table), table
        # RF-01's tables stay untouched by 0016
        assert insp.has_table("risks")
        assert insp.has_table("risk_categories")

        template_columns = {c["name"] for c in insp.get_columns("assessment_templates")}
        assert "is_system" in template_columns
        assert "is_active" in template_columns

        try:
            command.downgrade(cfg, "0015")
            insp = sa.inspect(engine)
            for table in assessment_tables:
                assert not insp.has_table(table), table
            assert insp.has_table("risks")
            assert insp.has_table("risk_categories")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        for table in assessment_tables:
            assert insp.has_table(table), table
        assert insp.has_table("risks")
    finally:
        engine.dispose()


def test_risk_scoring_tables_exist(database):
    """RF-03 adds the risk scoring tables (migration 0017)."""
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    scoring_tables = (
        "risk_scoring_frameworks",
        "risk_likelihood_levels",
        "risk_impact_levels",
        "risk_severity_thresholds",
        "risk_scores",
    )
    try:
        insp = sa.inspect(engine)
        for table in scoring_tables:
            assert insp.has_table(table), table

        framework_columns = {c["name"] for c in insp.get_columns("risk_scoring_frameworks")}
        for name in ("id", "tenant_id", "name", "version", "method", "is_system", "is_active"):
            assert name in framework_columns, name

        threshold_columns = {c["name"] for c in insp.get_columns("risk_severity_thresholds")}
        for name in (
            "id",
            "framework_id",
            "minimum_score",
            "maximum_score",
            "severity",
            "priority",
            "display_order",
        ):
            assert name in threshold_columns, name

        score_columns = {c["name"] for c in insp.get_columns("risk_scores")}
        for name in (
            "id",
            "tenant_id",
            "risk_id",
            "framework_id",
            "framework_version",
            "likelihood_value",
            "likelihood_label",
            "impact_value",
            "impact_label",
            "calculated_score",
            "severity",
            "priority",
            "override_score",
            "effective_score",
            "override_reason",
            "is_inherent",
            "is_current",
            "is_override",
            "assessment_id",
            "source",
            "scored_by",
        ):
            assert name in score_columns, name

        fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("risk_scores")
        }
        assert fks["risk_id"] == "risks"
        assert fks["framework_id"] == "risk_scoring_frameworks"
        assert fks["assessment_id"] == "risk_assessments"

        level_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("risk_likelihood_levels")
        }
        assert level_fks["framework_id"] == "risk_scoring_frameworks"
    finally:
        engine.dispose()


def test_risk_scoring_migration_downgrade_and_upgrade(database):
    """RF-03 migration 0017 is reversible without touching RF-01/RF-02 tables."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    scoring_tables = (
        "risk_scores",
        "risk_severity_thresholds",
        "risk_impact_levels",
        "risk_likelihood_levels",
        "risk_scoring_frameworks",
    )
    try:
        insp = sa.inspect(engine)
        for table in scoring_tables:
            assert insp.has_table(table), table
        # RF-01/RF-02 tables stay untouched by 0017
        assert insp.has_table("risks")
        assert insp.has_table("risk_assessments")

        try:
            command.downgrade(cfg, "0016")
            insp = sa.inspect(engine)
            for table in scoring_tables:
                assert not insp.has_table(table), table
            assert insp.has_table("risks")
            assert insp.has_table("risk_assessments")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        for table in scoring_tables:
            assert insp.has_table(table), table
        assert insp.has_table("risks")
    finally:
        engine.dispose()


def test_risk_treatment_tables_exist(database):
    """RF-04 adds the risk treatment tables (migration 0018)."""
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    treatment_tables = (
        "risk_treatments",
        "risk_treatment_actions",
        "risk_treatment_residual_assessments",
    )
    try:
        insp = sa.inspect(engine)
        for table in treatment_tables:
            assert insp.has_table(table), table

        treatment_columns = {c["name"] for c in insp.get_columns("risk_treatments")}
        for name in (
            "id",
            "tenant_id",
            "risk_id",
            "strategy",
            "status",
            "title",
            "rationale",
            "owner",
            "planned_start_date",
            "target_completion_date",
            "completed_at",
            "cancelled_at",
            "cancellation_reason",
            "created_by",
        ):
            assert name in treatment_columns, name

        action_columns = {c["name"] for c in insp.get_columns("risk_treatment_actions")}
        for name in (
            "id",
            "tenant_id",
            "treatment_id",
            "title",
            "status",
            "owner",
            "priority",
            "planned_start_date",
            "due_date",
            "completed_at",
        ):
            assert name in action_columns, name

        residual_columns = {
            c["name"] for c in insp.get_columns("risk_treatment_residual_assessments")
        }
        for name in (
            "id",
            "tenant_id",
            "treatment_id",
            "likelihood_value",
            "impact_value",
            "calculated_score",
            "severity",
            "assessment_type",
            "created_by",
            "created_at",
        ):
            assert name in residual_columns, name

        treatment_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("risk_treatments")
        }
        assert treatment_fks["risk_id"] == "risks"

        action_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("risk_treatment_actions")
        }
        assert action_fks["treatment_id"] == "risk_treatments"

        residual_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("risk_treatment_residual_assessments")
        }
        assert residual_fks["treatment_id"] == "risk_treatments"

        # RF-04 §48: at most one active treatment per risk (partial unique)
        active_indexes = {
            index["name"]: index
            for index in insp.get_indexes("risk_treatments")
            if index.get("unique")
        }
        assert "uq_risk_treatments_risk_active" in active_indexes
        assert "completed" not in str(
            active_indexes["uq_risk_treatments_risk_active"].get("postgresql_where")
        )
    finally:
        engine.dispose()


def test_compliance_tables_exist(database):
    """RF-05 adds the compliance framework tables (migration 0019)."""
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    compliance_tables = (
        "compliance_frameworks",
        "compliance_framework_versions",
        "compliance_requirement_sections",
        "compliance_requirements",
    )
    try:
        insp = sa.inspect(engine)
        for table in compliance_tables:
            assert insp.has_table(table), table

        framework_columns = {c["name"] for c in insp.get_columns("compliance_frameworks")}
        assert "framework_type" in framework_columns

        version_columns = {c["name"] for c in insp.get_columns("compliance_framework_versions")}
        assert "retirement_date" in version_columns

        section_columns = {c["name"] for c in insp.get_columns("compliance_requirement_sections")}
        assert "parent_section_id" in section_columns

        requirement_columns = {c["name"] for c in insp.get_columns("compliance_requirements")}
        assert "applicability_reason" in requirement_columns

        version_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("compliance_framework_versions")
        }
        assert version_fks["framework_id"] == "compliance_frameworks"

        section_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("compliance_requirement_sections")
        }
        assert section_fks["framework_version_id"] == "compliance_framework_versions"
        assert section_fks["parent_section_id"] == "compliance_requirement_sections"

        requirement_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("compliance_requirements")
        }
        assert requirement_fks["framework_version_id"] == "compliance_framework_versions"
        assert requirement_fks["section_id"] == "compliance_requirement_sections"

        framework_unique = {
            c["name"]: c for c in insp.get_unique_constraints("compliance_frameworks")
        }
        assert framework_unique["uq_compliance_frameworks_tenant_code"]["column_names"] == [
            "tenant_id",
            "code",
        ]
        version_unique = {
            c["name"]: c for c in insp.get_unique_constraints("compliance_framework_versions")
        }
        assert version_unique["uq_compliance_framework_versions_framework_version"][
            "column_names"
        ] == ["framework_id", "version"]
        section_unique = {
            c["name"]: c for c in insp.get_unique_constraints("compliance_requirement_sections")
        }
        assert section_unique["uq_compliance_requirement_sections_version_code"][
            "column_names"
        ] == ["framework_version_id", "code"]
        requirement_unique = {
            c["name"]: c for c in insp.get_unique_constraints("compliance_requirements")
        }
        assert requirement_unique["uq_compliance_requirements_version_code"]["column_names"] == [
            "framework_version_id",
            "code",
        ]
    finally:
        engine.dispose()


def test_compliance_control_tables_exist(database):
    """RF-06 adds the control management tables (migration 0020)."""
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    control_tables = (
        "compliance_control_categories",
        "compliance_controls",
        "compliance_control_requirement_mappings",
    )
    try:
        insp = sa.inspect(engine)
        for table in control_tables:
            assert insp.has_table(table), table

        control_columns = {c["name"] for c in insp.get_columns("compliance_controls")}
        assert {"objective", "scope_description", "category_id", "owner"} <= control_columns

        mapping_columns = {
            c["name"] for c in insp.get_columns("compliance_control_requirement_mappings")
        }
        assert {"mapping_type", "coverage", "rationale", "created_by"} <= mapping_columns

        control_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("compliance_controls")
        }
        assert control_fks["category_id"] == "compliance_control_categories"

        mapping_fks = {
            fk["constrained_columns"][0]: fk["referred_table"]
            for fk in insp.get_foreign_keys("compliance_control_requirement_mappings")
        }
        assert mapping_fks["control_id"] == "compliance_controls"
        assert mapping_fks["requirement_id"] == "compliance_requirements"

        category_unique = {
            c["name"]: c for c in insp.get_unique_constraints("compliance_control_categories")
        }
        assert category_unique["uq_compliance_control_categories_tenant_code"]["column_names"] == [
            "tenant_id",
            "code",
        ]
        control_unique = {c["name"]: c for c in insp.get_unique_constraints("compliance_controls")}
        assert control_unique["uq_compliance_controls_tenant_code"]["column_names"] == [
            "tenant_id",
            "code",
        ]
        mapping_unique = {
            c["name"]: c
            for c in insp.get_unique_constraints("compliance_control_requirement_mappings")
        }
        assert mapping_unique["uq_compliance_control_requirement_mappings_tenant_ctrl_req"][
            "column_names"
        ] == ["tenant_id", "control_id", "requirement_id"]
    finally:
        engine.dispose()


def test_risk_treatment_migration_downgrade_and_upgrade(database):
    """RF-04 migration 0018 is reversible without touching earlier tables."""
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    engine = sa.create_engine(settings.database_url, poolclass=sa.pool.NullPool)
    treatment_tables = (
        "risk_treatment_residual_assessments",
        "risk_treatment_actions",
        "risk_treatments",
    )
    try:
        insp = sa.inspect(engine)
        for table in treatment_tables:
            assert insp.has_table(table), table
        # RF-01/RF-02/RF-03 tables stay untouched by 0018
        assert insp.has_table("risks")
        assert insp.has_table("risk_assessments")
        assert insp.has_table("risk_scores")

        try:
            command.downgrade(cfg, "0017")
            insp = sa.inspect(engine)
            for table in treatment_tables:
                assert not insp.has_table(table), table
            assert insp.has_table("risks")
            assert insp.has_table("risk_scores")
        finally:
            command.upgrade(cfg, "head")
        insp = sa.inspect(engine)
        for table in treatment_tables:
            assert insp.has_table(table), table
        assert insp.has_table("risks")
    finally:
        engine.dispose()
