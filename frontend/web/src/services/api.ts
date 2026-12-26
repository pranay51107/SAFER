import type { ApiErrorShape } from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly requestId?: string,
    readonly details?: ApiErrorShape["details"],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function requireAccessToken(accessToken: string | undefined): string {
  if (!accessToken) {
    throw new ApiError("The authenticated session did not provide an access token.", 401);
  }
  return accessToken;
}

function friendlyError(status: number, message?: string): string {
  if (status === 401) return "Your secure session has expired. Sign in again.";
  if (status === 403) return "You do not have permission for this action.";
  if (status === 404) return "The requested information is not available.";
  if (status === 409) return "This action conflicts with a previous request.";
  if (status === 429) return "Too many attempts. Please wait and try again.";
  if (status >= 500) return "Something went wrong while preparing this information.";
  return message ?? "The request could not be completed.";
}

function validationDetails(value: unknown): ApiErrorShape["details"] {
  if (!Array.isArray(value)) return undefined;
  const details = value.flatMap((item) => {
    if (typeof item !== "object" || item === null) return [];
    const detail = item as { field?: unknown; message?: unknown };
    return typeof detail.field === "string" && typeof detail.message === "string"
      ? [{ field: detail.field, message: detail.message }]
      : [];
  });
  return details.length > 0 ? details : undefined;
}

export async function apiRequest<T>(
  path: string,
  accessToken: string | undefined,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${requireAccessToken(accessToken)}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_BASE}/api/v1${path}`, {
    ...init,
    headers,
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as ApiErrorShape | null;
    throw new ApiError(
      friendlyError(response.status, body?.message),
      response.status,
      body?.request_id ?? response.headers.get("X-Request-ID") ?? undefined,
      validationDetails(body?.details),
    );
  }
  return (await response.json()) as T;
}

export async function apiDownload(path: string, accessToken: string | undefined): Promise<Blob> {
  const token = requireAccessToken(accessToken);
  const response = await fetch(`${API_BASE}/api/v1${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as ApiErrorShape | null;
    throw new ApiError(
      friendlyError(response.status, body?.message),
      response.status,
      body?.request_id ?? response.headers.get("X-Request-ID") ?? undefined,
      validationDetails(body?.details),
    );
  }
  return response.blob();
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
