"""Stage 7 S7.1: network monitoring through an agent probe, with RLS (ADR-0009)

Revision ID: 0009_stage7_network_rls
Revises: 0008_stage6_patch_rls
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_stage7_network_rls"
down_revision = "0008_stage6_patch_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("network_credentials", "network_probes", "network_devices", "network_samples")


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return _uuid("tenant_id", nullable=False)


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
        "network_credentials",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("snmp_version", sa.String(8), nullable=False),
        sa.Column("username", sa.String(64), nullable=False, server_default=""),
        sa.Column("security_level", sa.String(16), nullable=False, server_default=""),
        sa.Column("auth_protocol", sa.String(16), nullable=False, server_default=""),
        sa.Column("priv_protocol", sa.String(16), nullable=False, server_default=""),
        sa.Column("secret_encrypted", sa.LargeBinary(), nullable=False),
        _uuid("created_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_network_credentials_id_tenant"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_network_credentials_tenant_name"),
        sa.CheckConstraint("snmp_version IN ('v2c', 'v3')", name="ck_network_credentials_version"),
    )
    op.create_index("ix_network_credentials_tenant_id", "network_credentials", ["tenant_id"])

    op.create_table(
        "network_probes",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("device_id", nullable=False),
        _uuid("site_id", nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        _uuid("created_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["device_id", "tenant_id"],
            ["devices.id", "devices.tenant_id"],
            name="fk_network_probes_device_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["site_id", "tenant_id"],
            ["sites.id", "sites.tenant_id"],
            name="fk_network_probes_site_tenant",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_network_probes_id_tenant"),
        sa.UniqueConstraint("device_id", name="uq_network_probes_device"),
    )
    op.create_index("ix_network_probes_tenant_id", "network_probes", ["tenant_id"])
    op.create_index("ix_network_probes_site_id", "network_probes", ["site_id"])

    op.create_table(
        "network_devices",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("site_id", nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("address", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        _uuid("credential_id", nullable=True),
        _uuid("probe_id", nullable=True),
        sa.Column("poll_interval_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(16), nullable=False, server_default="unknown"),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("sys_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("sys_descr", sa.Text(), nullable=False, server_default=""),
        sa.Column("uptime_seconds", sa.BigInteger(), nullable=True),
        sa.Column("interfaces", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("supplies", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("ups", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_error", sa.Text(), nullable=True),
        _uuid("created_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["site_id", "tenant_id"],
            ["sites.id", "sites.tenant_id"],
            name="fk_network_devices_site_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["credential_id", "tenant_id"],
            ["network_credentials.id", "network_credentials.tenant_id"],
            name="fk_network_devices_credential_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["probe_id", "tenant_id"],
            ["network_probes.id", "network_probes.tenant_id"],
            name="fk_network_devices_probe_tenant",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_network_devices_id_tenant"),
        sa.UniqueConstraint("tenant_id", "site_id", "address", name="uq_network_devices_site_address"),
        sa.CheckConstraint(
            "kind IN ('router', 'switch', 'firewall', 'access_point', 'printer', 'ups', 'other')",
            name="ck_network_devices_kind",
        ),
        sa.CheckConstraint("poll_interval_seconds BETWEEN 30 AND 3600", name="ck_network_devices_interval"),
        sa.CheckConstraint("status IN ('unknown', 'up', 'down')", name="ck_network_devices_status"),
    )
    for col in ("tenant_id", "site_id", "credential_id", "probe_id"):
        op.create_index(f"ix_network_devices_{col}", "network_devices", [col])

    op.create_table(
        "network_samples",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("network_device_id", nullable=False),
        _uuid("probe_id", nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reachable", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("snmp_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("interfaces_up", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("interfaces_down", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("in_errors", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("out_errors", sa.BigInteger(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["network_device_id", "tenant_id"],
            ["network_devices.id", "network_devices.tenant_id"],
            name="fk_network_samples_device_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_network_samples_tenant_id", "network_samples", ["tenant_id"])
    op.create_index("ix_network_samples_device_time", "network_samples", ["network_device_id", "collected_at"])

    # Alerts can now belong to a network device instead of an enrolled device.
    op.alter_column("alerts", "device_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.add_column("alerts", _uuid("network_device_id", nullable=True))
    op.create_index("ix_alerts_network_device_id", "alerts", ["network_device_id"])
    op.create_foreign_key(
        "fk_alerts_network_device_tenant",
        "alerts",
        "network_devices",
        ["network_device_id", "tenant_id"],
        ["id", "tenant_id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_alerts_single_subject", "alerts", "(device_id IS NULL) <> (network_device_id IS NULL)"
    )

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    op.execute("DELETE FROM alerts WHERE network_device_id IS NOT NULL")
    op.drop_constraint("ck_alerts_single_subject", "alerts", type_="check")
    op.drop_constraint("fk_alerts_network_device_tenant", "alerts", type_="foreignkey")
    op.drop_index("ix_alerts_network_device_id", table_name="alerts")
    op.drop_column("alerts", "network_device_id")
    op.alter_column("alerts", "device_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    for table in reversed(_TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
        op.drop_table(table)
