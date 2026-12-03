import type { ApiErrorEnvelope } from "@/lib/types";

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
