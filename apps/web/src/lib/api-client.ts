import type { ApiErrorEnvelope, PaginatedResponse } from "@/lib/types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8080/api/v1";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly correlationId: string;

  constructor(status: number, code: string, message: string, correlationId = "") {
    super(message);
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  token?: string | null;
  tenantId?: string | null;
  body?: unknown;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { token, tenantId, body, headers: extraHeaders, ...rest } = options;
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(tenantId ? { "X-Tenant-ID": tenantId } : {}),
    ...(extraHeaders as Record<string, string> | undefined),
  };

  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers,
    credentials: "include",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const rawText = await response.text();
  const parsed = rawText ? (JSON.parse(rawText) as unknown) : null;

  if (!response.ok) {
    const errEnv = parsed as ApiErrorEnvelope | null;
    throw new ApiClientError(
      response.status,
      errEnv?.error?.code ?? "HTTP_ERROR",
      errEnv?.error?.message ?? `Error HTTP ${response.status}`,
      errEnv?.error?.correlation_id ?? ""
    );
  }

  return parsed as T;
}

/** Largest page size the API accepts (PageParams le=100). */
const MAX_PAGE_SIZE = 100;
/** Safety cap so a runaway total never loops forever (10 000 items). */
const MAX_PAGES = 100;

/**
 * Fetch every page of a paginated endpoint and merge the items.
 * Used for selectors that must list all records, not only the first page.
 */
export async function apiRequestAll<T>(
  path: string,
  options: RequestOptions = {}
): Promise<PaginatedResponse<T>> {
  const separator = path.includes("?") ? "&" : "?";
  const items: T[] = [];
  let page = 1;
  let last: PaginatedResponse<T>;
  do {
    last = await apiRequest<PaginatedResponse<T>>(
      `${path}${separator}page=${page}&page_size=${MAX_PAGE_SIZE}`,
      options
    );
    items.push(...last.items);
    page += 1;
  } while (page <= last.meta.total_pages && page <= MAX_PAGES);
  return { items, meta: { ...last.meta, page: 1, page_size: items.length } };
}

/**
 * Download a file from an authenticated endpoint and hand it to the browser.
 * A plain link cannot carry the bearer token, so the file is fetched as a blob.
 */
export async function apiDownload(
  path: string,
  fallbackName: string,
  options: Pick<RequestOptions, "token" | "tenantId"> = {}
): Promise<void> {
  const { token, tenantId } = options;
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(tenantId ? { "X-Tenant-ID": tenantId } : {}),
    },
    credentials: "include",
  });
  if (!response.ok) {
    const parsed = (await response.json().catch(() => null)) as ApiErrorEnvelope | null;
    throw new ApiClientError(
      response.status,
      parsed?.error?.code ?? "HTTP_ERROR",
      parsed?.error?.message ?? `Error HTTP ${response.status}`,
      parsed?.error?.correlation_id ?? ""
    );
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = match?.[1] ?? fallbackName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
