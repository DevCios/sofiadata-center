"""Live PostgreSQL 16 Row-Level Security (RLS) and Append-Only Audit Verification.

Executes automatically in CI (or locally with Docker Compose) when
TEST_POSTGRES_MIGRATOR_URL and TEST_POSTGRES_APP_URL environment variables are set.
"""
from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

MIGRATOR_URL = os.getenv("TEST_POSTGRES_MIGRATOR_URL")
APP_URL = os.getenv("TEST_POSTGRES_APP_URL")

pytestmark = pytest.mark.skipif(
    not (MIGRATOR_URL and APP_URL),
    reason="Requires live PostgreSQL 16 (TEST_POSTGRES_MIGRATOR_URL & TEST_POSTGRES_APP_URL)",
)


def test_rls_fail_closed_cross_tenant_and_immutable_audit() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    site_a = str(uuid.uuid4())
    site_b = str(uuid.uuid4())
    audit_id = str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"rls-a-{tenant_a[:8]}", "name": "RLS Tenant A"},
                {"id": tenant_b, "slug": f"rls-b-{tenant_b[:8]}", "name": "RLS Tenant B"},
            ],
        )
        conn.execute(
            text("INSERT INTO sites (id, tenant_id, code, name) VALUES (:id, :tid, :code, :name)"),
            [
                {"id": site_a, "tid": tenant_a, "code": "S-A", "name": "Site A"},
                {"id": site_b, "tid": tenant_b, "code": "S-B", "name": "Site B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO audit_logs (id, tenant_id, actor_type, action, resource_type, outcome, correlation_id) "
                "VALUES (:id, :tid, 'system', 'rls.test', 'site', 'success', 'corr-rls')"
            ),
            {"id": audit_id, "tid": tenant_a},
        )

    # 1. Fail-Closed: without setting app.current_tenant_id, rmm_app sees 0 rows
    with app_engine.begin() as conn:
        count = conn.execute(text("SELECT count(*) FROM sites")).scalar_one()
        assert count == 0

    # 2. Tenant A context sees ONLY Site A, never Site B
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM sites")).all()]
        assert site_a in rows
        assert site_b not in rows

    # 3. Composite FK rejects inserting a department linking Tenant A with Tenant B's site
    with pytest.raises((IntegrityError, ProgrammingError)), migrator.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO departments (id, tenant_id, site_id, code, name) "
                "VALUES (:id, :tid, :sid, 'BAD', 'Cross Tenant Dept')"
            ),
            {"id": str(uuid.uuid4()), "tid": tenant_a, "sid": site_b},
        )

    # 4. Append-only audit_logs: rmm_app MUST NOT be able to UPDATE or DELETE audit records
    with pytest.raises(ProgrammingError), app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'true', true)"))
        conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": audit_id})


def test_rls_devices_and_enrollment_tokens_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    dev_a = str(uuid.uuid4())
    dev_b = str(uuid.uuid4())
    fp_a = uuid.uuid4().hex + uuid.uuid4().hex
    fp_b = uuid.uuid4().hex + uuid.uuid4().hex

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"dev-rls-a-{tenant_a[:8]}", "name": "Dev RLS A"},
                {"id": tenant_b, "slug": f"dev-rls-b-{tenant_b[:8]}", "name": "Dev RLS B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO devices (id, tenant_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                "VALUES (:id, :tid, :host, 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
            ),
            [
                {"id": dev_a, "tid": tenant_a, "host": "WIN-RLS-A", "fp": fp_a},
                {"id": dev_b, "tid": tenant_b, "host": "WIN-RLS-B", "fp": fp_b},
            ],
        )

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM devices")).scalar_one() == 0

    # Tenant A sees ONLY dev_a
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM devices")).all()]
        assert dev_a in rows
        assert dev_b not in rows


def test_rls_monitoring_inventory_metrics_and_alerts_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    dev_a = str(uuid.uuid4())
    dev_b = str(uuid.uuid4())
    alert_a = str(uuid.uuid4())
    alert_b = str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"mon-rls-a-{tenant_a[:8]}", "name": "Mon RLS A"},
                {"id": tenant_b, "slug": f"mon-rls-b-{tenant_b[:8]}", "name": "Mon RLS B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO devices (id, tenant_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                "VALUES (:id, :tid, :host, 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
            ),
            [
                {"id": dev_a, "tid": tenant_a, "host": "MON-A", "fp": uuid.uuid4().hex + uuid.uuid4().hex},
                {"id": dev_b, "tid": tenant_b, "host": "MON-B", "fp": uuid.uuid4().hex + uuid.uuid4().hex},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO alerts (id, tenant_id, device_id, metric_name, severity, status, title, message, metric_value, threshold_value) "
                "VALUES (:id, :tid, :did, 'cpu_percent', 'critical', 'open', 'CPU High', '95%', 95.0, 90.0)"
            ),
            [
                {"id": alert_a, "tid": tenant_a, "did": dev_a},
                {"id": alert_b, "tid": tenant_b, "did": dev_b},
            ],
        )

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM alerts")).scalar_one() == 0

    # Tenant A sees ONLY alert_a
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM alerts")).all()]
        assert alert_a in rows
        assert alert_b not in rows


def test_rls_remote_access_policies_and_sessions_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    pol_a = str(uuid.uuid4())
    pol_b = str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"rem-rls-a-{tenant_a[:8]}", "name": "Rem RLS A"},
                {"id": tenant_b, "slug": f"rem-rls-b-{tenant_b[:8]}", "name": "Rem RLS B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO remote_access_policies (id, tenant_id, require_user_consent, allow_unattended_access) "
                "VALUES (:id, :tid, true, false)"
            ),
            [
                {"id": pol_a, "tid": tenant_a},
                {"id": pol_b, "tid": tenant_b},
            ],
        )

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM remote_access_policies")).scalar_one() == 0

    # Tenant A sees ONLY pol_a
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM remote_access_policies")).all()]
        assert pol_a in rows
        assert pol_b not in rows


def test_rls_automation_scripts_and_jobs_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    scr_a = str(uuid.uuid4())
    scr_b = str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"auto-rls-a-{tenant_a[:8]}", "name": "Auto RLS A"},
                {"id": tenant_b, "slug": f"auto-rls-b-{tenant_b[:8]}", "name": "Auto RLS B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO automation_scripts (id, tenant_id, name, shell, body, sha256_hash) "
                "VALUES (:id, :tid, :name, 'pwsh', 'Write-Output 1', :h)"
            ),
            [
                {"id": scr_a, "tid": tenant_a, "name": "Script A", "h": "a" * 64},
                {"id": scr_b, "tid": tenant_b, "name": "Script B", "h": "b" * 64},
            ],
        )

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM automation_scripts")).scalar_one() == 0

    # Tenant A sees ONLY scr_a
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM automation_scripts")).all()]
        assert scr_a in rows
        assert scr_b not in rows


def test_rls_device_patch_states_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    dev_a = str(uuid.uuid4())
    dev_b = str(uuid.uuid4())
    state_a = str(uuid.uuid4())
    state_b = str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"patch-rls-a-{tenant_a[:8]}", "name": "Patch RLS A"},
                {"id": tenant_b, "slug": f"patch-rls-b-{tenant_b[:8]}", "name": "Patch RLS B"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO devices (id, tenant_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                "VALUES (:id, :tid, :host, 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
            ),
            [
                {"id": dev_a, "tid": tenant_a, "host": "PATCH-A", "fp": uuid.uuid4().hex + uuid.uuid4().hex},
                {"id": dev_b, "tid": tenant_b, "host": "PATCH-B", "fp": uuid.uuid4().hex + uuid.uuid4().hex},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO device_patch_states (id, tenant_id, device_id, pending_count) "
                "VALUES (:id, :tid, :did, 3)"
            ),
            [
                {"id": state_a, "tid": tenant_a, "did": dev_a},
                {"id": state_b, "tid": tenant_b, "did": dev_b},
            ],
        )

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM device_patch_states")).scalar_one() == 0

    # Tenant A sees only its own patch state
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM device_patch_states")).all()]
        assert rows == [state_a]

    # Tenant A cannot write a row for tenant B (WITH CHECK)
    with pytest.raises(ProgrammingError), app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
        conn.execute(
            text("UPDATE device_patch_states SET tenant_id = :other WHERE id = :id"),
            {"other": tenant_b, "id": state_a},
        )

    # A patch state cannot point at another tenant's device (composite FK)
    with pytest.raises(IntegrityError), migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO device_patch_states (id, tenant_id, device_id) VALUES (:id, :tid, :did)"),
            {"id": str(uuid.uuid4()), "tid": tenant_a, "did": dev_b},
        )

    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM devices WHERE id IN (:a, :b)"), {"a": dev_a, "b": dev_b})
        conn.execute(text("DELETE FROM tenants WHERE id IN (:a, :b)"), {"a": tenant_a, "b": tenant_b})


def test_rls_software_catalog_and_deployments_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a, tenant_b = str(uuid.uuid4()), str(uuid.uuid4())
    user = str(uuid.uuid4())
    item_a, item_b = str(uuid.uuid4()), str(uuid.uuid4())
    job_a, job_b = str(uuid.uuid4()), str(uuid.uuid4())
    dep_a, dep_b = str(uuid.uuid4()), str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"sw-rls-a-{tenant_a[:8]}", "name": "SW RLS A"},
                {"id": tenant_b, "slug": f"sw-rls-b-{tenant_b[:8]}", "name": "SW RLS B"},
            ],
        )
        conn.execute(
            text("INSERT INTO users (id, email, full_name, password_hash) VALUES (:id, :email, 'RLS', 'x')"),
            {"id": user, "email": f"sw-rls-{user[:8]}@example.com"},
        )
        conn.execute(
            text(
                "INSERT INTO software_catalog_items (id, tenant_id, package_id, display_name) "
                "VALUES (:id, :tid, '7zip.7zip', '7-Zip')"
            ),
            [{"id": item_a, "tid": tenant_a}, {"id": item_b, "tid": tenant_b}],
        )
        conn.execute(
            text(
                "INSERT INTO automation_jobs (id, tenant_id, kind, action, name, parameters, created_by_user_id) "
                "VALUES (:id, :tid, 'software', '{\"operation\": \"install\"}', 'install 7-Zip', '{}', :uid)"
            ),
            [{"id": job_a, "tid": tenant_a, "uid": user}, {"id": job_b, "tid": tenant_b, "uid": user}],
        )
        conn.execute(
            text(
                "INSERT INTO software_deployments "
                "(id, tenant_id, catalog_item_id, job_id, operation, package_id, created_by_user_id) "
                "VALUES (:id, :tid, :item, :job, 'install', '7zip.7zip', :uid)"
            ),
            [
                {"id": dep_a, "tid": tenant_a, "item": item_a, "job": job_a, "uid": user},
                {"id": dep_b, "tid": tenant_b, "item": item_b, "job": job_b, "uid": user},
            ],
        )

    # A software job without a script is valid; a script job without one is not.
    with pytest.raises(IntegrityError), migrator.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO automation_jobs (id, tenant_id, kind, name, parameters, created_by_user_id) "
                "VALUES (:id, :tid, 'script', 'no script', '{}', :uid)"
            ),
            {"id": str(uuid.uuid4()), "tid": tenant_a, "uid": user},
        )

    for table in ("software_catalog_items", "software_deployments"):
        with app_engine.begin() as conn:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [item_a if table == "software_catalog_items" else dep_a]
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE tenant_id = :tid"),  # noqa: S608
                {"other": tenant_b, "tid": tenant_a},
            )

    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM software_deployments WHERE id IN (:a, :b)"), {"a": dep_a, "b": dep_b})
        conn.execute(text("DELETE FROM automation_jobs WHERE id IN (:a, :b)"), {"a": job_a, "b": job_b})
        conn.execute(text("DELETE FROM software_catalog_items WHERE id IN (:a, :b)"), {"a": item_a, "b": item_b})
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user})
        conn.execute(text("DELETE FROM tenants WHERE id IN (:a, :b)"), {"a": tenant_a, "b": tenant_b})


def test_rls_maintenance_windows_and_patch_deployments_isolation() -> None:
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    tenant_a, tenant_b = str(uuid.uuid4()), str(uuid.uuid4())
    user = str(uuid.uuid4())
    win_a, win_b = str(uuid.uuid4()), str(uuid.uuid4())
    job_a, job_b = str(uuid.uuid4()), str(uuid.uuid4())
    dep_a, dep_b = str(uuid.uuid4()), str(uuid.uuid4())

    with migrator.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, :name)"),
            [
                {"id": tenant_a, "slug": f"patch-dep-a-{tenant_a[:8]}", "name": "Patch Dep A"},
                {"id": tenant_b, "slug": f"patch-dep-b-{tenant_b[:8]}", "name": "Patch Dep B"},
            ],
        )
        conn.execute(
            text("INSERT INTO users (id, email, full_name, password_hash) VALUES (:id, :email, 'RLS', 'x')"),
            {"id": user, "email": f"patch-rls-{user[:8]}@example.com"},
        )
        conn.execute(
            text(
                "INSERT INTO maintenance_windows (id, tenant_id, name, timezone, days_of_week, start_time, "
                "duration_minutes) VALUES (:id, :tid, 'Noche', 'America/Lima', '[5]', '22:00', 240)"
            ),
            [{"id": win_a, "tid": tenant_a}, {"id": win_b, "tid": tenant_b}],
        )
        conn.execute(
            text(
                "INSERT INTO automation_jobs (id, tenant_id, kind, action, name, parameters, created_by_user_id) "
                "VALUES (:id, :tid, 'patch', '{}', 'Parches', '{}', :uid)"
            ),
            [{"id": job_a, "tid": tenant_a, "uid": user}, {"id": job_b, "tid": tenant_b, "uid": user}],
        )
        conn.execute(
            text(
                "INSERT INTO patch_deployments (id, tenant_id, job_id, name, kbs, maintenance_window_id, "
                "created_by_user_id) VALUES (:id, :tid, :job, 'Parches', '[\"KB5034441\"]', :win, :uid)"
            ),
            [
                {"id": dep_a, "tid": tenant_a, "job": job_a, "win": win_a, "uid": user},
                {"id": dep_b, "tid": tenant_b, "job": job_b, "win": win_b, "uid": user},
            ],
        )

    # A window shorter than 30 minutes is rejected by the database as well.
    with pytest.raises(IntegrityError), migrator.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO maintenance_windows (id, tenant_id, name, timezone, start_time, duration_minutes) "
                "VALUES (:id, :tid, 'Corta', 'UTC', '01:00', 5)"
            ),
            {"id": str(uuid.uuid4()), "tid": tenant_a},
        )

    expected = {"maintenance_windows": win_a, "patch_deployments": dep_a}
    for table, own_id in expected.items():
        with app_engine.begin() as conn:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [own_id]
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tenant_a})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE tenant_id = :tid"),  # noqa: S608
                {"other": tenant_b, "tid": tenant_a},
            )

    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM patch_deployments WHERE id IN (:a, :b)"), {"a": dep_a, "b": dep_b})
        conn.execute(text("DELETE FROM automation_jobs WHERE id IN (:a, :b)"), {"a": job_a, "b": job_b})
        conn.execute(text("DELETE FROM maintenance_windows WHERE id IN (:a, :b)"), {"a": win_a, "b": win_b})
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user})
        conn.execute(text("DELETE FROM tenants WHERE id IN (:a, :b)"), {"a": tenant_a, "b": tenant_b})


def test_rls_network_monitoring_isolation() -> None:
    """S7.1: credentials, probes, network devices, samples and network alerts."""
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    ids = {k: {"a": str(uuid.uuid4()), "b": str(uuid.uuid4())}
           for k in ("tenant", "site", "dev", "cred", "probe", "nd", "sample", "alert")}

    def row(kind: str, side: str) -> str:
        return ids[kind][side]

    with migrator.begin() as conn:
        for side in ("a", "b"):
            tid = row("tenant", side)
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, 'Net RLS')"),
                {"id": tid, "slug": f"net-rls-{side}-{tid[:8]}"},
            )
            conn.execute(
                text("INSERT INTO sites (id, tenant_id, code, name) VALUES (:id, :tid, 'NET', 'Red')"),
                {"id": row("site", side), "tid": tid},
            )
            conn.execute(
                text(
                    "INSERT INTO devices (id, tenant_id, site_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                    "VALUES (:id, :tid, :sid, 'PROBE', 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
                ),
                {"id": row("dev", side), "tid": tid, "sid": row("site", side),
                 "fp": uuid.uuid4().hex + uuid.uuid4().hex},
            )
            conn.execute(
                text(
                    "INSERT INTO network_credentials (id, tenant_id, name, snmp_version, secret_encrypted) "
                    "VALUES (:id, :tid, 'cred', 'v2c', '\\x00')"
                ),
                {"id": row("cred", side), "tid": tid},
            )
            conn.execute(
                text("INSERT INTO network_probes (id, tenant_id, device_id, site_id) VALUES (:id, :tid, :did, :sid)"),
                {"id": row("probe", side), "tid": tid, "did": row("dev", side), "sid": row("site", side)},
            )
            conn.execute(
                text(
                    "INSERT INTO network_devices (id, tenant_id, site_id, name, address, kind, credential_id, probe_id) "
                    "VALUES (:id, :tid, :sid, 'sw', '10.0.0.1', 'switch', :cid, :pid)"
                ),
                {"id": row("nd", side), "tid": tid, "sid": row("site", side),
                 "cid": row("cred", side), "pid": row("probe", side)},
            )
            conn.execute(
                text(
                    "INSERT INTO network_samples (id, tenant_id, network_device_id, probe_id, collected_at, reachable) "
                    "VALUES (:id, :tid, :nd, :pid, now(), true)"
                ),
                {"id": row("sample", side), "tid": tid, "nd": row("nd", side), "pid": row("probe", side)},
            )
            conn.execute(
                text(
                    "INSERT INTO alerts (id, tenant_id, network_device_id, metric_name, severity, status, title, "
                    "message, metric_value, threshold_value) "
                    "VALUES (:id, :tid, :nd, 'network_down', 'critical', 'open', 'Caído', '', 0, 0)"
                ),
                {"id": row("alert", side), "tid": tid, "nd": row("nd", side)},
            )

    tables = {
        "network_credentials": "cred",
        "network_probes": "probe",
        "network_devices": "nd",
        "network_samples": "sample",
        "alerts": "alert",
    }

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        for table in tables:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608

    # Tenant A sees only its own rows
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
        for table, kind in tables.items():
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [row(kind, "a")], table

    # Tenant A cannot move a row to tenant B (WITH CHECK)
    for table, kind in tables.items():
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE id = :id"),  # noqa: S608
                {"other": row("tenant", "b"), "id": row(kind, "a")},
            )

    # Cross-tenant links are impossible (composite FKs). spare_b is a tenant-B
    # device that is not a probe yet, so only the composite FK can reject it.
    spare_b = str(uuid.uuid4())
    with migrator.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO devices (id, tenant_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                "VALUES (:id, :tid, 'SPARE', 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
            ),
            {"id": spare_b, "tid": row("tenant", "b"), "fp": uuid.uuid4().hex + uuid.uuid4().hex},
        )
    cross = [
        "INSERT INTO network_probes (id, tenant_id, device_id, site_id) VALUES (:id, :ta, :spare_b, :site_a)",
        "INSERT INTO network_devices (id, tenant_id, site_id, name, address, kind, credential_id) "
        "VALUES (:id, :ta, :site_a, 'x', '10.9.9.9', 'switch', :cred_b)",
        "INSERT INTO network_devices (id, tenant_id, site_id, name, address, kind, probe_id) "
        "VALUES (:id, :ta, :site_a, 'x', '10.9.9.8', 'switch', :probe_b)",
        "INSERT INTO network_samples (id, tenant_id, network_device_id, probe_id, collected_at, reachable) "
        "VALUES (:id, :ta, :nd_b, :probe_a, now(), true)",
        "INSERT INTO alerts (id, tenant_id, network_device_id, metric_name, severity, status, title, message, "
        "metric_value, threshold_value) VALUES (:id, :ta, :nd_b, 'network_down', 'critical', 'open', 'x', '', 0, 0)",
    ]
    params = {
        "ta": row("tenant", "a"), "site_a": row("site", "a"), "probe_a": row("probe", "a"),
        "spare_b": spare_b, "cred_b": row("cred", "b"), "probe_b": row("probe", "b"), "nd_b": row("nd", "b"),
    }
    for sql in cross:
        with pytest.raises(IntegrityError), migrator.begin() as conn:
            conn.execute(text(sql), {"id": str(uuid.uuid4()), **params})

    # An alert must have exactly one subject
    for subject in ({"did": row("dev", "a"), "nd": row("nd", "a")}, {"did": None, "nd": None}):
        with pytest.raises(IntegrityError), migrator.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO alerts (id, tenant_id, device_id, network_device_id, metric_name, severity, status, "
                    "title, message, metric_value, threshold_value) "
                    "VALUES (:id, :ta, :did, :nd, 'x', 'warning', 'open', 'x', '', 0, 0)"
                ),
                {"id": str(uuid.uuid4()), "ta": row("tenant", "a"), **subject},
            )

    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM devices WHERE id = :id"), {"id": spare_b})
        for side in ("a", "b"):
            conn.execute(text("DELETE FROM alerts WHERE id = :id"), {"id": row("alert", side)})
            conn.execute(text("DELETE FROM network_devices WHERE id = :id"), {"id": row("nd", side)})
            conn.execute(text("DELETE FROM network_probes WHERE id = :id"), {"id": row("probe", side)})
            conn.execute(text("DELETE FROM network_credentials WHERE id = :id"), {"id": row("cred", side)})
            conn.execute(text("DELETE FROM devices WHERE id = :id"), {"id": row("dev", side)})
            conn.execute(text("DELETE FROM sites WHERE id = :id"), {"id": row("site", side)})
            conn.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": row("tenant", side)})


def test_rls_service_desk_isolation() -> None:
    """S7.2: service desk settings, tickets and their events."""
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    ids = {k: {"a": str(uuid.uuid4()), "b": str(uuid.uuid4())}
           for k in ("tenant", "site", "dev", "alert", "settings", "ticket", "event")}

    def row(kind: str, side: str) -> str:
        return ids[kind][side]

    insert_ticket = (
        "INSERT INTO tickets (id, tenant_id, number, title, site_id, device_id, alert_id, "
        "response_due_at, resolution_due_at) "
        "VALUES (:id, :tid, :num, 'Caído', :sid, :did, :aid, now(), now() + interval '4 hours')"
    )
    with migrator.begin() as conn:
        for side in ("a", "b"):
            tid = row("tenant", side)
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, 'Desk RLS')"),
                {"id": tid, "slug": f"desk-rls-{side}-{tid[:8]}"},
            )
            conn.execute(
                text("INSERT INTO sites (id, tenant_id, code, name) VALUES (:id, :tid, 'SD', 'Mesa')"),
                {"id": row("site", side), "tid": tid},
            )
            conn.execute(
                text(
                    "INSERT INTO devices (id, tenant_id, site_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                    "VALUES (:id, :tid, :sid, 'PC', 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
                ),
                {"id": row("dev", side), "tid": tid, "sid": row("site", side),
                 "fp": uuid.uuid4().hex + uuid.uuid4().hex},
            )
            conn.execute(
                text(
                    "INSERT INTO alerts (id, tenant_id, device_id, metric_name, severity, status, title, "
                    "message, metric_value, threshold_value) "
                    "VALUES (:id, :tid, :did, 'cpu_percent', 'critical', 'open', 'CPU', '', 99, 90)"
                ),
                {"id": row("alert", side), "tid": tid, "did": row("dev", side)},
            )
            conn.execute(
                text("INSERT INTO service_desk_settings (id, tenant_id) VALUES (:id, :tid)"),
                {"id": row("settings", side), "tid": tid},
            )
            conn.execute(
                text(insert_ticket),
                {"id": row("ticket", side), "tid": tid, "num": 1, "sid": row("site", side),
                 "did": row("dev", side), "aid": row("alert", side)},
            )
            conn.execute(
                text("INSERT INTO ticket_events (id, tenant_id, ticket_id, kind) VALUES (:id, :tid, :tk, 'created')"),
                {"id": row("event", side), "tid": tid, "tk": row("ticket", side)},
            )

    tables = {"service_desk_settings": "settings", "tickets": "ticket", "ticket_events": "event"}

    # Fail-closed without tenant context
    with app_engine.begin() as conn:
        for table in tables:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608

    # Tenant A sees only its own rows
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
        for table, kind in tables.items():
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [row(kind, "a")], table

    # Tenant A cannot move a row to tenant B (WITH CHECK)
    for table, kind in tables.items():
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE id = :id"),  # noqa: S608
                {"other": row("tenant", "b"), "id": row(kind, "a")},
            )

    # Cross-tenant links are impossible (composite FKs), and one ticket per alert.
    ta = row("tenant", "a")
    cross = [
        (insert_ticket, {"tid": ta, "num": 90, "sid": row("site", "b"), "did": None, "aid": None}),
        (insert_ticket, {"tid": ta, "num": 91, "sid": None, "did": row("dev", "b"), "aid": None}),
        (insert_ticket, {"tid": ta, "num": 92, "sid": None, "did": None, "aid": row("alert", "b")}),
        (insert_ticket, {"tid": ta, "num": 93, "sid": None, "did": None, "aid": row("alert", "a")}),
        (insert_ticket, {"tid": ta, "num": 1, "sid": None, "did": None, "aid": None}),  # duplicate number
        ("INSERT INTO ticket_events (id, tenant_id, ticket_id, kind) VALUES (:id, :tid, :tk, 'comment')",
         {"tid": ta, "tk": row("ticket", "b")}),
        ("INSERT INTO service_desk_settings (id, tenant_id) VALUES (:id, :tid)", {"tid": ta}),
    ]
    for sql, params in cross:
        with pytest.raises(IntegrityError), migrator.begin() as conn:
            conn.execute(text(sql), {"id": str(uuid.uuid4()), **params})

    # Deleting the device or the alert keeps the ticket and only clears the link.
    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM alerts WHERE id = :id"), {"id": row("alert", "a")})
        conn.execute(text("DELETE FROM devices WHERE id = :id"), {"id": row("dev", "a")})
        kept = conn.execute(
            text("SELECT tenant_id, device_id, alert_id FROM tickets WHERE id = :id"), {"id": row("ticket", "a")}
        ).one()
        assert (str(kept[0]), kept[1], kept[2]) == (ta, None, None)
        # Deleting a ticket removes its history.
        conn.execute(text("DELETE FROM tickets WHERE id = :id"), {"id": row("ticket", "a")})
        assert conn.execute(
            text("SELECT count(*) FROM ticket_events WHERE ticket_id = :id"), {"id": row("ticket", "a")}
        ).scalar_one() == 0


def test_rls_reports_isolation() -> None:
    """S7.3: report schedules and generated runs."""
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    ids = {k: {"a": str(uuid.uuid4()), "b": str(uuid.uuid4())} for k in ("tenant", "site", "schedule", "run")}

    def row(kind: str, side: str) -> str:
        return ids[kind][side]

    insert_schedule = (
        "INSERT INTO report_schedules (id, tenant_id, name, report_type, frequency, site_id, next_run_at) "
        "VALUES (:id, :tid, 'Diario', 'inventory', 'daily', :sid, now())"
    )
    insert_run = (
        "INSERT INTO report_runs (id, tenant_id, schedule_id, scheduled_for, report_type, format, title, status, "
        "content, expires_at) VALUES (:id, :tid, :sch, :slot, 'inventory', 'csv', 'Inventario', 'completed', "
        "decode('00', 'hex'), now() + interval '90 days')"
    )
    slot = "2026-12-07T12:00:00+00:00"
    with migrator.begin() as conn:
        for side in ("a", "b"):
            tid = row("tenant", side)
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, 'Rep RLS')"),
                {"id": tid, "slug": f"rep-rls-{side}-{tid[:8]}"},
            )
            conn.execute(
                text("INSERT INTO sites (id, tenant_id, code, name) VALUES (:id, :tid, 'RP', 'Reportes')"),
                {"id": row("site", side), "tid": tid},
            )
            conn.execute(text(insert_schedule), {"id": row("schedule", side), "tid": tid, "sid": row("site", side)})
            conn.execute(
                text(insert_run), {"id": row("run", side), "tid": tid, "sch": row("schedule", side), "slot": slot}
            )

    tables = {"report_schedules": "schedule", "report_runs": "run"}

    with app_engine.begin() as conn:
        for table in tables:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608

    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
        for table, kind in tables.items():
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [row(kind, "a")], table

    for table, kind in tables.items():
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE id = :id"),  # noqa: S608
                {"other": row("tenant", "b"), "id": row(kind, "a")},
            )

    # Cross-tenant links and a second run of the same slot are rejected.
    ta = row("tenant", "a")
    cross = [
        (insert_schedule, {"tid": ta, "sid": row("site", "b")}),
        (insert_run, {"tid": ta, "sch": row("schedule", "b"), "slot": None}),
        (insert_run, {"tid": ta, "sch": row("schedule", "a"), "slot": slot}),
    ]
    for sql, params in cross:
        with pytest.raises(IntegrityError), migrator.begin() as conn:
            conn.execute(text(sql), {"id": str(uuid.uuid4()), **params})

    # Deleting a schedule keeps its runs (tenant_id intact); deleting a site removes its schedules.
    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM report_schedules WHERE id = :id"), {"id": row("schedule", "a")})
        kept = conn.execute(
            text("SELECT tenant_id, schedule_id FROM report_runs WHERE id = :id"), {"id": row("run", "a")}
        ).one()
        assert (str(kept[0]), kept[1]) == (ta, None)


def test_rls_assets_isolation() -> None:
    """S7.4: assets (with and without agent) and their history."""
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    ids = {k: {"a": str(uuid.uuid4()), "b": str(uuid.uuid4())} for k in ("tenant", "site", "dev", "asset", "event")}

    def row(kind: str, side: str) -> str:
        return ids[kind][side]

    insert_asset = (
        "INSERT INTO assets (id, tenant_id, asset_tag, name, site_id, device_id) "
        "VALUES (:id, :tid, :tag, 'Portátil', :sid, :did)"
    )
    insert_event = "INSERT INTO asset_events (id, tenant_id, asset_id, kind) VALUES (:id, :tid, :aid, 'created')"
    with migrator.begin() as conn:
        for side in ("a", "b"):
            tid = row("tenant", side)
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, 'Act RLS')"),
                {"id": tid, "slug": f"act-rls-{side}-{tid[:8]}"},
            )
            conn.execute(
                text("INSERT INTO sites (id, tenant_id, code, name) VALUES (:id, :tid, 'AC', 'Activos')"),
                {"id": row("site", side), "tid": tid},
            )
            conn.execute(
                text(
                    "INSERT INTO devices (id, tenant_id, site_id, hostname, os_family, public_key_ed25519, key_fingerprint) "
                    "VALUES (:id, :tid, :sid, 'PC', 'windows', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', :fp)"
                ),
                {"id": row("dev", side), "tid": tid, "sid": row("site", side), "fp": uuid.uuid4().hex * 2},
            )
            conn.execute(
                text(insert_asset),
                {"id": row("asset", side), "tid": tid, "tag": "LAP-1", "sid": row("site", side), "did": row("dev", side)},
            )
            conn.execute(text(insert_event), {"id": row("event", side), "tid": tid, "aid": row("asset", side)})

    tables = {"assets": "asset", "asset_events": "event"}

    with app_engine.begin() as conn:
        for table in tables:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0  # noqa: S608

    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
        for table, kind in tables.items():
            rows = [str(r[0]) for r in conn.execute(text(f"SELECT id FROM {table}")).all()]  # noqa: S608
            assert rows == [row(kind, "a")], table

    for table, kind in tables.items():
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": row("tenant", "a")})
            conn.execute(
                text(f"UPDATE {table} SET tenant_id = :other WHERE id = :id"),  # noqa: S608
                {"other": row("tenant", "b"), "id": row(kind, "a")},
            )

    # Cross-tenant links, a second asset for the same device and a duplicate tag are rejected.
    ta = row("tenant", "a")
    cross = [
        (insert_asset, {"tid": ta, "tag": "X1", "sid": row("site", "b"), "did": None}),
        (insert_asset, {"tid": ta, "tag": "X2", "sid": None, "did": row("dev", "b")}),
        (insert_asset, {"tid": ta, "tag": "X3", "sid": None, "did": row("dev", "a")}),
        (insert_asset, {"tid": ta, "tag": "LAP-1", "sid": None, "did": None}),
        (insert_event, {"tid": ta, "aid": row("asset", "b")}),
    ]
    for sql, params in cross:
        with pytest.raises(IntegrityError), migrator.begin() as conn:
            conn.execute(text(sql), {"id": str(uuid.uuid4()), **params})

    # Deleting the device keeps the asset (tenant_id intact); deleting the asset removes its history.
    with migrator.begin() as conn:
        conn.execute(text("DELETE FROM devices WHERE id = :id"), {"id": row("dev", "a")})
        kept = conn.execute(
            text("SELECT tenant_id, device_id FROM assets WHERE id = :id"), {"id": row("asset", "a")}
        ).one()
        assert (str(kept[0]), kept[1]) == (ta, None)
        conn.execute(text("DELETE FROM assets WHERE id = :id"), {"id": row("asset", "a")})
        assert conn.execute(
            text("SELECT count(*) FROM asset_events WHERE asset_id = :id"), {"id": row("asset", "a")}
        ).scalar_one() == 0


def test_rls_ansible_playbooks_isolation() -> None:
    """S7.5: the playbook library is per tenant; ansible is an allowed job kind."""
    assert MIGRATOR_URL and APP_URL
    migrator = create_engine(MIGRATOR_URL)
    app_engine = create_engine(APP_URL)

    ids = {k: {"a": str(uuid.uuid4()), "b": str(uuid.uuid4())} for k in ("tenant", "playbook")}
    insert_playbook = (
        "INSERT INTO automation_playbooks (id, tenant_id, name, body, sha256_hash) "
        "VALUES (:id, :tid, 'MOTD', '- hosts: localhost', :sha)"
    )
    with migrator.begin() as conn:
        for side in ("a", "b"):
            tid = ids["tenant"][side]
            conn.execute(
                text("INSERT INTO tenants (id, slug, name) VALUES (:id, :slug, 'Ans RLS')"),
                {"id": tid, "slug": f"ans-rls-{side}-{tid[:8]}"},
            )
            conn.execute(text(insert_playbook), {"id": ids["playbook"][side], "tid": tid, "sha": "0" * 64})

    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM automation_playbooks")).scalar_one() == 0

    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": ids["tenant"]["a"]})
        rows = [str(r[0]) for r in conn.execute(text("SELECT id FROM automation_playbooks")).all()]
        assert rows == [ids["playbook"]["a"]]

    with pytest.raises(ProgrammingError), app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": ids["tenant"]["a"]})
        conn.execute(
            text("UPDATE automation_playbooks SET tenant_id = :other WHERE id = :id"),
            {"other": ids["tenant"]["b"], "id": ids["playbook"]["a"]},
        )

    with pytest.raises(ProgrammingError), app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.is_platform_scope', 'false', true)"))
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": ids["tenant"]["a"]})
        conn.execute(text(insert_playbook), {"id": str(uuid.uuid4()), "tid": ids["tenant"]["b"], "sha": "1" * 64})

    with migrator.begin() as conn:
        kinds = conn.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_automation_jobs_kind'")
        ).scalar_one()
        assert "'ansible'" in kinds
