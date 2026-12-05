"""Contract shared with the agent network probe (Stage 7 S7.1, ADR-0009)."""

from __future__ import annotations

import ipaddress
import re

from packaging.version import InvalidVersion, Version

# Agents older than this cannot act as probes (fail closed).
MIN_AGENT_VERSION = "0.7.0"

KINDS = ("router", "switch", "firewall", "access_point", "printer", "ups", "other")
MIN_INTERVAL_SECONDS = 30
MAX_INTERVAL_SECONDS = 3600
# Bounded work per probe; the agent enforces the same cap.
MAX_TARGETS_PER_PROBE = 500
MAX_SAMPLES_PER_REQUEST = 500
MAX_INTERFACES = 256
MAX_SUPPLIES = 32

SNMP_VERSIONS = ("v2c", "v3")
V3_SECURITY_LEVELS = ("authNoPriv", "authPriv")
V3_AUTH_PROTOCOLS = ("SHA", "SHA256", "SHA512")
V3_PRIV_PROTOCOLS = ("AES", "AES256")

# A probe is considered gone when it has not polled for this many intervals.
STALE_INTERVALS = 3

# Hostnames: RFC 1123 labels, no scheme, port or path.
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


def normalize_address(value: str) -> str:
    """An IPv4/IPv6 literal or a hostname; anything else is rejected."""
    text = value.strip()
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        if not _HOSTNAME.match(text):
            raise ValueError("Dirección inválida: use una IP o un nombre de host.") from None
        return text.lower()
    if ip.is_multicast or ip.is_unspecified or ip.is_loopback:
        raise ValueError("La dirección no puede ser multicast, 0.0.0.0 ni loopback.")
    return str(ip)


def version_at_least(version: str, minimum: str) -> bool:
    try:
        return Version(version) >= Version(minimum)
    except InvalidVersion:
        return False
