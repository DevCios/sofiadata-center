"""MFA recovery codes: single use, rotation on re-enrolment and brute-force limit."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _enrol(client: TestClient, creds: dict[str, str], fresh_totp) -> tuple[str, list[str]]:  # type: ignore[no-untyped-def]
    access = client.post("/api/v1/auth/login", json=creds).json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}
    secret = client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
    confirm = client.post("/api/v1/auth/mfa/confirm", headers=headers, json={"code": fresh_totp(secret)})
    assert confirm.status_code == 200, confirm.text
    return secret, confirm.json()["recovery_codes"]


def _challenge(client: TestClient, creds: dict[str, str]) -> str:
    body = client.post("/api/v1/auth/login", json=creds).json()
    assert body["mfa_required_challenge"] is True
    return str(body["mfa_challenge_token"])


def _verify(client: TestClient, challenge: str, code: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/mfa/verify", json={"mfa_challenge_token": challenge, "code": code})


def test_recovery_code_signs_in_once(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    fresh_totp,  # type: ignore[no-untyped-def]
) -> None:
    _, codes = _enrol(client, superadmin_credentials, fresh_totp)
    assert len(codes) == 8

    # Accepted in lower case and without the hyphen
    raw = codes[0].replace("-", "").lower()
    ok = _verify(client, _challenge(client, superadmin_credentials), raw)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["access_token"]
    assert body["mfa_recovery_used"] is True
    assert body["recovery_codes_remaining"] == 7

    # The same code cannot be used twice
    replay = _verify(client, _challenge(client, superadmin_credentials), codes[0])
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "INVALID_MFA_CODE"

    # A made-up code in the right format is rejected
    fake = _verify(client, _challenge(client, superadmin_credentials), "ABCDEF-123456")
    assert fake.status_code == 401


def test_reenrolment_replaces_recovery_codes(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    fresh_totp,  # type: ignore[no-untyped-def]
) -> None:
    _, old_codes = _enrol(client, superadmin_credentials, fresh_totp)

    # Sign in with a recovery code and enrol a new authenticator
    signed_in = _verify(client, _challenge(client, superadmin_credentials), old_codes[0]).json()
    headers = {"Authorization": f"Bearer {signed_in['access_token']}"}
    new_secret = client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
    confirm = client.post("/api/v1/auth/mfa/confirm", headers=headers, json={"code": fresh_totp(new_secret)})
    assert confirm.status_code == 200, confirm.text
    new_codes = confirm.json()["recovery_codes"]

    # Old recovery codes are void; new ones and the new authenticator work
    assert _verify(client, _challenge(client, superadmin_credentials), old_codes[1]).status_code == 401
    assert _verify(client, _challenge(client, superadmin_credentials), new_codes[0]).status_code == 200
    totp_login = _verify(client, _challenge(client, superadmin_credentials), fresh_totp(new_secret))
    assert totp_login.status_code == 200
    assert totp_login.json()["mfa_recovery_used"] is False


def test_mfa_verify_is_rate_limited_per_user(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    fresh_totp,  # type: ignore[no-untyped-def]
) -> None:
    secret, _ = _enrol(client, superadmin_credentials, fresh_totp)
    challenge = _challenge(client, superadmin_credentials)
    for _ in range(5):
        assert _verify(client, challenge, "000000").status_code == 401

    # Even a correct code is refused once the budget is spent
    blocked = _verify(client, challenge, fresh_totp(secret))
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"


def test_successful_mfa_logins_do_not_spend_the_guess_budget(
    client: TestClient,
    superadmin_credentials: dict[str, str],
    fresh_totp,  # type: ignore[no-untyped-def]
) -> None:
    """Signing in often (several tabs, devices or test suites) never locks the user out."""
    secret, _ = _enrol(client, superadmin_credentials, fresh_totp)
    for _ in range(8):
        ok = _verify(client, _challenge(client, superadmin_credentials), fresh_totp(secret))
        assert ok.status_code == 200, ok.text

    # Wrong codes still do: after five failures even a correct code is refused.
    challenge = _challenge(client, superadmin_credentials)
    for _ in range(5):
        assert _verify(client, challenge, "000000").status_code == 401
    assert _verify(client, challenge, fresh_totp(secret)).status_code == 429
