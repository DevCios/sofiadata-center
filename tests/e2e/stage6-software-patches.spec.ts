/**
 * Playwright E2E Suite — Stage 6 Software & Patch Management
 *
 * Drives the console against the live stack. A simulated Windows agent
 * (Ed25519 key generated here, signed requests per ADR-0004/0007) enrols and
 * reports a Windows Update scan, so the flow needs no real endpoint. Installing
 * software or patches on a real Windows machine is NOT covered here.
 *
 *   E2E_BASE_URL=http://localhost:8080 E2E_ADMIN_PASSWORD=... npx playwright test tests/e2e/stage6-software-patches.spec.ts
 */
import { test, expect, type APIRequestContext } from "@playwright/test";
import { createHash, generateKeyPairSync, randomUUID, sign, type KeyObject } from "node:crypto";
import { ADMIN_PASSWORD, BASE_URL, createAndSelectTenant, loginAsAdmin } from "./helpers";

interface SimulatedAgent {
  deviceId: string;
  privateKey: KeyObject;
}

async function enrollAgent(request: APIRequestContext, token: string, hostname: string): Promise<SimulatedAgent> {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const rawPublic = publicKey.export({ format: "der", type: "spki" }).subarray(-32);
  const resp = await request.post(`${BASE_URL}/api/v1/agent/enroll`, {
    data: {
      enrollment_token: token,
      hostname,
      os_family: "windows",
      public_key_ed25519: rawPublic.toString("base64"),
      agent_version: "0.6.0",
    },
  });
  expect(resp.status(), await resp.text()).toBe(201);
  return { deviceId: (await resp.json()).device_id, privateKey };
}

async function signedPost(request: APIRequestContext, agent: SimulatedAgent, path: string, body: unknown) {
  const raw = Buffer.from(JSON.stringify(body));
  const timestamp = String(Math.floor(Date.now() / 1000));
  const nonce = randomUUID().replace(/-/g, "");
  const bodyHash = createHash("sha256").update(raw).digest("hex");
  const canonical = Buffer.from(`POST\n${path}\n${timestamp}\n${nonce}\n${bodyHash}`);
  return request.post(`${BASE_URL}${path}`, {
    data: raw,
    headers: {
      "Content-Type": "application/json",
      "X-Device-ID": agent.deviceId,
      "X-Timestamp": timestamp,
      "X-Nonce": nonce,
      "X-Signature": sign(null, canonical, agent.privateKey).toString("base64"),
    },
  });
}

test.describe("Stage 6 — Software catalog, maintenance windows, patch deployments and compliance", () => {
  test.skip(!ADMIN_PASSWORD, "Set E2E_ADMIN_PASSWORD against live stack to execute E2E suite");

  test("admin manages software and patches for a simulated Windows device", async ({ page, request }) => {
    const stamp = Date.now();
    const hostname = `E2E-WIN-${stamp}`;
    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Patches ${stamp}`, `e2e-patch-${stamp}`);

    // Enrolment token from the console, used by the simulated agent.
    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E Windows");
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    const agent = await enrollAgent(request, ((await tokenBox.textContent()) ?? "").trim(), hostname);

    const scan = await signedPost(request, agent, "/api/v1/agent/patches", {
      pending: [
        { kb: "KB5034441", title: "2026-12 Cumulative Update", classification: "Security Updates", size_bytes: 1024 },
        { title: "Defender definitions", classification: "Definition Updates", size_bytes: 10 },
      ],
      installed: [],
      reboot_required: false,
      scanned_at: new Date().toISOString(),
    });
    expect(scan.status(), await scan.text()).toBe(200);

    await page.getByRole("button", { name: "Software y Parches" }).click();

    // Compliance: one pending security update makes the only device non-compliant.
    await expect(page.getByTestId("compliance-percent")).toContainText("0%");
    const complianceRow = page.getByRole("table", { name: "Cumplimiento por equipo" }).getByRole("row", { name: new RegExp(hostname) });
    await expect(complianceRow).toContainText("No cumple");
    await expect(complianceRow).toContainText("1 actualización(es) de seguridad o críticas pendientes.");

    // WinGet catalog.
    await page.getByLabel("ID del paquete WinGet").fill("7zip.7zip");
    await page.getByLabel("Nombre visible").fill("7-Zip");
    await page.getByRole("button", { name: "Añadir al catálogo" }).click();
    await expect(page.getByRole("cell", { name: "7zip.7zip" })).toBeVisible();

    // Maintenance window.
    const windowName = `Sábado noche ${stamp}`;
    await page.getByLabel("Nombre de la ventana").fill(windowName);
    await page.getByLabel("Zona horaria").fill("America/Lima");
    await page.getByLabel("Hora de inicio").fill("22:00");
    await page.getByLabel("Duración en horas").fill("4");
    await page.getByRole("button", { name: "Crear ventana" }).click();
    await expect(page.getByText(windowName).first()).toBeVisible();

    // Patch deployment to that device inside the window; it waits for a second approver.
    const deploymentName = `Parches E2E ${stamp}`;
    await page.getByLabel("Nombre del despliegue").fill(deploymentName);
    await page.getByLabel("KB a instalar").fill("KB5034441");
    await page.getByText("Equipos concretos").click();
    // The WinGet form lists the same device as "HOST(online)"; the patch form uses the bare hostname.
    await page.getByLabel(hostname, { exact: true }).check();
    const windowSelect = page.getByLabel("Ventana de mantenimiento");
    const windowValue = await windowSelect.locator("option", { hasText: windowName }).getAttribute("value");
    await windowSelect.selectOption(windowValue ?? "");
    await page.getByLabel("Reinicio").selectOption("if_required");
    await page.getByRole("button", { name: "Solicitar despliegue de parches" }).click();

    const deploymentRow = page.getByText(deploymentName).first();
    await expect(deploymentRow).toBeVisible();
    await expect(page.getByText("Pendiente de aprobación").first()).toBeVisible();
    // Two-person rule: the creator is never offered the approve button.
    await expect(page.getByRole("button", { name: "Aprobar" })).toHaveCount(0);
  });
});
