/**
 * Playwright E2E Suite — Stage 7 S7.3 Reports
 *
 * A simulated Windows agent enrolls in a Lima site and reports metrics. From the
 * console the admin generates an inventory report (CSV) and an availability
 * report (printable HTML), downloads both through the authenticated download
 * and checks their content, schedules a weekly report and deletes a run.
 *
 *   E2E_BASE_URL=http://localhost:8080 E2E_ADMIN_PASSWORD=... npx playwright test stage7-reports.spec.ts
 */
import { readFile } from "node:fs/promises";
import { test, expect, type Page } from "@playwright/test";
import { ADMIN_PASSWORD, card, createAndSelectTenant, enrollAgent, loginAsAdmin, signedPost } from "./helpers";

async function downloadFrom(page: Page, rowName: RegExp): Promise<{ name: string; body: Buffer }> {
  const row = card(page, "Reportes generados").getByRole("row", { name: rowName }).first();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    row.getByRole("button", { name: /^Descargar/ }).click(),
  ]);
  const path = await download.path();
  return { name: download.suggestedFilename(), body: await readFile(path) };
}

test.describe("Stage 7 — Reports: generation, download and schedules", () => {
  test.skip(!ADMIN_PASSWORD, "Set E2E_ADMIN_PASSWORD against live stack to execute E2E suite");
  test.setTimeout(4 * 60_000);

  test("generate CSV and HTML reports, download them and schedule one", async ({ page, request }) => {
    const stamp = Date.now();
    const hostname = `E2E-REP-${stamp}`;
    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Reportes ${stamp}`, `e2e-rep-${stamp}`);

    await page.getByRole("button", { name: "Sucursales" }).click();
    await page.getByPlaceholder("Código (ej. HQ-01)").fill("LIM");
    await page.getByPlaceholder("Nombre sucursal").fill("Lima");
    await page.getByRole("button", { name: "Crear sucursal" }).click();
    await expect(page.getByRole("cell", { name: "Lima" })).toBeVisible();

    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E reportes");
    await page.getByLabel("Sucursal del token").selectOption({ label: "Lima" });
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    const agent = await enrollAgent(request, ((await tokenBox.textContent()) ?? "").trim(), hostname);
    const metrics = await signedPost(request, agent, "/api/v1/agent/metrics", {
      cpu_percent: 20,
      ram_percent: 30,
      disk_percent: 40,
    });
    expect(metrics.status(), await metrics.text()).toBe(200);

    // Inventory as CSV for the Lima site.
    await page.getByRole("button", { name: "Reportes" }).click();
    const form = card(page, "Generar reporte");
    await expect(form).toBeVisible();
    await form.getByLabel("Tipo de reporte").selectOption({ label: "Inventario" });
    await form.getByLabel("Formato").selectOption("csv");
    await form.getByLabel("Sucursal").selectOption({ label: "Lima" });
    await form.getByRole("button", { name: "Generar" }).click();
    await expect(form.getByRole("status")).toHaveText(/Reporte generado: Inventario .*\(1 filas\)/);

    const csv = await downloadFrom(page, /Inventario.*CSV/);
    expect(csv.name).toMatch(/^inventory-\d{8}-\d{4}\.csv$/);
    expect(csv.body.subarray(0, 3)).toEqual(Buffer.from([0xef, 0xbb, 0xbf]));
    const csvText = csv.body.toString("utf8");
    expect(csvText).toContain(hostname);
    expect(csvText).toContain("Lima");

    // Availability as printable HTML for the whole tenant.
    await form.getByLabel("Tipo de reporte").selectOption({ label: "Disponibilidad" });
    await form.getByLabel("Formato").selectOption("html");
    await form.getByLabel("Sucursal").selectOption({ label: "Todas mis sucursales" });
    await form.getByLabel("Periodo (días)").fill("7");
    await form.getByRole("button", { name: "Generar" }).click();
    await expect(form.getByRole("status")).toHaveText(/Reporte generado: Disponibilidad/);

    const html = await downloadFrom(page, /Disponibilidad.*HTML · últimos 7 días/);
    expect(html.name).toMatch(/^availability-\d{8}-\d{4}\.html$/);
    const htmlText = html.body.toString("utf8");
    expect(htmlText).toMatch(/^<!DOCTYPE html>/i);
    expect(htmlText).toContain(hostname);
    expect(htmlText).not.toContain("<script");

    // A weekly schedule shows its next run and its owner.
    const schedules = card(page, "Reportes programados");
    await schedules.getByRole("button", { name: "Nueva programación" }).click();
    await schedules.getByLabel("Nombre").fill("Inventario semanal Lima");
    await schedules.getByLabel("Tipo de reporte").selectOption({ label: "Inventario" });
    await schedules.getByLabel("Sucursal").selectOption({ label: "Lima" });
    await schedules.getByLabel("Frecuencia").selectOption("weekly");
    await schedules.getByLabel("Día de la semana").selectOption({ label: "Lunes" });
    await schedules.getByLabel("Hora local").selectOption("7");
    await schedules.getByRole("button", { name: "Crear programación" }).click();
    const item = schedules.getByRole("listitem").filter({ hasText: "Inventario semanal Lima" });
    await expect(item).toBeVisible();
    await expect(item).toContainText("Cada lunes a las 07:00");
    await expect(item).toContainText(/Próxima: \d/);
    await expect(item).toContainText("Responsable:");

    // Deleting a generated run removes it from the list.
    const runs = card(page, "Reportes generados");
    await expect(runs.getByRole("row")).toHaveCount(3);
    page.once("dialog", (dialog) => dialog.accept());
    await runs.getByRole("button", { name: /^Eliminar Inventario/ }).click();
    await expect(runs.getByRole("row")).toHaveCount(2);
  });
});
