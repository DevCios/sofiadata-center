"""Stage 4 Remote Access (MeshCentral Adapter): Policies, Sessions & PostgreSQL RLS

Revision ID: 0004_stage4_remote_access_rls
Revises: 0003_stage3_monitoring_rls
Create Date: 2026-12-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_stage4_remote_access_rls"
down_revision = "0003_stage3_monitoring_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remote_access_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("require_user_consent", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("allow_unattended_access", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "allowed_modes",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[\"desktop\",\"terminal\",\"files\"]'::jsonb"),
        ),
        sa.Column("max_session_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_remote_access_policies_tenant_id", "remote_access_policies", ["tenant_id"])

    op.create_table(
        "remote_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "technician_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="meshcentral"),
        sa.Column("mode", sa.String(length=24), nullable=False, server_default="desktop"),
        sa.Column("access_type", sa.String(length=24), nullable=False, server_default="attended"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="awaiting_consent"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("consent_required", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("consent_granted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_session_ref", sa.String(length=128), nullable=True),
        sa.Column("launch_url", sa.Text(), nullable=True),
        sa.Column("provider_configured", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_remote_sessions_device_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_remote_sessions_tenant_status", "remote_sessions", ["tenant_id", "status"])
    op.create_index("ix_remote_sessions_device_id", "remote_sessions", ["device_id"])

    for table in ("remote_access_policies", "remote_sessions"):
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
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rmm_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE remote_access_policies, remote_sessions TO rmm_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for table in ("remote_sessions", "remote_access_policies"):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    op.drop_table("remote_sessions")
    op.drop_table("remote_access_policies")
