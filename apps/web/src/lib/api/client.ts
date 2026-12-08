
import { fileNameFromDisposition } from "@/lib/reportExport";
import { loginPathFor, readPortalHint } from "@/lib/platformPortal";
import { gatewayMessage } from "./gateway";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

const CSRF_ENDPOINT = "/api/auth/csrf";

/** Absolute URL of an API path, for <img src> of authenticated images. */
export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}
const REFRESH_ENDPOINT = "/api/auth/refresh";

type ApiOptions = Omit<RequestInit, "body"> & {
  body?: unknown;
};

let csrfToken: string | null = null;
let redirectingToLogin = false;
let refreshPromise: Promise<boolean> | null = null;

export function clearCsrfToken(): void {
  csrfToken = null;
}

async function getCsrfToken(): Promise<string> {
  if (csrfToken) {
    return csrfToken;
  }

  const response = await fetch(`${API_BASE_URL}${CSRF_ENDPOINT}`, {
    method: "GET",
    credentials: "include",
    cache: "no-store",
    headers: {
      Accept: "application/json",
    },
  });

  if (!response.ok) {
    throw new Error("Unable to initialize CSRF protection.");
  }

  const data = (await response.json()) as {
    csrf_token: string;
  };

  csrfToken = data.csrf_token;
  return csrfToken;
}

const CSRF_REFUSAL = "CSRF token missing or invalid.";

/** Sends once; if the API refuses only because the cached CSRF token no
 * longer matches the cookie (another tab or app on the same host issued a
 * new one), fetches a fresh token and sends once more. Any other 403 is
 * returned unchanged. */
async function sendRequest(
  endpoint: string,
  options: ApiOptions = {},
): Promise<Response> {
  const response = await sendOnce(endpoint, options);
  if (response.status !== 403 || !["POST", "PUT", "PATCH", "DELETE"].includes((options.method || "GET").toUpperCase())) {
    return response;
  }
  const detail = await response.clone().json().then((b: { detail?: unknown }) => b?.detail, () => null);
  if (detail !== CSRF_REFUSAL) return response;
  clearCsrfToken();
  return sendOnce(endpoint, options);
}

async function sendOnce(
  endpoint: string,
  options: ApiOptions = {},
): Promise<Response> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers);

  headers.set("Accept", "application/json");

  // A FormData body (file upload) is sent as multipart; the browser sets
  // its Content-Type with the boundary. Anything else is sent as JSON.
  const isForm =
    typeof FormData !== "undefined" && options.body instanceof FormData;

  if (options.body !== undefined && !isForm) {
    headers.set("Content-Type", "application/json");
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const token = await getCsrfToken();
    headers.set("X-CSRF-Token", token);
  }

  return fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    method,
    headers,
    credentials: "include",
    body:
      options.body === undefined
        ? undefined
        : isForm
          ? (options.body as FormData)
          : JSON.stringify(options.body),
    cache: "no-store",
  });
}

async function getErrorMessage(response: Response): Promise<string> {
  const fallback = gatewayMessage(response.status) ?? `Request failed (${response.status})`;

  try {
    const data: unknown = await response.json();

    if (!data || typeof data !== "object") {
      return typeof data === "string" ? data : fallback;
    }

    const body = data as {
      detail?: unknown;
      message?: unknown;
    };

    const detail = body.detail;

    if (typeof detail === "string") return detail;
    if (typeof body.message === "string") return body.message;

    if (Array.isArray(detail)) {
      const messages = detail.map((item) => {
        if (!item || typeof item !== "object") return "";

        const error = item as {
          loc?: unknown[];
          msg?: string;
        };

        const field = error.loc
          ?.filter((part) => part !== "body")
          .map((part) => String(part).replaceAll("_", " "))
          .join(" → ");

        const label = field
          ? field.replace(/\b\w/g, (letter) => letter.toUpperCase())
          : "Input";

        return error.msg ? `${label}: ${error.msg}` : "";
      }).filter(Boolean);

      if (messages.length) return messages.join(" ");
    }

    return fallback;
  } catch {
    return fallback;
  }
}

/**
 * Prevent multiple simultaneous requests from refreshing
 * the session independently.
 */
async function refreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const response = await sendRequest(REFRESH_ENDPOINT, {
          method: "POST",
        });

        return response.ok;
      } catch {
        return false;
      } finally {
        refreshPromise = null;
      }
    })();
  }

  return refreshPromise;
}

/**
 * Redirect to login only when the user is not already there.
 * This prevents a full-page login refresh loop.
 */
function redirectToLogin(target = "/login"): void {
  if (typeof window === "undefined") {
    return;
  }

  if (window.location.pathname === target) {
    return;
  }

  if (redirectingToLogin) {
    return;
  }

  redirectingToLogin = true;
  window.location.replace(target);
}

/** Platform (SUPER_ADMIN) requests: their own session, never refreshed. */
const PLATFORM_PREFIX = "/api/platform/";
const PLATFORM_LOGIN = "/api/platform/auth/login";

export async function apiRequest<T>(
  endpoint: string,
  options: ApiOptions = {},
): Promise<T> {
  let response = await sendRequest(endpoint, options);

  const excludedRefreshRoutes = [
    "/api/auth/login",
    "/api/auth/refresh",
    "/api/auth/csrf",
  ];

  // A platform session is not refreshed: on 401 the person signs in again
  // on the platform sign-in page.
  if (endpoint.startsWith(PLATFORM_PREFIX)) {
    if (response.status === 401 && endpoint !== PLATFORM_LOGIN && endpoint !== "/api/platform/auth/me") {
      // Back to the page this browser signed in on (platform or organisation).
      redirectToLogin(loginPathFor(readPortalHint()));
    }
  }

  const shouldRefresh =
    response.status === 401 &&
    !endpoint.startsWith(PLATFORM_PREFIX) &&
    !excludedRefreshRoutes.includes(endpoint);

  if (shouldRefresh) {
    const refreshed = await refreshSession();

    if (refreshed) {
      // Retry the original request after successful refresh.
      response = await sendRequest(endpoint, options);
    }

    if (!refreshed || response.status === 401) {
      clearCsrfToken();
      redirectToLogin();
    }
  }

  if (!response.ok) {
    // The HTTP status rides along so pages can tell "not permitted" (403)
    // from a failure; the message is unchanged.
    const error = new Error(await getErrorMessage(response)) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

/**
 * POSTs and returns the response as a file (report exports), with the same
 * CSRF and session-refresh handling as apiRequest.
 */
export async function apiDownload(
  endpoint: string,
  body?: unknown,
): Promise<{ blob: Blob; filename: string | null }> {
  // With a body: a POST (report exports). Without: a GET (attachments).
  const options: ApiOptions =
    body === undefined ? { method: "GET" } : { method: "POST", body };
  let response = await sendRequest(endpoint, options);

  if (response.status === 401) {
    const refreshed = await refreshSession();

    if (refreshed) {
      response = await sendRequest(endpoint, options);
    }

    if (!refreshed || response.status === 401) {
      clearCsrfToken();
      redirectToLogin();
    }
  }

  if (!response.ok) {
    throw new Error(await getErrorMessage(response));
  }

  return {
    blob: await response.blob(),
    filename: fileNameFromDisposition(
      response.headers.get("Content-Disposition"),
    ),
  };
}

/** POSTs and reads the answer as server-sent events, calling `onEvent` for
 * each one as it arrives. Errors before the stream starts (validation,
 * rate limits, an expired session) throw like any request. */
export async function apiStream(
  endpoint: string,
  body: unknown,
  onEvent: (event: string, data: unknown) => void,
): Promise<void> {
  const { parseSse } = await import("@/lib/sse");
  const token = await getCsrfToken();
  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    method: "POST",
    credentials: "include",
    cache: "no-store",
    headers: { Accept: "text/event-stream", "Content-Type": "application/json", "X-CSRF-Token": token },
    body: JSON.stringify(body),
  });
  if (!response.ok || !response.body) {
    const error = new Error(await getErrorMessage(response)) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, rest } = parseSse(buffer);
    buffer = rest;
    events.forEach((e) => onEvent(e.event, e.data));
  }
  const { events } = parseSse(buffer + "\n\n");
  events.forEach((e) => onEvent(e.event, e.data));
}

export const api = {
  get: <T>(endpoint: string) =>
    apiRequest<T>(endpoint),

  post: <T>(endpoint: string, body?: unknown) =>
    apiRequest<T>(endpoint, {
      method: "POST",
      body,
    }),

  upload: <T>(endpoint: string, form: FormData) =>
    apiRequest<T>(endpoint, {
      method: "POST",
      body: form,
    }),

  put: <T>(endpoint: string, body: unknown) =>
    apiRequest<T>(endpoint, {
      method: "PUT",
      body,
    }),

  patch: <T>(endpoint: string, body: unknown) =>
    apiRequest<T>(endpoint, {
      method: "PATCH",
      body,
    }),

  delete: <T>(endpoint: string) =>
    apiRequest<T>(endpoint, {
      method: "DELETE",
    }),
};
