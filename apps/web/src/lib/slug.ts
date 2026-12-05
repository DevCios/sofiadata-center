/** Same rule the API enforces for tenant slugs (tenants/schemas.py). */
export const SLUG_PATTERN = "[a-z0-9]+(-[a-z0-9]+)*";

/**
 * Normalises free text while the user types: lowercase, no accents, and any
 * run of other characters becomes a single hyphen. A trailing hyphen is kept
 * so the user can keep typing "acme-"; use finalizeSlug before submitting.
 */
export function toSlugInput(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+/, "")
    .slice(0, 63);
}

/** Final slug: like toSlugInput but without leading or trailing hyphens. */
export function finalizeSlug(value: string): string {
  return toSlugInput(value).replace(/-+$/, "");
}
