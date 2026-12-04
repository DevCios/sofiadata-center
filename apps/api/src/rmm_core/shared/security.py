from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from rmm_core.config import Settings, get_settings
from rmm_core.shared.errors import AuthenticationError, DomainError

# Argon2id tuned to OWASP modern baseline (64 MiB, 3 iterations, parallelism 1)
_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)

PRIVILEGED_ROLES = frozenset({"platform_superadmin", "platform_operator", "tenant_admin"})
PLATFORM_ROLES = frozenset({"platform_superadmin", "platform_operator"})

ROLE_HIERARCHY: dict[str, int] = {
    "read_only": 10,
    "technician": 20,
    "tenant_admin": 30,
    "platform_operator": 40,
    "platform_superadmin": 50,
}


@dataclass(frozen=True)
class SecurityContext:
    user_id: uuid.UUID
    email: str
    session_id: uuid.UUID
    tenant_id: uuid.UUID | None
    role_code: str
    is_platform_scope: bool
    permissions: frozenset[str] = field(default_factory=frozenset)
    allowed_site_ids: tuple[uuid.UUID, ...] | None = None

    def has_permission(self, permission_code: str) -> bool:
        return permission_code in self.permissions

    def require_tenant_id(self) -> uuid.UUID:
        if self.tenant_id is None:
            raise DomainError(
                "Esta operación requiere seleccionar un tenant mediante X-Tenant-ID.",
                code="TENANT_CONTEXT_REQUIRED",
            )
        return self.tenant_id


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _get_fernet(settings: Settings) -> Fernet:
    key = settings.mfa_encryption_key.strip()
    if key:
        return Fernet(key.encode("utf-8"))
    # Deterministic dev-only derivation from jwt_secret_key; production MUST set MFA_ENCRYPTION_KEY
    digest = hashlib.sha256(f"mfa-key:{settings.jwt_secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_mfa_secret(secret: str, settings: Settings | None = None) -> bytes:
    cfg = settings or get_settings()
    return _get_fernet(cfg).encrypt(secret.encode("utf-8"))


def decrypt_mfa_secret(encrypted: bytes, settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    try:
        return _get_fernet(cfg).decrypt(encrypted).decode("utf-8")
    except InvalidToken as exc:
        raise AuthenticationError("Error al validar el secreto MFA.") from exc


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def build_totp_uri(secret: str, email: str, issuer_name: str) -> str:
    return pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name=issuer_name)


TOTP_VALID_WINDOW = 1


def match_totp_step(secret: str, code: str, *, now: datetime | None = None) -> int | None:
    """Return the TOTP time step the code belongs to (±1 step of drift), or None.

    Callers use the step to reject reuse of an already accepted code.
    """
    cleaned = code.strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != 6:
        return None
    totp = pyotp.TOTP(secret)
    current = now or datetime.now(timezone.utc)
    for offset in (0, -TOTP_VALID_WINDOW, TOTP_VALID_WINDOW):
        for_time = current + timedelta(seconds=offset * totp.interval)
        if hmac.compare_digest(totp.at(for_time), cleaned):
            return int(totp.timecode(for_time))
    return None


def create_access_token(
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    email: str,
    settings: Settings | None = None,
) -> str:
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "sid": str(session_id),
        "email": email,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.jwt_access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def create_mfa_challenge_token(
    *,
    user_id: uuid.UUID,
    settings: Settings | None = None,
) -> str:
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "mfa_challenge",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_token(token: str, *, expected_type: str, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(token, cfg.jwt_secret_key, algorithms=[cfg.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token expirado.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Token inválido.", code="INVALID_TOKEN") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Tipo de token inválido.", code="INVALID_TOKEN_TYPE")
    return payload
