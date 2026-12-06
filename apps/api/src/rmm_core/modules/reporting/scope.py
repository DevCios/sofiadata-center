"""Whose data a report may contain (ADR-0010).

On demand, the scope is the caller's. A scheduled report runs with its
owner's scope, recomputed on every run from their current membership.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.users.models import User, UserMembership
from rmm_core.shared.security import PLATFORM_ROLES, SecurityContext

# Permission needed on the data source of each report type.
SOURCE_PERMISSION = {
    "availability": "devices:read",
    "patch_compliance": "monitoring:read",
    "inventory": "monitoring:read",
    "tickets_sla": "tickets:read",
}


@dataclass(frozen=True)
class ReportScope:
    tenant_id: uuid.UUID
    permissions: frozenset[str]
    # None: every site of the tenant.
    allowed_site_ids: tuple[uuid.UUID, ...] | None = None

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def can_generate(self, report_type: str) -> bool:
        return self.can("reports:read") and self.can(SOURCE_PERMISSION[report_type])

    def site_allowed(self, site_id: uuid.UUID | None) -> bool:
        """A restricted user can pick one of their sites; no site means all of theirs."""
        if self.allowed_site_ids is None or site_id is None:
            return True
        return site_id in self.allowed_site_ids

    def effective_sites(self, site_id: uuid.UUID | None) -> tuple[uuid.UUID, ...] | None:
        """Sites the report content is limited to (None = the whole tenant)."""
        if site_id is not None:
            return (site_id,)
        return self.allowed_site_ids


def scope_from_context(ctx: SecurityContext) -> ReportScope:
    return ReportScope(
        tenant_id=ctx.require_tenant_id(),
        permissions=ctx.permissions,
        allowed_site_ids=ctx.allowed_site_ids,
    )


def owner_scope(db: Session, tenant_id: uuid.UUID, owner_user_id: uuid.UUID | None) -> ReportScope | str:
    """The owner's current scope in the tenant, or the reason it no longer exists."""
    if owner_user_id is None:
        return "La programación no tiene dueño (usuario eliminado)."
    user = db.execute(
        select(User).where(User.id == owner_user_id, User.is_active.is_(True), User.deleted_at.is_(None))
    ).scalar_one_or_none()
    if user is None:
        return "El dueño de la programación está inactivo."
    memberships = db.execute(
        select(UserMembership).where(UserMembership.user_id == user.id, UserMembership.status == "active")
    ).scalars().all()
    platform = [m for m in memberships if m.tenant_id is None and m.role.code in PLATFORM_ROLES]
    tenant = [m for m in memberships if m.tenant_id == tenant_id]
    membership = platform[0] if platform else (tenant[0] if tenant else None)
    if membership is None:
        return "El dueño de la programación ya no pertenece a la empresa."
    allowed = (
        tuple(uuid.UUID(s) for s in membership.allowed_site_ids)
        if membership.tenant_id is not None and membership.allowed_site_ids
        else None
    )
    return ReportScope(
        tenant_id=tenant_id,
        permissions=frozenset(p.code for p in membership.role.permissions),
        allowed_site_ids=allowed,
    )
