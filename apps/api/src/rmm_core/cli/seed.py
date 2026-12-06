from __future__ import annotations

import logging
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rmm_core.config import get_settings
from rmm_core.modules.assets import models as _assets_models  # noqa: F401
from rmm_core.modules.audit.service import record_audit
from rmm_core.modules.automation import models as _automation_models  # noqa: F401
from rmm_core.modules.departments import models as _departments_models  # noqa: F401
from rmm_core.modules.devices import models as _devices_models  # noqa: F401
from rmm_core.modules.identity import models as _identity_models  # noqa: F401
from rmm_core.modules.monitoring import models as _monitoring_models  # noqa: F401
from rmm_core.modules.network import models as _network_models  # noqa: F401
from rmm_core.modules.remote_access import models as _remote_access_models  # noqa: F401
from rmm_core.modules.reporting import models as _reporting_models  # noqa: F401
from rmm_core.modules.roles.catalog import SYSTEM_PERMISSIONS, SYSTEM_ROLES
from rmm_core.modules.roles.models import Permission, Role
from rmm_core.modules.sites import models as _sites_models  # noqa: F401
from rmm_core.modules.tenants import models as _tenants_models  # noqa: F401
from rmm_core.modules.tickets import models as _tickets_models  # noqa: F401
from rmm_core.modules.users.models import User, UserMembership
from rmm_core.shared.db import get_session_factory
from rmm_core.shared.logging import configure_logging
from rmm_core.shared.rls import apply_rls_context
from rmm_core.shared.security import hash_password

logger = logging.getLogger(__name__)


def seed_rbac(db: Session) -> dict[str, Role]:
    """Idempotently seed canonical permissions and 5 system roles."""
    perm_map: dict[str, Permission] = {}
    for p_seed in SYSTEM_PERMISSIONS:
        perm = db.execute(select(Permission).where(Permission.code == p_seed.code)).scalar_one_or_none()
        if perm is None:
            perm = Permission(
                code=p_seed.code,
                domain=p_seed.domain,
                description=p_seed.description,
            )
            db.add(perm)
            db.flush()
        perm_map[perm.code] = perm

    role_map: dict[str, Role] = {}
    for r_seed in SYSTEM_ROLES:
        role = db.execute(select(Role).where(Role.code == r_seed.code)).scalar_one_or_none()
        if role is None:
            role = Role(
                code=r_seed.code,
                name=r_seed.name,
                scope=r_seed.scope,
                is_system=True,
                requires_mfa=r_seed.requires_mfa,
            )
            db.add(role)
            db.flush()
        role.permissions = [perm_map[code] for code in r_seed.permissions]
        role_map[role.code] = role

    db.flush()
    return role_map


def seed_bootstrap_superadmin(db: Session, role_map: dict[str, Role]) -> User | None:
    """Create initial Platform Superadmin ONLY when DB has zero users and password is set."""
    settings = get_settings()
    user_count = int(db.execute(select(func.count()).select_from(User)).scalar_one())
    if user_count > 0:
        logger.info("Users already exist (%d); skipping bootstrap superadmin.", user_count)
        return None

    if len(settings.bootstrap_admin_password) < 12:
        logger.warning(
            "BOOTSTRAP_ADMIN_PASSWORD not set or < 12 chars; skipping bootstrap superadmin creation."
        )
        return None

    admin = User(
        email=settings.bootstrap_admin_email.strip().lower(),
        full_name=settings.bootstrap_admin_name.strip(),
        password_hash=hash_password(settings.bootstrap_admin_password),
        is_active=True,
        mfa_required=True,
    )
    db.add(admin)
    db.flush()

    db.add(
        UserMembership(
            user_id=admin.id,
            tenant_id=None,
            role_id=role_map["platform_superadmin"].id,
            status="active",
        )
    )
    record_audit(
        db,
        action="system.bootstrap_superadmin_created",
        resource_type="user",
        resource_id=admin.id,
        actor_type="system",
        outcome="success",
        metadata={"email": admin.email},
    )
    return admin


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    session_factory = get_session_factory()
    with session_factory() as db:
        apply_rls_context(db, tenant_id=None, is_platform_scope=True)
        role_map = seed_rbac(db)
        seed_bootstrap_superadmin(db, role_map)
        db.commit()
    logger.info("Seed completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
