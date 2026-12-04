from __future__ import annotations

import pyotp
from fastapi.testclient import TestClient


def test_health_and_brand_agnostic_endpoints(client: TestClient) -> None:
    live = client.get("/api/v1/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert "X-Correlation-ID" in live.headers

    ready = client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    branding = client.get("/api/v1/branding")
    assert branding.status_code == 200
    body = branding.json()
    assert "product_name" in body
    assert "theme" in body


def test_login_refresh_rotation_and_replay_detection(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    login_resp = client.post("/api/v1/auth/login", json=superadmin_credentials)
    assert login_resp.status_code == 200
    data = login_resp.json()
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["mfa_setup_required"] is True

    original_refresh = data["refresh_token"]

    # Rotate refresh token once -> succeeds
    rot1 = client.post("/api/v1/auth/refresh", json={"refresh_token": original_refresh})
    assert rot1.status_code == 200
    rotated_access = rot1.json()["access_token"]
    assert rotated_access

    # Replay the already-rotated original refresh token -> theft detection revokes whole family!
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": original_refresh})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSE"

    # Even the newly issued rotated access token must now be revoked immediately
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {rotated_access}"})
    assert me.status_code == 401


def test_mfa_totp_enrollment_and_login_challenge(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    fresh_totp,  # type: ignore[no-untyped-def]
) -> None:
    login = client.post("/api/v1/auth/login", json=superadmin_credentials)
    access = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    setup = client.post("/api/v1/auth/mfa/setup", headers=headers)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    assert "otpauth://totp/" in setup.json()["provisioning_uri"]

    valid_code = pyotp.TOTP(secret).now()
    confirm = client.post("/api/v1/auth/mfa/confirm", headers=headers, json={"code": valid_code})
    assert confirm.status_code == 200
    assert confirm.json()["is_mfa_enabled"] is True
    assert len(confirm.json()["recovery_codes"]) == 8

    # Next login MUST issue MFA challenge instead of full tokens
    login2 = client.post("/api/v1/auth/login", json=superadmin_credentials)
    assert login2.status_code == 200
    body2 = login2.json()
    assert body2["mfa_required_challenge"] is True
    assert body2["access_token"] is None
    challenge = body2["mfa_challenge_token"]

    # Wrong MFA code rejected
    bad_mfa = client.post(
        "/api/v1/auth/mfa/verify",
        json={"mfa_challenge_token": challenge, "code": "000000"},
    )
    assert bad_mfa.status_code == 401

    # The code already spent on enrolment cannot be replayed at login
    reused = client.post(
        "/api/v1/auth/mfa/verify",
        json={"mfa_challenge_token": challenge, "code": valid_code},
    )
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "INVALID_MFA_CODE"

    # Correct MFA code from a new window issues tokens
    good_code = fresh_totp(secret)
    good_mfa = client.post(
        "/api/v1/auth/mfa/verify",
        json={"mfa_challenge_token": challenge, "code": good_code},
    )
    assert good_mfa.status_code == 200
    assert good_mfa.json()["access_token"]

    # Replaying that same code on a new challenge is rejected
    challenge2 = client.post("/api/v1/auth/login", json=superadmin_credentials).json()["mfa_challenge_token"]
    replay = client.post(
        "/api/v1/auth/mfa/verify",
        json={"mfa_challenge_token": challenge2, "code": good_code},
    )
    assert replay.status_code == 401


def test_logout_revokes_access_token_immediately(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    access = client.post("/api/v1/auth/login", json=superadmin_credentials).json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_mandatory_mfa_blocks_api_until_enrolled(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    access = client.post("/api/v1/auth/login", json=superadmin_credentials).json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    blocked = client.get("/api/v1/tenants", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "MFA_SETUP_REQUIRED"
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    secret = client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
    client.post("/api/v1/auth/mfa/confirm", headers=headers, json={"code": pyotp.TOTP(secret).now()})
    assert client.get("/api/v1/tenants", headers=headers).status_code == 200
