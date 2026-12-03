from __future__ import annotations

from fastapi.testclient import TestClient


def _login_headers(client: TestClient, email: str, password: str, tenant_id: str | None = None) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    if tenant_id:
        headers["X-Tenant-ID"] = tenant_id
    return headers


def test_multitenant_isolation_and_rbac_enforcement(
    client: TestClient,
    superadmin_credentials: dict[str, str],
) -> None:
    sa_headers = _login_headers(
        client,
        superadmin_credentials["email"],
        superadmin_credentials["password"],
    )

    # 1. Superadmin creates Tenant A and Tenant B
    tenant_a = client.post(
        "/api/v1/tenants",
        headers=sa_headers,
        json={"slug": "acme-corp", "name": "ACME Corp", "legal_name": "ACME S.A."},
    )
    assert tenant_a.status_code == 201
    tenant_a_id = tenant_a.json()["id"]

    tenant_b = client.post(
        "/api/v1/tenants",
        headers=sa_headers,
        json={"slug": "globex-inc", "name": "Globex Inc"},
    )
    assert tenant_b.status_code == 201
    tenant_b_id = tenant_b.json()["id"]

    # 2. Superadmin creates Tenant Admin for A, ReadOnly for A, and Tenant Admin for B
    admin_a_resp = client.post(
        "/api/v1/users",
        headers=sa_headers,
        json={
            "email": "admin@acme.example.com",
            "full_name": "Admin ACME",
            "password": "AcmeAdminPassword!2026",
            "role_code": "tenant_admin",
            "tenant_id": tenant_a_id,
        },
    )
    assert admin_a_resp.status_code == 201

    readonly_a_resp = client.post(
        "/api/v1/users",
        headers=sa_headers,
        json={
            "email": "viewer@acme.example.com",
            "full_name": "Viewer ACME",
            "password": "AcmeViewerPassword!2026",
            "role_code": "read_only",
            "tenant_id": tenant_a_id,
        },
    )
    assert readonly_a_resp.status_code == 201

    admin_b_resp = client.post(
        "/api/v1/users",
        headers=sa_headers,
        json={
            "email": "admin@globex.example.com",
            "full_name": "Admin Globex",
            "password": "GlobexAdminPassword!2026",
            "role_code": "tenant_admin",
            "tenant_id": tenant_b_id,
        },
    )
    assert admin_b_resp.status_code == 201

    admin_a_headers = _login_headers(client, "admin@acme.example.com", "AcmeAdminPassword!2026")
    viewer_a_headers = _login_headers(client, "viewer@acme.example.com", "AcmeViewerPassword!2026")
    admin_b_headers = _login_headers(client, "admin@globex.example.com", "GlobexAdminPassword!2026")

    # 3. Admin A creates Site + Department in Tenant A; Admin B creates Site in Tenant B
    site_a = client.post(
        "/api/v1/sites",
        headers=admin_a_headers,
        json={"code": "HQ-LIM", "name": "Sede Lima", "timezone": "America/Lima"},
    )
    assert site_a.status_code == 201
    site_a_id = site_a.json()["id"]

    dept_a = client.post(
        f"/api/v1/sites/{site_a_id}/departments",
        headers=admin_a_headers,
        json={"code": "IT-OPS", "name": "Operaciones TI"},
    )
    assert dept_a.status_code == 201

    site_b = client.post(
        "/api/v1/sites",
        headers=admin_b_headers,
        json={"code": "HQ-BOG", "name": "Sede Bogotá", "timezone": "America/Bogota"},
    )
    assert site_b.status_code == 201
    site_b_id = site_b.json()["id"]

    # 4. CROSS-TENANT ISOLATION CHECKS (Admin A MUST NOT access Tenant B resources)
    assert client.get(f"/api/v1/tenants/{tenant_b_id}", headers=admin_a_headers).status_code == 404
    assert client.get(f"/api/v1/sites/{site_b_id}", headers=admin_a_headers).status_code == 404
    assert client.post(
        f"/api/v1/sites/{site_b_id}/departments",
        headers=admin_a_headers,
        json={"code": "INTRUSION", "name": "Cross Tenant Attempt"},
    ).status_code == 404

    # Forging X-Tenant-ID header to Tenant B MUST be rejected with 403 TENANT_ACCESS_DENIED
    forged_headers = {**admin_a_headers, "X-Tenant-ID": tenant_b_id}
    forged_resp = client.get("/api/v1/sites", headers=forged_headers)
    assert forged_resp.status_code == 403
    assert forged_resp.json()["error"]["code"] == "TENANT_ACCESS_DENIED"

    # Admin A listing sites ONLY sees Tenant A sites
    sites_a_list = client.get("/api/v1/sites", headers=admin_a_headers).json()["items"]
    assert len(sites_a_list) == 1
    assert sites_a_list[0]["id"] == site_a_id

    # 5. RBAC & ANTI-PRIVILEGE-ESCALATION CHECKS
    # Read-only user cannot create sites or read audit logs
    assert client.post(
        "/api/v1/sites",
        headers=viewer_a_headers,
        json={"code": "UNAUTH", "name": "Unauthorized Site"},
    ).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=viewer_a_headers).status_code == 403

    # Tenant Admin A CANNOT create a Platform Superadmin (privilege escalation denied)
    esc = client.post(
        "/api/v1/users",
        headers=admin_a_headers,
        json={
            "email": "evil@acme.example.com",
            "full_name": "Evil Admin",
            "password": "EvilPassword!2026",
            "role_code": "platform_superadmin",
        },
    )
    assert esc.status_code == 403
    assert esc.json()["error"]["code"] == "PRIVILEGE_ESCALATION_DENIED"

    # 6. AUDIT LOGS CHECK — Tenant A sees only Tenant A events, including creations
    audit_a = client.get("/api/v1/audit-logs", headers=admin_a_headers)
    assert audit_a.status_code == 200
    audit_items = audit_a.json()["items"]
    assert len(audit_items) >= 2
    assert all(item["tenant_id"] == tenant_a_id for item in audit_items)
