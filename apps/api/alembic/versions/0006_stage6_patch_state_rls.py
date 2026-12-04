"""Stage 6 S6.1: per-device Windows Update state with PostgreSQL RLS

Revision ID: 0006_stage6_patch_state_rls
Revises: 0005_stage5_automation_rls
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_stage6_patch_state_rls"
down_revision = "0005_stage5_automation_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_patch_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pending", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("installed", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("pending_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reboot_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_patch_states_device_tenant",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("device_id", name="uq_device_patch_states_device_id"),
    )
    op.create_index("ix_device_patch_states_tenant_id", "device_patch_states", ["tenant_id"])

    op.execute("ALTER TABLE device_patch_states ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE device_patch_states FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY device_patch_states_tenant_isolation ON device_patch_states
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
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rmm_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE device_patch_states TO rmm_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE device_patch_states DISABLE ROW LEVEL SECURITY;")
    op.drop_table("device_patch_states")
