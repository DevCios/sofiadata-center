"""Encryption of SNMP credentials at rest (ADR-0009)."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from rmm_core.config import Settings, get_settings
from rmm_core.shared.errors import DomainError


def _fernet(settings: Settings) -> Fernet:
    key = settings.network_credentials_key.strip()
    if key:
        return Fernet(key.encode("utf-8"))
    # Development only: production refuses to start without NETWORK_CREDENTIALS_KEY.
    digest = hashlib.sha256(f"network-credentials:{settings.jwt_secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(secret: dict[str, str], settings: Settings | None = None) -> bytes:
    raw = json.dumps(secret, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _fernet(settings or get_settings()).encrypt(raw)


def decrypt_secret(token: bytes, settings: Settings | None = None) -> dict[str, Any]:
    try:
        data = json.loads(_fernet(settings or get_settings()).decrypt(token))
    except (InvalidToken, ValueError) as exc:
        raise DomainError(
            "No se pudo descifrar la credencial SNMP; revise NETWORK_CREDENTIALS_KEY.",
            code="NETWORK_CREDENTIAL_UNREADABLE",
        ) from exc
    if not isinstance(data, dict):
        raise DomainError("Credencial SNMP corrupta.", code="NETWORK_CREDENTIAL_UNREADABLE")
    return data
