from __future__ import annotations

import base64
import os
from collections.abc import Generator

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-only-for-automated-unit-tests-minimum-64-chars-1234567890"

from rmm_core.cli.seed import seed_rbac  # noqa: E402
from rmm_core.config import get_settings  # noqa: E402
from rmm_core.main import create_app  # noqa: E402
from rmm_core.modules.users.models import User, UserMembership  # noqa: E402
from rmm_core.shared.db import Base, get_db  # noqa: E402
from rmm_core.shared.rate_limit import get_state_store  # noqa: E402
from rmm_core.shared.security import hash_password  # noqa: E402


@pytest.fixture()
def db_engine() -> Generator[Engine, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    factory = sessionmaker(bind=db_engine, autocommit=False, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        seed_rbac(session)
        session.commit()
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_engine: Engine, db_session: Session) -> Generator[TestClient, None, None]:
    get_settings.cache_clear()
    get_state_store.cache_clear()

    factory = sessionmaker(bind=db_engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def _override_get_db() -> Generator[Session, None, None]:
        sess = factory()
        try:
            yield sess
        finally:
            sess.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as test_client:
        yield test_client


def _forget_used_totp_steps() -> None:
    """Simulate a later TOTP window: drop burned steps from the in-memory test store."""
    nonces = get_state_store()._mem_nonces
    for key in [k for k in nonces if k.startswith("nonce:totp:")]:
        del nonces[key]


@pytest.fixture()
def fresh_totp(client: TestClient):  # type: ignore[no-untyped-def]
    """Return a current TOTP code as if a new 30 s window had started."""

    def _code(secret: str) -> str:
        _forget_used_totp_steps()
        return pyotp.TOTP(secret).now()

    return _code


@pytest.fixture()
def login(client: TestClient, fresh_totp):  # type: ignore[no-untyped-def]
    """Return auth headers, completing TOTP enrolment/challenge when MFA is required."""
    secrets_by_email: dict[str, str] = {}

    def _login(email: str, password: str) -> dict[str, str]:
        resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["mfa_required_challenge"]:
            code = fresh_totp(secrets_by_email[email])
            resp = client.post(
                "/api/v1/auth/mfa/verify",
                json={"mfa_challenge_token": data["mfa_challenge_token"], "code": code},
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
        headers = {"Authorization": f"Bearer {data['access_token']}"}
        if data["mfa_setup_required"]:
            setup = client.post("/api/v1/auth/mfa/setup", headers=headers)
            assert setup.status_code == 200, setup.text
            secrets_by_email[email] = setup.json()["secret"]
            confirm = client.post(
                "/api/v1/auth/mfa/confirm",
                headers=headers,
                json={"code": fresh_totp(secrets_by_email[email])},
            )
            assert confirm.status_code == 200, confirm.text
        return headers

    return _login


@pytest.fixture()
def superadmin_credentials(db_session: Session) -> dict[str, str]:
    from rmm_core.modules.roles.models import Role
    from sqlalchemy import select

    role = db_session.execute(select(Role).where(Role.code == "platform_superadmin")).scalar_one()
    password = "SuperSecurePassword!2026"
    admin = User(
        email="superadmin@example.com",
        full_name="Platform Superadmin",
        password_hash=hash_password(password),
        is_active=True,
        mfa_required=True,
    )
    db_session.add(admin)
    db_session.flush()
    db_session.add(
        UserMembership(user_id=admin.id, tenant_id=None, role_id=role.id, status="active")
    )
    db_session.commit()
    return {"email": admin.email, "password": password}


os.environ["JOB_SIGNING_PRIVATE_KEY"] = base64.b64encode(os.urandom(32)).decode("ascii")
