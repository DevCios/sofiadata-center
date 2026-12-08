"""Stage 7 S7.5: Ansible playbooks for Linux endpoints (typed signed jobs) with RLS

Revision ID: 0013_stage7_ansible_playbooks
Revises: 0012_stage7_assets_rls
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_stage7_ansible_playbooks"
down_revision = "0012_stage7_assets_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("automation_playbooks",)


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
        "automation_playbooks",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("variables_schema", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="900"),
        _uuid("created_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_timestamps(),
        sa.CheckConstraint("timeout_seconds BETWEEN 60 AND 3600", name="ck_automation_playbooks_timeout"),
    )
    op.create_index("ix_automation_playbooks_tenant_id", "automation_playbooks", ["tenant_id"])
    for table in _TENANT_TABLES:
        _enable_rls(table)

    # Typed job kind for signed playbook runs (ADR-0012).
    op.drop_constraint("ck_automation_jobs_kind", "automation_jobs", type_="check")
    op.create_check_constraint(
        "ck_automation_jobs_kind", "automation_jobs", "kind IN ('script', 'software', 'patch', 'ansible')"
    )


def downgrade() -> None:
    # automation_jobs forces RLS, also for its owner: delete in platform scope.
    op.execute("SELECT set_config('app.is_platform_scope', 'true', true)")
    op.execute("DELETE FROM automation_jobs WHERE kind = 'ansible'")
    op.drop_constraint("ck_automation_jobs_kind", "automation_jobs", type_="check")
    op.create_check_constraint("ck_automation_jobs_kind", "automation_jobs", "kind IN ('script', 'software', 'patch')")
    for table in reversed(_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.drop_table(table)
