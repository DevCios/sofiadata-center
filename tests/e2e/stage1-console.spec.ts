/**
 * Playwright E2E Suite — Stage 1 Console Core & Multi-Tenancy
 * Execute against running full stack (NGINX + API + PostgreSQL + Web):
 *   E2E_BASE_URL=http://localhost:8080 npx playwright test tests/e2e/stage1-console.spec.ts
 */
import { test, expect } from "@playwright/test";
import { createHmac } from "node:crypto";

/** RFC 6238 TOTP (SHA-1, 30 s, 6 digits) from a base32 secret. */
function totp(secret: string): string {
  const bits = [...secret]
    .map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1] & 0xf;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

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

    // Mandatory MFA (ADR-0007): enrol on first login, otherwise answer the challenge.
    const codeInput = page.getByLabel("Código MFA");
    await expect(codeInput).toBeVisible();
    // During enrolment the key sits in a collapsed <details> next to the QR code,
    // so detect it by presence and read its text content, not its visibility.
    const secretBox = page.getByTestId("mfa-secret");
    const enrolling = (await secretBox.count()) > 0;
    if (enrolling) await expect(secretBox).not.toHaveText("Generando...");
    const secret = enrolling
      ? ((await secretBox.textContent()) ?? "").trim()
      : process.env.E2E_ADMIN_TOTP_SECRET;
    if (!secret) throw new Error("MFA already enrolled: set E2E_ADMIN_TOTP_SECRET");
    await codeInput.fill(totp(secret));
    await page.getByRole("button", { name: enrolling ? "Activar MFA" : "Verificar código" }).click();
    if (enrolling) {
      // Recovery codes are shown once after enrolment.
      await expect(page.getByTestId("mfa-recovery-codes").locator("li")).toHaveCount(8);
      await page.getByRole("button", { name: "Ya los guardé, continuar" }).click();
    }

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
