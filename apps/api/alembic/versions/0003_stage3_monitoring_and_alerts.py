"""Stage 3 Inventory, Monitoring Metrics, Alerts & PostgreSQL RLS

Revision ID: 0003_stage3_monitoring_rls
Revises: 0002_stage2_devices_rls
Create Date: 2026-12-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_stage3_monitoring_rls"
down_revision = "0002_stage2_devices_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Support composite FK (device_id, tenant_id) -> devices(id, tenant_id)
    op.create_unique_constraint("uq_devices_id_tenant_id", "devices", ["id", "tenant_id"])

    op.create_table(
        "device_inventories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("hardware", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("software", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("services", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("processes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("windows_events", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_inventories_device_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_device_inventories_tenant_id", "device_inventories", ["tenant_id"])
    op.create_index("ix_device_inventories_device_id", "device_inventories", ["device_id"])

    op.create_table(
        "device_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="agent_native"),
        sa.Column("cpu_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("ram_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("disk_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("net_rx_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("net_tx_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("process_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("service_down_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("critical_events_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("raw_metrics", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_device_metrics_device_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_device_metrics_tenant_device_collected",
        "device_metrics",
        ["tenant_id", "device_id", "collected_at"],
    )

    op.create_table(
        "alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="warning"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("threshold_value", sa.Float(), nullable=False),
        sa.Column(
            "acknowledged_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_alerts_device_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_alerts_tenant_status", "alerts", ["tenant_id", "status"])
    op.create_index("ix_alerts_device_metric", "alerts", ["device_id", "metric_name"])

    for table in ("device_inventories", "device_metrics", "alerts"):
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
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE device_inventories, device_metrics, alerts TO rmm_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for table in ("alerts", "device_metrics", "device_inventories"):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    op.drop_table("alerts")
    op.drop_table("device_metrics")
    op.drop_table("device_inventories")
    op.drop_constraint("uq_devices_id_tenant_id", "devices", type_="unique")
