/**
 * Playwright E2E Suite — Stage 7 S7.5 Linux automation with Ansible (ADR-0012)
 *
 * Runs the REAL agent binary (Linux build, 0.8.0) and the REAL ansible-core
 * installed in the Playwright container (apt-get install --no-install-recommends
 * ansible-core, so only the core collection is present). The admin stores a
 * playbook, asks to run it on the agent's machine (this container), a second
 * person approves it, and the agent runs ansible-playbook locally: the file it
 * writes is checked on disk and the play recap in the console.
 *
 * The approver is created and approves through the API (tenant administrator
 * with MFA enrolled via the API), because the console has no user creation form.
 * A real Linux machine with systemd is NOT covered.
 *
 *   E2E_AGENT_BIN=tests/e2e/.bin/endpoint-agent E2E_ADMIN_PASSWORD=... npx playwright test stage7-ansible.spec.ts
 */
import { test, expect, type APIRequestContext } from "@playwright/test";
import { spawn, execFileSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ADMIN_PASSWORD, BASE_URL, card, createAndSelectTenant, loginAsAdmin, totp } from "./helpers";

const AGENT_BIN = process.env.E2E_AGENT_BIN ?? "";

function ansibleInstalled(): boolean {
  try {
    execFileSync("ansible-playbook", ["--version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

async function api(request: APIRequestContext, token: string, tenantId: string, path: string, data?: unknown) {
  const headers = { Authorization: `Bearer ${token}`, "X-Tenant-ID": tenantId };
  const resp = data === undefined
    ? await request.get(`${BASE_URL}/api/v1${path}`, { headers })
    : await request.post(`${BASE_URL}/api/v1${path}`, { headers, data });
  expect(resp.ok(), `${path}: ${await resp.text()}`).toBe(true);
  return resp.status() === 204 ? null : resp.json();
}

/** A tenant administrator who enrols MFA through the API and returns a session token. */
async function createApprover(request: APIRequestContext, adminToken: string, tenantId: string, stamp: number) {
  const email = `aprobador-${stamp}@example.com`;
  const password = `Aprob-E2E-${stamp}!`;
  await api(request, adminToken, tenantId, "/users", {
    email,
    full_name: "Aprobador E2E",
    password,
    role_code: "tenant_admin",
    tenant_id: tenantId,
  });
  const login = await request.post(`${BASE_URL}/api/v1/auth/login`, { data: { email, password } });
  expect(login.ok(), await login.text()).toBe(true);
  const session = await login.json();
  expect(session.mfa_setup_required).toBe(true);
  const auth = { Authorization: `Bearer ${session.access_token}` };
  const setup = await request.post(`${BASE_URL}/api/v1/auth/mfa/setup`, { headers: auth });
  expect(setup.ok(), await setup.text()).toBe(true);
  const { secret } = await setup.json();
  const confirm = await request.post(`${BASE_URL}/api/v1/auth/mfa/confirm`, {
    headers: auth,
    data: { code: totp(secret) },
  });
  expect(confirm.ok(), await confirm.text()).toBe(true);
  return session.access_token as string;
}

test.describe("Stage 7 — Ansible playbooks on a real Linux agent", () => {
  test.skip(!ADMIN_PASSWORD || !AGENT_BIN, "Set E2E_ADMIN_PASSWORD and E2E_AGENT_BIN");
  test.skip(!ansibleInstalled(), "ansible-core is not installed where the agent runs");
  test.setTimeout(6 * 60_000);

  let agent: ChildProcess | null = null;
  let stateDir = "";
  let agentLog = "";
  let target = "";

  test.afterEach(() => {
    agent?.kill("SIGTERM");
    if (stateDir) rmSync(stateDir, { recursive: true, force: true });
    if (target) rmSync(target, { force: true });
    if (test.info().status !== test.info().expectedStatus) console.log(`--- agent log ---\n${agentLog}`);
  });

  test("a playbook is stored, approved by a second person and run by the agent", async ({ page, request }) => {
    const stamp = Date.now();
    const hostname = `e2e-linux-${stamp}`;
    target = join(tmpdir(), `sofia-ansible-${stamp}.txt`);
    const message = `Hola desde SOFIA ${stamp} $(id) \`uname\``;

    // The console keeps the session in memory: take the admin token and the
    // tenant id from the API responses the console itself receives.
    let adminToken = "";
    let tenantId = "";
    page.on("response", async (resp) => {
      const url = resp.url();
      if (!resp.ok() || resp.request().method() !== "POST") return;
      if (/\/api\/v1\/auth\/(login|mfa\/verify|refresh)$/.test(url)) {
        const body = await resp.json().catch(() => ({}));
        if (body.access_token) adminToken = body.access_token;
      } else if (/\/api\/v1\/tenants$/.test(url)) {
        tenantId = (await resp.json()).id;
      }
    });

    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Ansible ${stamp}`, `e2e-ans-${stamp}`);
    expect(adminToken && tenantId).toBeTruthy();

    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E Linux");
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    const token = ((await tokenBox.textContent()) ?? "").trim();

    // The real agent enrols and then runs its loops, as the systemd service does.
    stateDir = mkdtempSync(join(tmpdir(), "sofia-ansible-agent-"));
    const runAgent = (args: string[]) => {
      const proc = spawn(AGENT_BIN, ["--api-url", BASE_URL, "--state-dir", stateDir, "--hostname", hostname, ...args], {
        stdio: ["ignore", "pipe", "pipe"],
      });
      proc.stdout?.on("data", (d) => (agentLog += d.toString()));
      proc.stderr?.on("data", (d) => (agentLog += d.toString()));
      return proc;
    };
    const enrolment = runAgent(["--enroll-token", token]);
    expect(await new Promise<number | null>((resolve) => enrolment.on("exit", resolve)), agentLog).toBe(0);
    agent = runAgent([]);

    // Library: a playbook that only targets this machine, with one variable.
    await page.getByRole("button", { name: "Automatización" }).click();
    const library = card(page, "Playbooks de Ansible (Linux)");
    await library.getByLabel("Nombre del playbook").fill("Mensaje E2E");
    await library.getByLabel("Contenido del playbook (YAML)").fill(
      [
        "- name: Mensaje E2E",
        "  hosts: localhost",
        "  gather_facts: false",
        "  tasks:",
        "    - name: Escribir archivo",
        "      ansible.builtin.copy:",
        `        dest: ${target}`,
        '        content: "{{ mensaje }}\\n"',
        "        mode: \"0600\"",
        "",
      ].join("\n")
    );
    await library.getByLabel("Variables (JSON, opcional)").fill('{"mensaje": {"type": "string", "required": true}}');
    await library.getByRole("button", { name: "Guardar playbook" }).click();
    await expect(library.getByRole("cell", { name: /Mensaje E2E/ })).toBeVisible();

    // A playbook aimed at other machines is refused by the server.
    await library.getByLabel("Nombre del playbook").fill("Remoto");
    await library.getByLabel("Contenido del playbook (YAML)").fill("- hosts: webservers\n  tasks: []\n");
    await library.getByRole("button", { name: "Guardar playbook" }).click();
    await expect(library.getByRole("alert")).toContainText("solo se admite el propio equipo");

    // Run request: Linux devices only; the variable is typed in the form.
    const run = card(page, "Ejecutar playbook");
    await run.getByLabel("Playbook a ejecutar").selectOption({ label: "Mensaje E2E" });
    await run.getByLabel("Variable mensaje").fill(message);
    await run.getByLabel(hostname).check();
    await run.getByRole("button", { name: "Solicitar ejecución" }).click();

    const runs = card(page, "Ejecuciones de Ansible");
    const job = runs.getByTestId("ansible-job").filter({ hasText: "Ansible: Mensaje E2E" });
    await expect(job.getByText("Pendiente de aprobación")).toBeVisible();
    await expect(job.getByText("debe aprobarlo otra persona")).toBeVisible();
    await expect(job.getByRole("button", { name: "Aprobar" })).toHaveCount(0);

    // Nothing runs before approval.
    await page.waitForTimeout(5_000);
    expect(existsSync(target)).toBe(false);

    // A second person approves.
    const approverToken = await createApprover(request, adminToken, tenantId, stamp);
    const jobs = await api(request, adminToken, tenantId, "/automation/jobs?kind=ansible");
    expect(jobs.items).toHaveLength(1);
    const approved = await api(request, approverToken, tenantId, `/automation/jobs/${jobs.items[0].id}/approve`, {});
    expect(approved.status).toBe("queued");

    // The agent picks it up, runs ansible-playbook and reports the recap
    // (the list refreshes every 15 s). The results opened when the run was requested.
    await expect(job.getByRole("button", { name: "Ocultar" })).toBeVisible();
    await expect(job.getByText("Correcto", { exact: true }).first()).toBeVisible({ timeout: 150_000 });
    await expect(job.getByText(/ok=1 changed=1 failed=0\s+unreachable=0 skipped=0/)).toBeVisible();
    await expect(job.getByText(/ansible-core \d+\.\d+/)).toBeVisible();
    await expect(job.getByText(/^Completado ·/)).toBeVisible({ timeout: 30_000 });

    // The playbook really ran on this machine, with the variable passed verbatim.
    expect(readFileSync(target, "utf8")).toBe(`${message}\n`);
  });
});
