/**
 * Playwright E2E Suite — Stage 1 Console Core & Multi-Tenancy
 * Execute against running full stack (NGINX + API + PostgreSQL + Web):
 *   E2E_BASE_URL=http://localhost:8080 npx playwright test tests/e2e/stage1-console.spec.ts
 */
import { test, expect } from "@playwright/test";

const BASE_URL = process.env.E2E_BASE_URL ?? "http://localhost:8080";
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@example.com";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";

test.describe("Stage 1 — Console Auth, Multi-Tenancy & Audit", () => {
  test.skip(!ADMIN_PASSWORD, "Set E2E_ADMIN_PASSWORD against live stack to execute E2E suite");

  test("superadmin logs in, creates a tenant and verifies audit trail", async ({ page }) => {
    await page.goto(`${BASE_URL}/login`);
    await page.getByLabel("Correo corporativo").fill(ADMIN_EMAIL);
    await page.getByLabel("Contraseña").fill(ADMIN_PASSWORD);
    await page.getByRole("button", { name: "Iniciar sesión" }).click();

    await expect(page.getByText("Empresa activa (Tenant):")).toBeVisible();

    await page.getByRole("button", { name: "Empresas" }).click();
    const slug = `e2e-${Date.now()}`;
    await page.getByPlaceholder("Nombre empresa (ej. ACME Corp)").fill("E2E Tenant Corp");
    await page.getByPlaceholder("Slug (ej. acme-corp)").fill(slug);
    await page.getByRole("button", { name: "Crear empresa" }).click();

    await expect(page.getByRole("cell", { name: slug })).toBeVisible();

    await page.getByRole("button", { name: "Auditoría" }).click();
    await expect(page.getByText("tenant.created").first()).toBeVisible();
  });
});
