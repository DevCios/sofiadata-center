/**
 * Playwright E2E Suite — Stage 7 S7.4 Asset lifecycle
 *
 * A simulated Windows agent enrolls in a Lima site. From the console the admin
 * registers a laptop linked to that agent (site inherited, assigned, warranty
 * about to expire) and a monitor without agent, follows the warranty notice
 * from the summary, moves the laptop through repair, edits it and retires the
 * monitor, checking the history at each step.
 *
 *   E2E_BASE_URL=http://localhost:8080 E2E_ADMIN_PASSWORD=... npx playwright test stage7-assets.spec.ts
 */
import { test, expect } from "@playwright/test";
import { ADMIN_PASSWORD, card, createAndSelectTenant, enrollAgent, loginAsAdmin } from "./helpers";

function isoDate(daysFromToday: number): string {
  const d = new Date(Date.now() + daysFromToday * 86_400_000);
  return d.toISOString().slice(0, 10);
}

test.describe("Stage 7 — Asset lifecycle and warranty notices", () => {
  test.skip(!ADMIN_PASSWORD, "Set E2E_ADMIN_PASSWORD against live stack to execute E2E suite");
  test.setTimeout(3 * 60_000);

  test("register assets with and without agent, follow warranty notices and the life cycle", async ({ page, request }) => {
    const stamp = Date.now();
    const hostname = `E2E-ACT-${stamp}`;
    const warranty = isoDate(10);
    await loginAsAdmin(page);
    await createAndSelectTenant(page, `E2E Activos ${stamp}`, `e2e-act-${stamp}`);

    await page.getByRole("button", { name: "Sucursales" }).click();
    await page.getByPlaceholder("Código (ej. HQ-01)").fill("LIM");
    await page.getByPlaceholder("Nombre sucursal").fill("Lima");
    await page.getByRole("button", { name: "Crear sucursal" }).click();
    await expect(page.getByRole("cell", { name: "Lima" })).toBeVisible();

    await page.getByRole("button", { name: "Dispositivos" }).click();
    await page.getByPlaceholder("Etiqueta (ej. Oficina Central Windows)").fill("E2E activos");
    await page.getByLabel("Sucursal del token").selectOption({ label: "Lima" });
    await page.getByRole("button", { name: "Generar token" }).click();
    const tokenBox = page.getByText("Token generado (se muestra una sola vez):").locator("xpath=following-sibling::p[1]");
    await expect(tokenBox).not.toBeEmpty();
    await enrollAgent(request, ((await tokenBox.textContent()) ?? "").trim(), hostname);

    // A laptop linked to the agent: the site comes from the device.
    await page.getByRole("button", { name: "Activos", exact: true }).click();
    await page.getByRole("button", { name: "Nuevo activo" }).click();
    const form = card(page, "Nuevo activo");
    await form.getByLabel("Etiqueta").fill("LAP-0001");
    await form.getByLabel("Nombre", { exact: true }).fill("Portátil de contabilidad");
    await form.getByLabel("Categoría").selectOption({ label: "Portátil" });
    await form.getByLabel("Fabricante").fill("Dell");
    await form.getByLabel("Equipo enlazado").selectOption({ label: `Agente: ${hostname} (Lima)` });
    await form.getByLabel("Garantía hasta").fill(warranty);
    await form.getByLabel("Responsable (opcional)").fill("Ana Pérez");
    await form.getByRole("button", { name: "Registrar activo" }).click();

    const laptop = card(page, /^LAP-0001 · Portátil de contabilidad$/);
    await expect(laptop).toBeVisible();
    await expect(laptop.getByText("Asignado", { exact: true })).toBeVisible();
    await expect(laptop.getByText(`Agente: ${hostname}`)).toBeVisible();
    await expect(laptop.getByText("Lima", { exact: true })).toBeVisible();
    await expect(laptop.getByText("Vence en 10 d")).toBeVisible();
    await expect(laptop.getByText(`Aviso: la garantía vence el ${warranty}`)).toBeVisible();
    await expect(laptop.getByText("Activo registrado")).toBeVisible();

    // Repair keeps the assignee.
    await laptop.getByLabel("Nuevo estado").selectOption({ label: "En reparación" });
    await laptop.getByLabel("Nota").fill("Pantalla rota");
    await laptop.getByRole("button", { name: "Cambiar estado" }).click();
    await expect(laptop.getByText("Estado: Asignado → En reparación · responsable: Ana Pérez · Pantalla rota")).toBeVisible();

    // Edit: the change is recorded.
    await laptop.getByRole("button", { name: "Editar" }).click();
    const edit = card(page, "Editar LAP-0001");
    await edit.getByLabel("Número de serie").fill("SN-E2E-1");
    await edit.getByRole("button", { name: "Guardar cambios" }).click();
    await expect(laptop.getByText("Datos actualizados (1 campos)")).toBeVisible();
    await expect(laptop.getByText("SN-E2E-1")).toBeVisible();
    await laptop.getByRole("button", { name: "Cerrar detalle" }).click();

    // A monitor without agent, in stock at Lima.
    await page.getByRole("button", { name: "Nuevo activo" }).click();
    await form.getByLabel("Etiqueta").fill("MON-0001");
    await form.getByLabel("Nombre", { exact: true }).fill("Monitor 24 pulgadas");
    await form.getByLabel("Categoría").selectOption({ label: "Monitor" });
    await form.getByLabel("Sucursal").selectOption({ label: "Lima" });
    await form.getByRole("button", { name: "Registrar activo" }).click();
    const monitor = card(page, /^MON-0001 · Monitor 24 pulgadas$/);
    await expect(monitor.getByText("En stock", { exact: true })).toBeVisible();

    // Retire it: retired is final.
    await monitor.getByLabel("Nuevo estado").selectOption({ label: "Retirado" });
    await monitor.getByRole("button", { name: "Cambiar estado" }).click();
    await expect(monitor.getByText("Un activo retirado ya no cambia de estado.")).toBeVisible();
    await monitor.getByRole("button", { name: "Cerrar detalle" }).click();

    // The warranty tile filters the list to the laptop.
    const list = card(page, "Activos");
    await expect(list.getByRole("row")).toHaveCount(3);
    await page.getByRole("button", { name: /Garantía por vencer \(30 d\)\s*1/ }).click();
    await expect(list.getByLabel("Garantía")).toHaveValue("expiring");
    await expect(list.getByRole("row")).toHaveCount(2);
    await expect(list.getByRole("row", { name: /LAP-0001/ })).toBeVisible();
  });
});
