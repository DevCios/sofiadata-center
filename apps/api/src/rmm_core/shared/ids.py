from __future__ import annotations

import os
import time
import uuid


def uuid7() -> uuid.UUID:
    """Generate a time-ordered RFC 9562 UUIDv7 (compatible with Python 3.10+)."""
    timestamp_ms = time.time_ns() // 1_000_000
    rand_bytes = os.urandom(10)

    # 48-bit big-endian Unix timestamp in ms
    ts_bytes = timestamp_ms.to_bytes(6, byteorder="big")
    # Set version 7 (0111) in top 4 bits of byte 6
    b6 = (rand_bytes[0] & 0x0F) | 0x70
    b7 = rand_bytes[1]
    # Set RFC 4122 variant (10xx) in top 2 bits of byte 8
    b8 = (rand_bytes[2] & 0x3F) | 0x80
    raw = ts_bytes + bytes([b6, b7, b8]) + rand_bytes[3:10]
    return uuid.UUID(bytes=raw)
