"""Stage 7 S7.3: reports (schedules and generated runs) with RLS

Revision ID: 0011_stage7_reports_rls
Revises: 0010_stage7_service_desk_rls
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_stage7_reports_rls"
down_revision = "0010_stage7_service_desk_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("report_schedules", "report_runs")


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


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
    op.create_table(
        "report_schedules",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("report_type", sa.String(32), nullable=False),
        sa.Column("format", sa.String(8), nullable=False, server_default="html"),
        _uuid("site_id", nullable=True),
        sa.Column("frequency", sa.String(16), nullable=False),
        sa.Column("hour", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("weekday", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("day_of_month", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="America/Lima"),
        _uuid("owner_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(16), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("id", "tenant_id", name="uq_report_schedules_id_tenant"),
        sa.CheckConstraint(
            "report_type IN ('availability', 'patch_compliance', 'inventory', 'tickets_sla')",
            name="ck_report_schedules_type",
        ),
        sa.CheckConstraint("format IN ('csv', 'html')", name="ck_report_schedules_format"),
        sa.CheckConstraint("frequency IN ('daily', 'weekly', 'monthly')", name="ck_report_schedules_frequency"),
        sa.CheckConstraint("hour BETWEEN 0 AND 23", name="ck_report_schedules_hour"),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_report_schedules_weekday"),
        sa.CheckConstraint("day_of_month BETWEEN 1 AND 28", name="ck_report_schedules_day"),
        sa.ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_report_schedules_site_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_report_schedules_tenant_id", "report_schedules", ["tenant_id"])
    op.create_index("ix_report_schedules_due", "report_schedules", ["enabled", "next_run_at"])

    op.create_table(
        "report_runs",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("schedule_id", nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_type", sa.String(32), nullable=False),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("scope_site_ids", postgresql.JSONB(), nullable=True),
        _uuid("requested_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("file_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("content_type", sa.String(64), nullable=False, server_default=""),
        sa.Column("content", sa.LargeBinary(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        *_timestamps(),
        sa.UniqueConstraint("schedule_id", "scheduled_for", name="uq_report_runs_schedule_slot"),
        sa.CheckConstraint(
            "report_type IN ('availability', 'patch_compliance', 'inventory', 'tickets_sla')",
            name="ck_report_runs_type",
        ),
        sa.CheckConstraint("format IN ('csv', 'html')", name="ck_report_runs_format"),
        sa.CheckConstraint("status IN ('completed', 'failed')", name="ck_report_runs_status"),
    )
    # Deleting a schedule keeps its runs and only clears the link (tenant_id stays).
    op.execute(
        "ALTER TABLE report_runs ADD CONSTRAINT fk_report_runs_schedule_tenant FOREIGN KEY (schedule_id, tenant_id) "
        "REFERENCES report_schedules (id, tenant_id) ON DELETE SET NULL (schedule_id)"
    )
    op.create_index("ix_report_runs_tenant_id", "report_runs", ["tenant_id"])
    op.create_index("ix_report_runs_schedule_id", "report_runs", ["schedule_id"])
    op.create_index("ix_report_runs_tenant_created", "report_runs", ["tenant_id", "created_at"])
    op.create_index("ix_report_runs_expires", "report_runs", ["expires_at"])

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.drop_table(table)
