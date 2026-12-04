from __future__ import annotations

import ipaddress

from fastapi import Request


def _is_trusted_proxy(host: str | None) -> bool:
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return False
    return address.is_private or address.is_loopback


def client_ip(request: Request) -> str | None:
    """Client address for rate limiting and audit.

    X-Forwarded-For is honoured only when the direct peer is an internal proxy,
    and only its last entry (written by that proxy) is used; earlier entries
    come from the client and can be forged.
    """
    peer = request.client.host if request.client else None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and _is_trusted_proxy(peer):
        return forwarded.split(",")[-1].strip() or peer
    return peer
