// Thin client for the FastAPI backend.
//
// The browser talks to the API at API_BASE: "/api" by default, which Next.js
// rewrites to the API server (same origin, so the session cookie just works).
// In production it can point straight at https://api.<your-domain>.
//
// Every state-changing request carries the session's CSRF token, which the API
// returns from /auth/me and from sign-in responses.

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "/api";

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null | undefined) {
  csrfToken = token ?? null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

type FastApiDetail = string | { msg?: string; loc?: (string | number)[] }[] | undefined;

function describe(detail: FastApiDetail, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    // Pydantic validation errors: "password: String should have at least 1 character"
    return detail
      .map((d) => {
        const field = d.loc?.filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg}` : (d.msg ?? "invalid value");
      })
      .join("; ");
  }
  return `request failed (HTTP ${status})`;
}

type Options = { method?: "GET" | "POST" | "DELETE"; json?: unknown; form?: FormData };

export async function api<T>(path: string, { method = "GET", json, form }: Options = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (json !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: json !== undefined ? JSON.stringify(json) : form,
    credentials: "include",
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, describe(body?.detail, response.status));
  if (body && typeof body === "object" && "csrf_token" in body) setCsrfToken(body.csrf_token);
  return body as T;
}

/** Only real web links become <a href>; anything else (javascript:, data:) is dropped. */
export function safeHref(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : undefined;
  } catch {
    return undefined;
  }
}
