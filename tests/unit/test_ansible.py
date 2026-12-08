"""Stage 7 S7.5: Ansible playbooks for Linux endpoints as typed, signed jobs (ADR-0012)."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi.testclient import TestClient
from rmm_core.shared import ansible, job_signing
from tests.unit.test_software_deployments import _enroll, _poll, _report, _user

PLAYBOOKS = "/api/v1/automation/playbooks"
JOBS = "/api/v1/automation/ansible-jobs"

MOTD = """\
- name: Mensaje del día
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Escribir /etc/motd
      ansible.builtin.copy:
        dest: /etc/motd
        content: "{{ mensaje }}\\n"
"""


def test_playbook_validation_rules() -> None:
    assert ansible.validate_playbook(MOTD) == 1
    two = MOTD + "- hosts: [all, 127.0.0.1]\n  tasks: []\n"
    assert ansible.validate_playbook(two) == 2

    bad: dict[str, str] = {
        "no es lista": "hosts: localhost\n",
        "otro equipo": "- hosts: web01\n  tasks: []\n",
        "grupo": "- hosts: localhost,webservers\n  tasks: []\n",
        "sin hosts": "- tasks: []\n",
        "importa": "- import_playbook: otro.yml\n  hosts: localhost\n",
        "pregunta": "- hosts: localhost\n  vars_prompt:\n    - name: x\n",
        "roles": "- hosts: localhost\n  roles: [common]\n",
        "incluye": "- hosts: localhost\n  tasks:\n    - ansible.builtin.include_tasks: x.yml\n",
        "bloque": "- hosts: localhost\n  tasks:\n    - block:\n        - include_role: {name: r}\n",
        "yaml roto": "- hosts: [localhost\n",
    }
    for label, body in bad.items():
        with pytest.raises(ansible.PlaybookError):
            ansible.validate_playbook(body)
        assert label
    with pytest.raises(ansible.PlaybookError):
        ansible.validate_playbook("- hosts: localhost\n  tasks: []\n" + "#" * ansible.MAX_PLAYBOOK_BYTES)

    schema = {"mensaje": {"type": "string", "required": True}, "puerto": {"type": "integer"}}
    ansible.validate_variables_schema(schema)
    assert ansible.validate_variables(schema, {"mensaje": "Hola", "puerto": 22}) == {"mensaje": "Hola", "puerto": 22}
    for values in ({}, {"mensaje": 1}, {"mensaje": "x", "puerto": True}, {"mensaje": "x", "otra": 1}):
        with pytest.raises(ansible.PlaybookError):
            ansible.validate_variables(schema, values)
    for bad_schema in ({"Mal-Nombre": {}}, {"x": {"type": "list"}}, {"x": "string"}):
        with pytest.raises(ansible.PlaybookError):
            ansible.validate_variables_schema(bad_schema)


def _outcome(sha: str, **kw: Any) -> dict[str, Any]:
    return {
        "code": "ok",
        "sha256": sha,
        "check_mode": False,
        "ansible_version": "2.16.3",
        "stats": {"ok": 1, "changed": 1, "failed": 0, "unreachable": 0, "skipped": 0},
        **kw,
    }


def test_playbook_jobs_are_approved_signed_and_verified(
    client: TestClient, superadmin_credentials: dict[str, str], login: Any
) -> None:
    auth = login(superadmin_credentials["email"], superadmin_credentials["password"])
    tenant = client.post("/api/v1/tenants", headers=auth, json={"slug": "ans-a", "name": "ANS A"}).json()["id"]
    other = client.post("/api/v1/tenants", headers=auth, json={"slug": "ans-b", "name": "ANS B"}).json()["id"]
    h = {**auth, "X-Tenant-ID": tenant}

    priv, dev = _enroll(client, h, os_family="linux", agent_version="0.8.0")
    old_priv, old_dev = _enroll(client, h, os_family="linux", agent_version="0.7.0")
    _, win_dev = _enroll(client, h, os_family="windows", agent_version="0.8.0")

    # Library: validated, hashed, tenant-isolated.
    rejected = client.post(PLAYBOOKS, headers=h, json={"name": "Remoto", "body": "- hosts: web01\n  tasks: []\n"})
    assert rejected.status_code == 400 and rejected.json()["error"]["code"] == "INVALID_PLAYBOOK"
    created = client.post(
        PLAYBOOKS,
        headers=h,
        json={"name": "MOTD", "body": MOTD, "variables_schema": {"mensaje": {"type": "string", "required": True}}},
    )
    assert created.status_code == 201, created.text
    playbook = created.json()
    assert playbook["sha256_hash"] == hashlib.sha256(MOTD.encode()).hexdigest()
    assert client.get(PLAYBOOKS, headers=h).json()["meta"]["total_items"] == 1
    assert client.get(PLAYBOOKS, headers={**auth, "X-Tenant-ID": other}).json()["items"] == []
    assert client.get(f"{PLAYBOOKS}/{playbook['id']}", headers={**auth, "X-Tenant-ID": other}).status_code == 404

    # Linux only, declared variables only.
    windows = client.post(JOBS, headers=h, json={"playbook_id": playbook["id"], "device_ids": [win_dev],
                                                  "variables": {"mensaje": "x"}})
    assert windows.json()["error"]["code"] == "UNSUPPORTED_TARGET_OS"
    missing = client.post(JOBS, headers=h, json={"playbook_id": playbook["id"], "device_ids": [dev]})
    assert missing.json()["error"]["code"] == "INVALID_PLAYBOOK_VARIABLES"

    job = client.post(
        JOBS, headers=h,
        json={"playbook_id": playbook["id"], "device_ids": [dev, old_dev], "variables": {"mensaje": "Hola"}},
    ).json()
    assert (job["kind"], job["status"], job["requires_approval"]) == ("ansible", "awaiting_approval", True)
    assert job["name"] == "Ansible: MOTD"

    # Never dispatched before a second person approves.
    assert _poll(client, priv, dev) == []
    assert client.post(f"/api/v1/automation/jobs/{job['id']}/approve", headers=h).status_code == 403
    approver = _user(client, auth, login, tenant, "approver@ans-a.example.com", "tenant_admin")
    assert client.post(f"/api/v1/automation/jobs/{job['id']}/approve", headers=approver).json()["status"] == "queued"

    # The approved playbook travels inside the signature.
    polled = _poll(client, priv, dev)
    assert len(polled) == 1
    signed = base64.b64decode(polled[0]["signed_payload"])
    public_key = job_signing.public_key_b64()
    assert public_key is not None
    Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(
        base64.b64decode(polled[0]["signature"]), signed
    )
    payload = json.loads(signed)
    assert payload["kind"] == "ansible"
    assert payload["ansible"] == {
        "playbook_name": "MOTD",
        "body": MOTD,
        "sha256": playbook["sha256_hash"],
        "check_mode": False,
        "variables": {"mensaje": "Hola"},
    }
    assert "parameters" not in payload and "shell" not in payload

    # An agent older than 0.8.0 never receives it: its run fails closed.
    assert _poll(client, old_priv, old_dev) == []

    ok = _report(client, priv, dev, polled[0]["run_id"],
                 {"status": "succeeded", "exit_code": 0, "ansible": _outcome(playbook["sha256_hash"])})
    assert ok.status_code == 200, ok.text
    assert ok.json()["result"]["ansible"]["stats"]["changed"] == 1
    runs = {r["device_id"]: r for r in client.get(f"/api/v1/automation/jobs/{job['id']}/runs", headers=h).json()}
    assert runs[dev]["status"] == "succeeded"
    assert runs[old_dev]["status"] == "failed" and "0.8.0" in runs[old_dev]["stderr"]

    # Check mode is a separate approved job; a result for another playbook is rejected.
    check = client.post(
        JOBS, headers=h,
        json={"playbook_id": playbook["id"], "device_ids": [dev], "variables": {"mensaje": "Hola"}, "check_mode": True},
    ).json()
    assert check["name"] == "Simulación: MOTD" and check["status"] == "awaiting_approval"
    client.post(f"/api/v1/automation/jobs/{check['id']}/approve", headers=approver)
    check_run = _poll(client, priv, dev)[0]
    assert json.loads(base64.b64decode(check_run["signed_payload"]))["ansible"]["check_mode"] is True
    forged = _report(client, priv, dev, check_run["run_id"],
                     {"status": "succeeded", "exit_code": 0, "ansible": _outcome("0" * 64, check_mode=True)})
    assert forged.json()["status"] == "failed" and forged.json()["result"] == {}

    ansible_jobs = client.get("/api/v1/automation/jobs?kind=ansible", headers=h).json()
    assert ansible_jobs["meta"]["total_items"] == 2
    assert {j["kind"] for j in ansible_jobs["items"]} == {"ansible"}

    # Read-only users cannot create playbooks or runs.
    reader = _user(client, auth, login, tenant, "reader@ans-a.example.com", "read_only")
    assert client.post(PLAYBOOKS, headers=reader, json={"name": "x", "body": MOTD}).status_code == 403
    assert client.post(JOBS, headers=reader, json={"playbook_id": playbook["id"], "device_ids": [dev]}).status_code == 403
