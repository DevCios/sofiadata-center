from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from rmm_core.config import get_settings
from rmm_core.shared.db import Base

# Import all Stage 1 ORM models so metadata is populated for autogenerate
from rmm_core.modules.audit import models as _audit_models  # noqa: F401
from rmm_core.modules.departments import models as _department_models  # noqa: F401
from rmm_core.modules.identity import models as _identity_models  # noqa: F401
from rmm_core.modules.roles import models as _role_models  # noqa: F401
from rmm_core.modules.sites import models as _site_models  # noqa: F401
from rmm_core.modules.tenants import models as _tenant_models  # noqa: F401
from rmm_core.modules.users import models as _user_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
migration_url = settings.database_migration_url or settings.database_url
config.set_main_option("sqlalchemy.url", migration_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
