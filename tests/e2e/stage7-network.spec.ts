/**
 * Playwright E2E Suite — Stage 7 S7.1 network monitoring (ADR-0009)
 *
 * Unlike the Stage 6 suite, this one runs the REAL agent binary (Linux build,
 * 0.7.0) as the probe, against the live stack and a real net-snmp daemon
 * (tests/fixtures/snmpd/snmpd.sh). On Linux the agent has no ICMP, so
 * reachability comes from SNMP. A Windows probe on a real LAN is NOT covered.
 *
 *   E2E_AGENT_BIN=tests/e2e/.bin/endpoint-agent E2E_SNMP_TARGET=<snmpd ip> \
 *   E2E_ADMIN_PASSWORD=... npx playwright test stage7-network.spec.ts
 */
import { test, expect } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ADMIN_PASSWORD, BASE_URL, createAndSelectTenant, loginAsAdmin } from "./helpers";

const AGENT_BIN = process.env.E2E_AGENT_BIN ?? "";
const SNMP_TARGET = process.env.E2E_SNMP_TARGET ?? "";
const SNMP_COMMUNITY = process.env.E2E_SNMP_COMMUNITY ?? "e2e-community";
// TEST-NET-1 (RFC 5737): never answers, so the agent reports it unreachable.
const DEAD_TARGET = "192.0.2.10";

test.describe("Stage 7 — Network monitoring through a real agent probe", () => {
  test.skip(!ADMIN_PASSWORD || !AGENT_BIN || !SNMP_TARGET, "Set E2E_ADMIN_PASSWORD, E2E_AGENT_BIN and E2E_SNMP_TARGET");
  test.setTimeout(6 * 60_000);

  let agent: ChildProcess | null = null;
  let stateDir = "";
  let agentLog = "";

  test.afterEach(() => {
    agent?.kill("SIGTERM");
    if (stateDir) rmSync(stateDir, { recursive: true, force: true });
    if (test.info().status !== test.info().expectedStatus) console.log(`--- agent log ---\n${agentLog}`);
  });

  test("admin designates a probe and monitors SNMP and unreachable devices", async ({ page }) => {
    const stamp = Date.now();
    const hostname = `E2E-PROBE-${stamp}`;
    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Red ${stamp}`, `e2e-net-${stamp}`);

    // A site, and an enrolment token bound to it.
    await page.getByRole("button", { name: "Sucursales" }).click();
    await page.getByPlaceholder("Código (ej. HQ-01)").fill("LAB");
    await page.getByPlaceholder("Nombre sucursal").fill("Laboratorio");
    await page.getByRole("button", { name: "Crear sucursal" }).click();
    await expect(page.getByRole("cell", { name: "Laboratorio" })).toBeVisible();

    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E sonda");
    await page.getByLabel("Sucursal del token").selectOption({ label: "Laboratorio" });
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    const token = ((await tokenBox.textContent()) ?? "").trim();

    // The real agent enrols (and exits, as the installer does), then runs its
    // heartbeat and probe loops like the service.
    stateDir = mkdtempSync(join(tmpdir(), "sofia-probe-"));
    const runAgent = (args: string[]) => {
      const proc = spawn(AGENT_BIN, ["--api-url", BASE_URL, "--state-dir", stateDir, "--hostname", hostname, ...args], {
        stdio: ["ignore", "pipe", "pipe"],
      });
      proc.stdout?.on("data", (d) => (agentLog += d.toString()));
      proc.stderr?.on("data", (d) => (agentLog += d.toString()));
      return proc;
    };
    const enrolment = runAgent(["--enroll-token", token]);
    const exitCode = await new Promise<number | null>((resolve) => enrolment.on("exit", resolve));
    expect(exitCode, agentLog).toBe(0);
    expect(existsSync(stateDir) && readdirSync(stateDir).length > 0).toBe(true);
    agent = runAgent([]);

    // Network section: probe, credential and two devices.
    await page.getByRole("button", { name: "Red" }).click();
    const probeSelect = page.getByLabel("Equipo que actuará como sonda");
    await expect(probeSelect.locator("option", { hasText: hostname })).toHaveCount(1);
    await probeSelect.selectOption({ label: (await probeSelect.locator("option", { hasText: hostname }).textContent()) ?? "" });
    await page.getByRole("button", { name: "Designar sonda" }).click();
    const probes = page.getByRole("table", { name: "Sondas de red" });
    await expect(probes.getByRole("cell", { name: hostname })).toBeVisible();
    await expect(probes.getByText("requiere 0.7.0")).toHaveCount(0);

    const credForm = page.locator("form", { has: page.getByRole("button", { name: "Guardar credencial" }) });
    await credForm.getByLabel("Nombre", { exact: true }).fill("Lab v2c");
    await credForm.getByLabel("Comunidad").fill(SNMP_COMMUNITY);
    await credForm.getByRole("button", { name: "Guardar credencial" }).click();
    const creds = page.getByRole("table", { name: "Credenciales SNMP" });
    await expect(creds.getByRole("cell", { name: "Lab v2c" })).toBeVisible();
    await expect(page.getByText(SNMP_COMMUNITY)).toHaveCount(0); // write-only secret

    const addDevice = async (name: string, address: string, withCredential: boolean) => {
      const form = page.locator("form", { has: page.getByRole("button", { name: "Agregar equipo" }) });
      await form.getByLabel("Sucursal", { exact: true }).selectOption({ label: "Laboratorio" });
      await form.getByLabel("Nombre", { exact: true }).fill(name);
      await form.getByLabel("Dirección IP o nombre DNS", { exact: true }).fill(address);
      await form.getByLabel("Tipo", { exact: true }).selectOption({ label: "Switch" });
      await form.getByLabel("Sonda", { exact: true }).selectOption({ label: hostname });
      await form.getByLabel("Credencial SNMP", { exact: true }).selectOption(withCredential ? { label: "Lab v2c (v2c)" } : { label: "Solo ICMP" });
      await form.getByLabel("Intervalo (segundos)", { exact: true }).fill("30");
      await form.getByRole("button", { name: "Agregar equipo" }).click();
      await expect(page.getByRole("table", { name: "Equipos de red" }).getByRole("button", { name })).toBeVisible();
    };
    await addDevice("Switch lab", SNMP_TARGET, true);
    await addDevice("Equipo apagado", DEAD_TARGET, false);

    // The next heartbeat flags the agent as a probe; it fetches its targets,
    // polls them and reports. The list refreshes every 30 s.
    const devices = page.getByRole("table", { name: "Equipos de red" });
    const row = (name: string) => devices.getByRole("row").filter({ has: page.getByRole("button", { name }) });
    await expect(row("Switch lab").getByText("En línea")).toBeVisible({ timeout: 150_000 });
    await expect(row("Switch lab")).toContainText("probe-lab"); // sysName from SNMP

    // Two consecutive failed polls mark the dead device down and open an alert.
    await expect(row("Equipo apagado").getByText("Caído")).toBeVisible({ timeout: 180_000 });
    // Status turns down on the first failure; the alert waits for the second.
    await expect(row("Equipo apagado").getByRole("cell").nth(6)).toHaveText("1", { timeout: 120_000 });

    // Detail: SNMP system data and interfaces from the real daemon.
    await row("Switch lab").getByRole("button", { name: "Switch lab" }).click();
    await expect(page.getByText("Detalle: Switch lab")).toBeVisible();
    await expect(page.getByTestId("availability-24h")).toHaveText("100.0 %");
    await expect(page.getByRole("table", { name: "Interfaces" }).getByRole("cell", { name: "lo", exact: true })).toBeVisible();

    // The alert is visible in the shared alert list.
    await page.getByRole("button", { name: "Monitoreo y Alertas" }).click();
    await expect(page.getByText(`Dispositivo de red sin respuesta: Equipo apagado (${DEAD_TARGET})`)).toBeVisible({
      timeout: 45_000,
    });
  });
});
