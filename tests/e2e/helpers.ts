/** Shared helpers for the console E2E suites (run against the live stack). */
import { expect, type Page } from "@playwright/test";
import { createHmac } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

export const BASE_URL = process.env.E2E_BASE_URL ?? "http://localhost:8080";
export const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@example.com";
export const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";

/** RFC 6238 TOTP (SHA-1, 30 s, 6 digits) from a base32 secret for a given time step. */
export function totp(secret: string, step = Math.floor(Date.now() / 30000)): string {
  const bits = [...secret]
    .map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1] & 0xf;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

// The API accepts each TOTP code once, and specs may run in separate worker
// processes: keep the enrolled secret and the last used step on disk.
const STATE_FILE = join(process.env.E2E_STATE_DIR ?? tmpdir(), "sofia-e2e-mfa.json");

interface MfaState {
  secret?: string;
  lastStep?: number;
}

function readState(): MfaState {
  try {
    return JSON.parse(readFileSync(STATE_FILE, "utf8")) as MfaState;
  } catch {
    return {};
  }
}

function writeState(state: MfaState): void {
  mkdirSync(dirname(STATE_FILE), { recursive: true });
  writeFileSync(STATE_FILE, JSON.stringify(state), { mode: 0o600 });
}

/** A code from a time step no earlier login has used (waits for the next step if needed). */
async function freshCode(secret: string): Promise<string> {
  const state = readState();
  let step = Math.floor(Date.now() / 30000);
  if (state.lastStep !== undefined && step <= state.lastStep) {
    await new Promise((r) => setTimeout(r, (state.lastStep! + 1) * 30000 - Date.now() + 500));
    step = Math.floor(Date.now() / 30000);
  }
  writeState({ ...state, secret, lastStep: step });
  return totp(secret, step);
}

/** Signs in as the superadmin, enrolling MFA on first use (ADR-0007). */
export async function loginAsAdmin(page: Page): Promise<void> {
  await page.goto(`${BASE_URL}/login`);
  await page.getByLabel("Correo corporativo").fill(ADMIN_EMAIL);
  await page.getByLabel("Contraseña").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();

  const codeInput = page.getByLabel("Código MFA");
  await expect(codeInput).toBeVisible();
  // During enrolment the key sits in a collapsed <details> next to the QR code,
  // so detect it by presence and read its text content, not its visibility.
  const secretBox = page.getByTestId("mfa-secret");
  const enrolling = (await secretBox.count()) > 0;
  if (enrolling) await expect(secretBox).not.toHaveText("Generando...");
  const secret = enrolling
    ? ((await secretBox.textContent()) ?? "").trim()
    : (process.env.E2E_ADMIN_TOTP_SECRET ?? readState().secret);
  if (!secret) throw new Error("MFA already enrolled: set E2E_ADMIN_TOTP_SECRET");
  await codeInput.fill(await freshCode(secret));
  await page.getByRole("button", { name: enrolling ? "Activar MFA" : "Verificar código" }).click();
  if (enrolling) {
    // Recovery codes are shown once after enrolment.
    await expect(page.getByTestId("mfa-recovery-codes").locator("li")).toHaveCount(8);
    await page.getByRole("button", { name: "Ya los guardé, continuar" }).click();
  }
  await expect(page.getByText("Empresa activa (Tenant):")).toBeVisible();
}

/** Creates a tenant from the console and makes it the active one. */
export async function createAndSelectTenant(page: Page, name: string, slug: string): Promise<void> {
  await page.getByRole("button", { name: "Empresas" }).click();
  await page.getByPlaceholder("Nombre empresa (ej. ACME Corp)").fill(name);
  await page.getByPlaceholder("Slug (ej. acme-corp)").fill(slug);
  await page.getByRole("button", { name: "Crear empresa" }).click();
  await expect(page.getByRole("cell", { name: slug })).toBeVisible();
  await page.locator("#tenant-selector").selectOption({ label: `${name} (${slug})` });
}
