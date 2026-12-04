from __future__ import annotations

import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def parse_ed25519_public_key(b64_key: str) -> tuple[Ed25519PublicKey, str]:
    """Decode and validate a raw 32-byte base64-encoded Ed25519 public key.

    Returns (Ed25519PublicKey, sha256_hex_fingerprint).
    """
    try:
        raw = base64.b64decode(b64_key.strip(), validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 encoding for Ed25519 public key.") from exc

    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be exactly 32 raw bytes.")

    pub = Ed25519PublicKey.from_public_bytes(raw)
    fingerprint = hashlib.sha256(raw).hexdigest()
    return pub, fingerprint


def build_canonical_signing_payload(
    *,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> bytes:
    """Build deterministic canonical payload signed by the Endpoint Agent."""
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{body_hash}"
    return canonical.encode("utf-8")


def verify_agent_signature(
    *,
    public_key_b64: str,
    signature_b64: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> bool:
    """Verify Ed25519 signature over canonical request payload."""
    try:
        pub, _ = parse_ed25519_public_key(public_key_b64)
        sig_bytes = base64.b64decode(signature_b64.strip(), validate=True)
        if len(sig_bytes) != 64:
            return False
        payload = build_canonical_signing_payload(
            method=method,
            path=path,
            timestamp=timestamp,
            nonce=nonce,
            body=body,
        )
        pub.verify(sig_bytes, payload)
        return True
    except (ValueError, InvalidSignature):
        return False
