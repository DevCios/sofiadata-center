"""Ed25519 signing of automation jobs dispatched to endpoint agents (ADR-0007)."""

from __future__ import annotations

import base64
import json
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from rmm_core.config import get_settings


def is_configured() -> bool:
    return bool(get_settings().job_signing_private_key.strip())


def _private_key() -> Ed25519PrivateKey:
    raw = base64.b64decode(get_settings().job_signing_private_key.strip(), validate=True)
    return Ed25519PrivateKey.from_private_bytes(raw)


def public_key_b64() -> str | None:
    """Public half pinned by agents at enrollment; None when signing is not configured."""
    if not is_configured():
        return None
    raw = _private_key().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def sign_job(payload: dict[str, Any]) -> tuple[str, str]:
    """Return (payload_b64, signature_b64). Agents verify the exact signed bytes."""
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = _private_key().sign(data)
    return base64.b64encode(data).decode("ascii"), base64.b64encode(signature).decode("ascii")
