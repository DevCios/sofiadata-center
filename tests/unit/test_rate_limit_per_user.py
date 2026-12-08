"""ADR-0013: API requests are limited per verified user, not per IP."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from rmm_core.config import get_settings
from tests.unit.test_software_deployments import _user


def test_each_user_has_its_own_quota(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "rl-a", "name": "RL A"}).json()["id"]
    first = _user(client, auth, login, tenant, "uno@rl-a.example.com", "technician")
    second = _user(client, auth, login, tenant, "dos@rl-a.example.com", "technician")

    # Both users come from the same address (the test client): only the user counts.
    monkeypatch.setattr(get_settings(), "api_user_rate_limit_per_minute", 5)
    first_h = {**first, "X-Tenant-ID": tenant}
    second_h = {**second, "X-Tenant-ID": tenant}
    for _ in range(5):
        assert client.get("/api/v1/devices", headers=first_h).status_code == 200

    blocked = client.get("/api/v1/devices", headers=first_h)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert blocked.headers["Retry-After"] == "60"

    # Another user behind the same IP is not affected.
    assert client.get("/api/v1/devices", headers=second_h).status_code == 200

    # A forged token never consumes anyone's quota: it is rejected before counting.
    forged = client.get("/api/v1/devices", headers={"Authorization": "Bearer x.y.z", "X-Tenant-ID": tenant})
    assert forged.status_code == 401
    for _ in range(4):
        assert client.get("/api/v1/devices", headers=second_h).status_code == 200
    assert client.get("/api/v1/devices", headers=second_h).status_code == 429
