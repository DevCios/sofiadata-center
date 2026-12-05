"""Stage 7 S7.2: Service Desk (tickets, history, SLA settings) with RLS

Revision ID: 0010_stage7_service_desk_rls
Revises: 0009_stage7_network_rls
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_stage7_service_desk_rls"
down_revision = "0009_stage7_network_rls"
branch_labels = None
depends_on = None

_TENANT_TABLES = ("service_desk_settings", "tickets", "ticket_events")


def _uuid(name: str, *args: object, **kw: object) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)  # type: ignore[arg-type]


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def _user_fk(name: str) -> sa.Column:  # type: ignore[type-arg]
    return _uuid(name, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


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
    op.create_unique_constraint("uq_alerts_id_tenant", "alerts", ["id", "tenant_id"])

    op.create_table(
        "service_desk_settings",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="America/Lima"),
        sa.Column("workdays", postgresql.JSONB(), nullable=False, server_default=sa.text("'[0,1,2,3,4]'::jsonb")),
        sa.Column("business_start", sa.String(5), nullable=False, server_default="08:00"),
        sa.Column("business_end", sa.String(5), nullable=False, server_default="18:00"),
        sa.Column("holidays", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("targets", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("auto_ticket_critical_alerts", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("auto_ticket_since", sa.DateTime(timezone=True), nullable=True),
        _user_fk("escalation_user_id"),
        sa.Column("next_ticket_number", sa.Integer(), nullable=False, server_default="1"),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", name="uq_service_desk_settings_tenant"),
        sa.CheckConstraint("next_ticket_number >= 1", name="ck_service_desk_settings_number"),
    )

    op.create_table(
        "tickets",
        _uuid("id", primary_key=True),
        _tenant(),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("priority", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("source", sa.String(16), nullable=False, server_default="manual"),
        sa.Column("requester", sa.String(120), nullable=False, server_default=""),
        _uuid("site_id", nullable=True),
        _uuid("device_id", nullable=True),
        _uuid("network_device_id", nullable=True),
        _uuid("alert_id", nullable=True),
        _user_fk("assignee_user_id"),
        _user_fk("created_by_user_id"),
        _user_fk("escalated_to_user_id"),
        sa.Column("escalation_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("response_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolution_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sla_paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_breached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resolution_breached", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_timestamps(),
        sa.UniqueConstraint("id", "tenant_id", name="uq_tickets_id_tenant"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_tickets_tenant_number"),
        sa.UniqueConstraint("alert_id", name="uq_tickets_alert"),
        sa.CheckConstraint("priority IN ('low', 'medium', 'high', 'critical')", name="ck_tickets_priority"),
        sa.CheckConstraint(
            "status IN ('new', 'in_progress', 'on_hold', 'resolved', 'closed')", name="ck_tickets_status"
        ),
        sa.CheckConstraint("source IN ('manual', 'alert')", name="ck_tickets_source"),
        sa.CheckConstraint(
            "device_id IS NULL OR network_device_id IS NULL", name="ck_tickets_single_subject"
        ),
        sa.ForeignKeyConstraint(
            ["site_id", "tenant_id"], ["sites.id", "sites.tenant_id"], name="fk_tickets_site_tenant",
            ondelete="RESTRICT",
        ),
    )
    # Deleting a device, network device or alert keeps the ticket and only
    # clears the link (PostgreSQL 15+ column list keeps tenant_id intact).
    for column, target, name in (
        ("device_id", "devices", "fk_tickets_device_tenant"),
        ("network_device_id", "network_devices", "fk_tickets_network_device_tenant"),
        ("alert_id", "alerts", "fk_tickets_alert_tenant"),
    ):
        op.execute(
            f"ALTER TABLE tickets ADD CONSTRAINT {name} FOREIGN KEY ({column}, tenant_id) "
            f"REFERENCES {target} (id, tenant_id) ON DELETE SET NULL ({column})"
        )
    op.create_index("ix_tickets_tenant_id", "tickets", ["tenant_id"])
    op.create_index("ix_tickets_tenant_status", "tickets", ["tenant_id", "status"])
    op.create_index("ix_tickets_open_deadlines", "tickets", ["status", "resolution_due_at"])
    for col in ("site_id", "device_id", "network_device_id", "assignee_user_id"):
        op.create_index(f"ix_tickets_{col}", "tickets", [col])

    op.create_table(
        "ticket_events",
        _uuid("id", primary_key=True),
        _tenant(),
        _uuid("ticket_id", nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        _user_fk("author_user_id"),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("data", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["ticket_id", "tenant_id"], ["tickets.id", "tickets.tenant_id"], name="fk_ticket_events_ticket_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "kind IN ('created', 'comment', 'internal_note', 'status_changed', 'assigned', "
            "'priority_changed', 'updated', 'sla_breached', 'escalated')",
            name="ck_ticket_events_kind",
        ),
    )
    op.create_index("ix_ticket_events_tenant_id", "ticket_events", ["tenant_id"])
    op.create_index("ix_ticket_events_ticket_time", "ticket_events", ["ticket_id", "created_at"])

    for table in _TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.drop_table(table)
    op.drop_constraint("uq_alerts_id_tenant", "alerts", type_="unique")
