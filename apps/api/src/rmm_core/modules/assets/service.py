"""Asset lifecycle rules and the warranty sweep (ADR-0011)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from rmm_core.modules.assets.models import Asset, AssetEvent
from rmm_core.modules.audit.service import record_audit
from rmm_core.shared.errors import DomainError

WARRANTY_NOTICE_DAYS = 30

# in_stock <-> assigned <-> in_repair; retired is final.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "in_stock": ("assigned", "in_repair", "retired"),
    "assigned": ("in_stock", "in_repair", "retired"),
    "in_repair": ("in_stock", "assigned", "retired"),
    "retired": (),
}


def today_utc(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()


def warranty_state_for(status: str, expires_on: date | None, today: date) -> str:
    if status == "retired" or expires_on is None:
        return "none"
    if expires_on < today:
        return "expired"
    if expires_on <= today + timedelta(days=WARRANTY_NOTICE_DAYS):
        return "expiring"
    return "ok"


def days_left(expires_on: date | None, today: date) -> int | None:
    return None if expires_on is None else (expires_on - today).days


def add_event(
    db: Session, asset: Asset, kind: str, author_user_id: uuid.UUID | None, data: dict[str, Any] | None = None
) -> AssetEvent:
    event = AssetEvent(
        tenant_id=asset.tenant_id, asset_id=asset.id, kind=kind, author_user_id=author_user_id, data=data or {}
    )
    db.add(event)
    return event


def refresh_warranty(db: Session, asset: Asset, today: date) -> bool:
    """Recompute the warranty state; entering 'expiring' or 'expired' is recorded once."""
    new_state = warranty_state_for(asset.status, asset.warranty_expires_on, today)
    if new_state == asset.warranty_state:
        return False
    asset.warranty_state = new_state
    if new_state in ("expiring", "expired"):
        assert asset.warranty_expires_on is not None  # noqa: S101 - implied by the state
        kind = f"warranty_{new_state}"
        add_event(db, asset, kind, None, {"expires_on": asset.warranty_expires_on.isoformat()})
        record_audit(
            db,
            action=f"asset.{kind}",
            resource_type="asset",
            resource_id=asset.id,
            tenant_id=asset.tenant_id,
            actor_type="system",
            metadata={"asset_tag": asset.asset_tag, "expires_on": asset.warranty_expires_on.isoformat()},
        )
    return True


def change_status(
    db: Session,
    asset: Asset,
    *,
    new_status: str,
    assignee_name: str,
    assignee_email: str,
    note: str,
    author_user_id: uuid.UUID | None,
    now: datetime,
) -> None:
    old = asset.status
    if new_status == old and new_status != "assigned":
        raise DomainError("El activo ya está en ese estado.", code="ASSET_STATUS_UNCHANGED")
    if new_status != old and new_status not in TRANSITIONS[old]:
        raise DomainError("Cambio de estado no permitido.", code="ASSET_TRANSITION_INVALID")
    if new_status == "assigned" and not assignee_name:
        raise DomainError("Un activo asignado necesita responsable.", code="ASSET_ASSIGNEE_REQUIRED")
    previous = {"name": asset.assignee_name, "email": asset.assignee_email}
    if new_status == "assigned":
        if new_status == old and (assignee_name, assignee_email) == (asset.assignee_name, asset.assignee_email):
            raise DomainError("El activo ya está asignado a ese responsable.", code="ASSET_STATUS_UNCHANGED")
        asset.assignee_name, asset.assignee_email = assignee_name, assignee_email
    elif new_status in ("in_stock", "retired"):
        asset.assignee_name, asset.assignee_email = "", ""
    # In repair keeps the assignee: the asset usually goes back to the same person.
    asset.status = new_status
    if new_status == "retired":
        asset.retired_at = now
    add_event(
        db,
        asset,
        "status_changed",
        author_user_id,
        {
            "from": old,
            "to": new_status,
            "assignee_from": previous["name"],
            "assignee_to": asset.assignee_name,
            "note": note,
        },
    )
    refresh_warranty(db, asset, today_utc(now))


def warranty_sweep(db: Session, now: datetime) -> int:
    """Hourly: move warranty states as days pass (platform scope, every tenant)."""
    today = today_utc(now)
    assets = db.execute(
        select(Asset).where(Asset.warranty_expires_on.is_not(None)).with_for_update(skip_locked=True)
    ).scalars().all()
    return sum(1 for asset in assets if refresh_warranty(db, asset, today))
