"""Stage 6 S6.2: WinGet catalog, deployments and typed automation jobs, with RLS

Revision ID: 0007_stage6_software_rls
Revises: 0006_stage6_patch_state_rls
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_stage6_software_rls"
down_revision = "0006_stage6_patch_state_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("software_catalog_items", "software_deployments")


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {table}_tenant_isolation ON {table}
        USING (
            current_setting('app.is_platform_scope', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('app.is_platform_scope', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rmm_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO rmm_app;
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    # Typed jobs (ADR-0008): a job is either a library script or a typed action.
    op.add_column(
        "automation_jobs",
        sa.Column("kind", sa.String(16), nullable=False, server_default="script"),
    )
    op.add_column(
        "automation_jobs",
        sa.Column("action", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.alter_column("automation_jobs", "script_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.create_check_constraint("ck_automation_jobs_kind", "automation_jobs", "kind IN ('script', 'software')")
    op.create_check_constraint(
        "ck_automation_jobs_script_matches_kind", "automation_jobs", "(kind = 'script') = (script_id IS NOT NULL)"
    )
    op.add_column(
        "automation_job_runs",
        sa.Column("result", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )

    op.create_table(
        "software_catalog_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("package_id", sa.String(128), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("pinned_version", sa.String(64), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "package_id", name="uq_software_catalog_tenant_package"),
    )
    op.create_index("ix_software_catalog_items_tenant_id", "software_catalog_items", ["tenant_id"])

    op.create_table(
        "software_deployments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "catalog_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("software_catalog_items.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("package_id", sa.String(128), nullable=False),
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_id", name="uq_software_deployments_job_id"),
        sa.CheckConstraint(
            "operation IN ('install', 'upgrade', 'uninstall')", name="ck_software_deployments_operation"
        ),
    )
    op.create_index("ix_software_deployments_tenant_id", "software_deployments", ["tenant_id"])
    op.create_index("ix_software_deployments_catalog_item_id", "software_deployments", ["catalog_item_id"])

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
        op.drop_table(table)
    op.drop_column("automation_job_runs", "result")
    op.drop_constraint("ck_automation_jobs_script_matches_kind", "automation_jobs", type_="check")
    op.drop_constraint("ck_automation_jobs_kind", "automation_jobs", type_="check")
    # Typed jobs have no script and cannot survive the downgrade.
    op.execute("DELETE FROM automation_jobs WHERE kind <> 'script'")
    op.alter_column("automation_jobs", "script_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_column("automation_jobs", "action")
    op.drop_column("automation_jobs", "kind")
