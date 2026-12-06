"""Stage 7 S7.4: IT asset lifecycle and warranty notices with RLS

Revision ID: 0012_stage7_assets_rls
Revises: 0011_stage7_reports_rls
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_stage7_assets_rls"
down_revision = "0011_stage7_reports_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("assets", "asset_events")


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


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


_CATEGORIES = ("laptop", "desktop", "server", "network", "printer", "monitor", "phone", "peripheral", "other")
_STATUSES = ("in_stock", "assigned", "in_repair", "retired")
_WARRANTY = ("none", "ok", "expiring", "expired")
_EVENT_KINDS = ("created", "updated", "status_changed", "warranty_expiring", "warranty_expired")


def upgrade() -> None:
    op.create_table(
        "assets",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("asset_tag", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("category", sa.String(24), nullable=False, server_default="other"),
        sa.Column("manufacturer", sa.String(120), nullable=False, server_default=""),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("serial_number", sa.String(120), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="in_stock"),
        _uuid("site_id", nullable=True),
        _uuid("department_id", nullable=True),
        _uuid("device_id", nullable=True),
        _uuid("network_device_id", nullable=True),
        sa.Column("assignee_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("assignee_email", sa.String(254), nullable=False, server_default=""),
        sa.Column("supplier", sa.String(120), nullable=False, server_default=""),
        sa.Column("purchase_date", sa.Date(), nullable=True),
        sa.Column("purchase_cost", sa.Numeric(12, 2), nullable=True),
        sa.Column("warranty_expires_on", sa.Date(), nullable=True),
        sa.Column("warranty_state", sa.String(16), nullable=False, server_default="none"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        _uuid("created_by_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("id", "tenant_id", name="uq_assets_id_tenant"),
        sa.UniqueConstraint("tenant_id", "asset_tag", name="uq_assets_tenant_tag"),
        sa.UniqueConstraint("device_id", name="uq_assets_device"),
        sa.UniqueConstraint("network_device_id", name="uq_assets_network_device"),
        sa.CheckConstraint(f"category IN ({_in(_CATEGORIES)})", name="ck_assets_category"),
        sa.CheckConstraint(f"status IN ({_in(_STATUSES)})", name="ck_assets_status"),
        sa.CheckConstraint(f"warranty_state IN ({_in(_WARRANTY)})", name="ck_assets_warranty_state"),
        sa.CheckConstraint("device_id IS NULL OR network_device_id IS NULL", name="ck_assets_single_link"),
        sa.CheckConstraint("status <> 'assigned' OR assignee_name <> ''", name="ck_assets_assigned_has_assignee"),
        sa.CheckConstraint("purchase_cost IS NULL OR purchase_cost >= 0", name="ck_assets_cost"),
        sa.ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_assets_site_tenant",
            ondelete="RESTRICT",
        ),
    )
    # Deleting a department, device or network device keeps the asset and only
    # clears the link (PostgreSQL 15+ column list keeps tenant_id intact).
    for column, target, name in (
        ("department_id", "departments", "fk_assets_department_tenant"),
        ("device_id", "devices", "fk_assets_device_tenant"),
        ("network_device_id", "network_devices", "fk_assets_network_device_tenant"),
    ):
        op.execute(
            f"ALTER TABLE assets ADD CONSTRAINT {name} FOREIGN KEY ({column}, tenant_id) "
            f"REFERENCES {target} (id, tenant_id) ON DELETE SET NULL ({column})"
        )
    op.create_index("ix_assets_tenant_id", "assets", ["tenant_id"])
    op.create_index("ix_assets_tenant_status", "assets", ["tenant_id", "status"])
    op.create_index("ix_assets_warranty", "assets", ["warranty_expires_on"])
    op.create_index("ix_assets_site_id", "assets", ["site_id"])
    op.create_index("ix_assets_department_id", "assets", ["department_id"])

    op.create_table(
        "asset_events",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("asset_id", nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        _uuid("author_user_id", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("data", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        *_timestamps(),
        sa.CheckConstraint(f"kind IN ({_in(_EVENT_KINDS)})", name="ck_asset_events_kind"),
        sa.ForeignKeyConstraint(
            ["asset_id", "tenant_id"], ["assets.id", "assets.tenant_id"], name="fk_asset_events_asset_tenant",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_asset_events_tenant_id", "asset_events", ["tenant_id"])
    op.create_index("ix_asset_events_asset_time", "asset_events", ["asset_id", "created_at"])

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.drop_table(table)
