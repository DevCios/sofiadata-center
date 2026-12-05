/**
 * Playwright E2E Suite — Stage 7 S7.2 Service Desk
 *
 * A simulated Windows agent (signed requests, ADR-0004/0007) reports metrics
 * over the thresholds, so the live stack raises a critical and a warning alert.
 * The critical one becomes a ticket through the Celery Beat task
 * (tickets-from-critical-alerts, every 60 s); the warning one is turned into a
 * ticket from the console. A manual ticket then goes through the whole life
 * cycle: assignment, internal note, reply, pause, resume, resolve and close.
 *
 *   E2E_BASE_URL=http://localhost:8080 E2E_ADMIN_PASSWORD=... npx playwright test stage7-tickets.spec.ts
 */
import { test, expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";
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
      agent_version: "0.7.0",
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

/** A console card (<section>) by its heading. */
function card(page: Page, title: string | RegExp): Locator {
  return page.locator("section", { has: page.getByRole("heading", { name: title, exact: typeof title === "string" }) });
}

test.describe("Stage 7 — Service Desk with SLA, escalation and alert tickets", () => {
  test.skip(!ADMIN_PASSWORD, "Set E2E_ADMIN_PASSWORD against live stack to execute E2E suite");
  test.setTimeout(5 * 60_000);

  test("tickets from alerts (automatic and manual) and a full manual life cycle", async ({ page, request }) => {
    const stamp = Date.now();
    const hostname = `E2E-DESK-${stamp}`;
    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Mesa ${stamp}`, `e2e-desk-${stamp}`);

    await page.getByRole("button", { name: "Sucursales" }).click();
    await page.getByPlaceholder("Código (ej. HQ-01)").fill("LIM");
    await page.getByPlaceholder("Nombre sucursal").fill("Lima");
    await page.getByRole("button", { name: "Crear sucursal" }).click();
    await expect(page.getByRole("cell", { name: "Lima" })).toBeVisible();

    // SLA settings: a holiday, and automatic tickets for critical alerts.
    await page.getByRole("button", { name: "Mesa de ayuda" }).click();
    await expect(page.getByRole("heading", { name: "Mesa de ayuda", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Configurar SLA" }).click();
    const settings = card(page, "Configuración de la mesa de ayuda");
    await expect(settings.getByLabel("Zona horaria (IANA)")).toHaveValue("America/Lima");
    await settings.getByLabel("Feriados (AAAA-MM-DD, uno por línea)").fill("2026-12-25");
    await settings.getByLabel("Respuesta Alta").fill("90");
    await settings.getByLabel("Abrir tickets automáticamente para alertas críticas nuevas").check();
    await settings.getByRole("button", { name: "Guardar configuración" }).click();
    await expect(settings.getByText("Configuración guardada.")).toBeVisible();

    // A simulated agent in Lima reports CPU 97 % (critical) and disk 85 % (warning).
    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E mesa");
    await page.getByLabel("Sucursal del token").selectOption({ label: "Lima" });
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    const agent = await enrollAgent(request, ((await tokenBox.textContent()) ?? "").trim(), hostname);
    const metrics = await signedPost(request, agent, "/api/v1/agent/metrics", {
      cpu_percent: 97,
      ram_percent: 40,
      disk_percent: 85,
    });
    expect(metrics.status(), await metrics.text()).toBe(200);
    expect((await metrics.json()).alerts_triggered).toBe(2);

    // The warning alert becomes a ticket from the console (priority high).
    await page.getByRole("button", { name: "Monitoreo y Alertas" }).click();
    const diskAlert = page.getByRole("row", { name: new RegExp(`Disco en nivel WARNING en ${hostname}`) });
    await expect(diskAlert).toBeVisible();
    await diskAlert.getByRole("button", { name: "Crear ticket" }).click();
    const diskTicket = card(page, new RegExp(`· Disco en nivel WARNING en ${hostname}`));
    await expect(diskTicket).toBeVisible();
    await expect(diskTicket.getByLabel("Cambiar prioridad")).toHaveValue("high");
    const diskNumber = ((await diskTicket.getByRole("heading").first().textContent()) ?? "").split(" ")[0];
    await expect(diskTicket.getByText("Ticket creado desde una alerta")).toBeVisible();
    await expect(diskTicket.getByText("Lima", { exact: true })).toBeVisible();
    await diskTicket.getByRole("button", { name: "Cerrar detalle" }).click();

    // The critical alert is ticketed by Celery Beat (runs every minute).
    const list = card(page, "Tickets");
    const cpuRow = list.getByRole("row", { name: new RegExp(`CPU en nivel CRITICAL en ${hostname}`) });
    await expect(async () => {
      await page.getByRole("button", { name: "Monitoreo y Alertas" }).click();
      await page.getByRole("button", { name: "Mesa de ayuda" }).click();
      await expect(cpuRow).toBeVisible({ timeout: 5_000 });
    }).toPass({ timeout: 150_000, intervals: [10_000] });
    await expect(cpuRow.getByText("Crítica", { exact: true })).toBeVisible();
    await expect(cpuRow.getByText(/Respuesta en \d+ min/)).toBeVisible();

    // Manual ticket, assigned at creation.
    await page.getByRole("button", { name: "Nuevo ticket" }).click();
    const form = card(page, "Nuevo ticket");
    await form.getByLabel("Título", { exact: true }).fill("Impresora de recepción sin red");
    await form.getByLabel("Descripción").fill("No imprime desde las 9:00.");
    await form.getByLabel("Prioridad", { exact: true }).selectOption("medium");
    await form.getByLabel("Solicitante").fill("Recepción");
    await form.getByLabel("Sucursal", { exact: true }).selectOption({ label: "Lima" });
    await form.getByLabel("Equipo afectado").selectOption({ label: hostname });
    await form.getByLabel("Asignar a").selectOption({ index: 1 });
    await form.getByRole("button", { name: "Crear ticket" }).click();

    const detail = card(page, /· Impresora de recepción sin red/);
    await expect(detail).toBeVisible();
    await expect(detail.getByText("Asignación actualizada")).toBeVisible();
    await expect(detail.getByText(hostname, { exact: true })).toBeVisible();

    // Internal note does not answer the requester; a reply does.
    await detail.getByLabel("Comentario").fill("Revisar el cable de red del switch 2.");
    await detail.getByLabel(/Nota interna/).check();
    await detail.getByRole("button", { name: "Agregar comentario" }).click();
    await expect(detail.getByText("Revisar el cable de red del switch 2.")).toBeVisible();
    await expect(detail.getByText(/· Nota interna/)).toBeVisible();
    await detail.getByLabel("Comentario").fill("Vamos en camino.");
    await detail.getByRole("button", { name: "Agregar comentario" }).click();
    await expect(detail.getByText("Vamos en camino.")).toBeVisible();

    // Pause, resume, resolve and close.
    const status = detail.getByLabel("Cambiar estado");
    await status.selectOption("on_hold");
    await expect(detail.getByText("SLA en pausa")).toBeVisible();
    await status.selectOption("in_progress");
    await expect(detail.getByText("Estado: En espera → En curso")).toBeVisible();
    await detail.getByLabel("Cambiar prioridad").selectOption("high");
    await expect(detail.getByText("Prioridad: Media → Alta")).toBeVisible();
    await status.selectOption("resolved");
    await expect(detail.getByText("SLA cumplido")).toBeVisible();
    await status.selectOption("closed");
    await expect(detail.getByText("Estado: Resuelto → Cerrado")).toBeVisible();
    await expect(status).toBeDisabled();
    await expect(detail.getByLabel("Comentario")).toHaveCount(0);

    // List filters: closed tickets leave the open view; search by number.
    await expect(list.getByRole("row", { name: /Impresora de recepción sin red/ })).toHaveCount(0);
    await list.getByLabel("Estado", { exact: true }).selectOption("closed");
    await expect(list.getByRole("row", { name: /Impresora de recepción sin red/ })).toBeVisible();
    await list.getByLabel("Estado", { exact: true }).selectOption("open");
    await list.getByLabel("Buscar").fill(diskNumber);
    await expect(list.locator("tbody tr")).toHaveCount(1);
    await expect(list.getByRole("row", { name: /Disco en nivel WARNING/ })).toBeVisible();

    // Summary tiles reflect the two open alert tickets.
    await expect(page.locator("p", { hasText: /^Abiertos$/ }).locator("xpath=following-sibling::p[1]")).toHaveText("2");
  });
});
