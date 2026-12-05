"""Stage 6 S6.3: maintenance windows and Windows Update deployments, with RLS

Revision ID: 0008_stage6_patch_rls
Revises: 0007_stage6_software_rls
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_stage6_patch_rls"
down_revision = "0007_stage6_software_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("maintenance_windows", "patch_deployments")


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
    op.drop_constraint("ck_automation_jobs_kind", "automation_jobs", type_="check")
    op.create_check_constraint(
        "ck_automation_jobs_kind", "automation_jobs", "kind IN ('script', 'software', 'patch')"
    )

    op.create_table(
        "maintenance_windows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("days_of_week", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "name", name="uq_maintenance_windows_tenant_name"),
        sa.CheckConstraint("duration_minutes BETWEEN 30 AND 720", name="ck_maintenance_windows_duration"),
    )
    op.create_index("ix_maintenance_windows_tenant_id", "maintenance_windows", ["tenant_id"])

    op.create_table(
        "patch_deployments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("kbs", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("classifications", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reboot_policy", sa.String(16), nullable=False, server_default="never"),
        sa.Column(
            "maintenance_window_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("maintenance_windows.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sites.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_id", name="uq_patch_deployments_job_id"),
        sa.CheckConstraint("reboot_policy IN ('never', 'if_required')", name="ck_patch_deployments_reboot"),
    )
    op.create_index("ix_patch_deployments_tenant_id", "patch_deployments", ["tenant_id"])
    op.create_index(
        "ix_patch_deployments_maintenance_window_id", "patch_deployments", ["maintenance_window_id"]
    )

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
        op.drop_table(table)
    # Patch jobs cannot exist without their kind.
    op.execute("DELETE FROM automation_jobs WHERE kind = 'patch'")
    op.drop_constraint("ck_automation_jobs_kind", "automation_jobs", type_="check")
    op.create_check_constraint("ck_automation_jobs_kind", "automation_jobs", "kind IN ('script', 'software')")
