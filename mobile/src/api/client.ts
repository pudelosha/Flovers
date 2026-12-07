// A tiny HTTP helper + error class to talk to your Django API.
// - Automatically prefixes requests with API_BASE
// - Optionally attaches JWT Authorization header (when opts.auth === true)
// - Handles both JSON bodies and multipart/FormData bodies correctly
// - Normalizes error handling into a typed ApiError
//
// Authorization token is read from an in-memory variable (setAuthToken),
// not from AsyncStorage on every request.

import { API_BASE_NORM } from "../config";
import i18next from "i18next";

type HttpMethod = "GET" | "HEAD" | "POST" | "PUT" | "PATCH" | "DELETE";

let inMemoryToken: string | null = null;
let authSessionId = 0;
const authSessionListeners = new Set<(sessionId: number) => void>();

/** Private in-memory resources must be cleared at every login/logout boundary. */
export function onAuthSessionChanged(listener: (sessionId: number) => void) {
  authSessionListeners.add(listener);
  return () => { authSessionListeners.delete(listener); };
}

export function setAuthToken(token: string | null) {
  // A login/logout boundary invalidates requests and refreshes from the old session.
  authSessionId += 1;
  inMemoryToken = token;
  refreshInFlight?.cancel();
  refreshInFlight = null;
  authSessionListeners.forEach(listener => {
    try { listener(authSessionId); } catch {}
  });
}

export function getAuthSessionId() {
  return authSessionId;
}

/** Exposes authentication state without exposing the bearer credential. */
export function hasAuthToken() {
  return !!inMemoryToken;
}

type TokenRefreshConfig = {
  getRefreshToken: () => Promise<string | null>;
  onAccessTokenRefreshed: (token: string, sessionId: number) => Promise<void> | void;
  onRefreshFailed: (sessionId: number) => Promise<void> | void;
};

let tokenRefreshConfig: TokenRefreshConfig | null = null;
let refreshInFlight: { sessionId: number; promise: Promise<string | null>; cancel: () => void } | null = null;

export function configureTokenRefresh(config: TokenRefreshConfig | null) {
  tokenRefreshConfig = config;
}

export class ApiError extends Error {
  status: number;
  body: any;

  constructor(status: number, body: any, message?: string) {
    super(message || `API ${status}`);
    this.status = status;
    this.body = body;
  }
}

function isJsonContent(res: Response) {
  const ct = res.headers.get("content-type") || "";
  return ct.toLowerCase().includes("application/json");
}

/**
 * Expected errors in normal app flows:
 * - 400: validation (missing fields, etc.)
 * - 401: invalid/expired auth
 * - 403: forbidden
 *
 * These should NOT spam redbox in RN dev.
 */
function isExpectedStatus(status: number) {
  return status === 400 || status === 401 || status === 403;
}

type RequestOpts = {
  auth?: boolean;
  timeoutMs?: number;
  refreshAuth?: boolean;
  notifyUnauthorized?: boolean;
  // Explicit credentials are reserved for bounded teardown after local logout.
  accessToken?: string;
  responseType?: "blob";
  maxResponseBytes?: number;
  // Legacy feed authentication uses headers, never URL query parameters.
  legacyDeviceAuth?: { secret: string; deviceKey: string };
};

function isAbortError(e: any) {
  const name = String(e?.name ?? "");
  const msg = String(e?.message ?? "").toLowerCase();
  return name === "AbortError" || msg.includes("aborted") || msg.includes("abort");
}

function safeJsonParse(raw: string) {
  try {
    return raw ? JSON.parse(raw) : raw;
  } catch {
    return raw;
  }
}

/**
 * Global unauthorized event (to auto-logout on 401).
 * Avoids circular imports between api client and AuthProvider.
 */
type UnauthorizedListener = () => void;

const unauthorizedListeners = new Set<UnauthorizedListener>();

export function onUnauthorized(cb: UnauthorizedListener) {
  unauthorizedListeners.add(cb);
  return () => unauthorizedListeners.delete(cb);
}

function emitUnauthorized() {
  unauthorizedListeners.forEach((cb) => {
    try {
      cb();
    } catch {
    }
  });
}

async function performTokenRefresh(timeoutMs: number, sessionId: number): Promise<string | null> {
  const config = tokenRefreshConfig;
  if (!config || sessionId !== authSessionId) {
    return null;
  }

  if (refreshInFlight?.sessionId === sessionId) {
    return refreshInFlight.promise;
  }

  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  let cancel!: () => void;
  const cancelled = new Promise<null>(resolve => {
    cancel = () => {
      try { controller?.abort(); } catch {}
      resolve(null);
    };
  });
  const work = (async () => {
    const refresh = await config.getRefreshToken();

    if (!refresh || sessionId !== authSessionId) {
      return null;
    }

    let timeoutId: any = null;

    const fetchPromise = fetch(`${API_BASE_NORM}/auth/token/refresh/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ refresh }),
      signal: controller?.signal as any,
    });

    const timeoutPromise = new Promise<Response>((_, reject) => {
      timeoutId = setTimeout(() => {
        try {
          controller?.abort();
        } catch {
        }

        reject(new ApiError(408, { message: "Request timed out" }, "Request timed out"));
      }, timeoutMs);
    });

    let res: Response;
    try {
      const result = await Promise.race([fetchPromise, timeoutPromise, cancelled]);
      if (!result) return null;
      res = result;
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }

    const raw = await res.text().catch(() => "");
    const bodyParsed = isJsonContent(res) ? safeJsonParse(raw) : raw;

    if (!res.ok) {
      return null;
    }

    const nextAccess =
      bodyParsed?.access ?? bodyParsed?.data?.access ?? null;

    if (!nextAccess || typeof nextAccess !== "string") {
      return null;
    }

    if (sessionId !== authSessionId) return null;
    inMemoryToken = nextAccess;
    await config.onAccessTokenRefreshed(nextAccess, sessionId);

    return sessionId === authSessionId ? nextAccess : null;
  })();
  const promise = Promise.race([work, cancelled]).catch(() => null);
  const flight = { sessionId, promise, cancel };
  refreshInFlight = flight;

  try {
    return await promise;
  } finally {
    if (refreshInFlight === flight) refreshInFlight = null;
  }
}

async function requestInternal<T>(
  path: string,
  method: HttpMethod = "GET",
  body?: any,
  opts: RequestOpts = { auth: false, timeoutMs: 15000 },
  hasRetriedAfterRefresh: boolean = false,
  sessionId: number = authSessionId
): Promise<T> {
  const assertCurrentSession = () => {
    if (opts.auth && sessionId !== authSessionId) {
      throw new ApiError(401, { code: "session_changed" }, "Authentication session changed");
    }
  };
  assertCurrentSession();
  const headers: Record<string, string> = {
    'Accept-Language': i18next.resolvedLanguage || i18next.language || 'en',
  };
  const url = `${API_BASE_NORM}${path}`;
  const requestToken = inMemoryToken;

  if (opts.legacyDeviceAuth) {
    headers["X-Flovers-Account-Secret"] = opts.legacyDeviceAuth.secret;
    headers["X-Flovers-Device-Key"] = opts.legacyDeviceAuth.deviceKey;
  }

  if (opts.accessToken) {
    headers.Authorization = `Bearer ${opts.accessToken}`;
  } else if (opts.auth && inMemoryToken) {
    headers.Authorization = `Bearer ${inMemoryToken}`;
  }

  let fetchBody: any = undefined;

  if (body instanceof FormData) {
    fetchBody = body;
  } else if (body !== undefined && body !== null) {
    headers["Content-Type"] = "application/json";
    fetchBody = JSON.stringify(body);
  }

  const timeoutMs = typeof opts.timeoutMs === "number" ? opts.timeoutMs : 15000;

  /**
   * IMPORTANT:
   * AbortController is not consistently reliable across RN environments.
   * If abort doesn't actually cancel fetch, the promise may stay pending forever.
   *
   * So we enforce a hard timeout with Promise.race() and *optionally* abort.
   */
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;

  let timeoutId: any = null;

  const fetchPromise = fetch(url, {
    method,
    headers,
    body: fetchBody,
    signal: controller?.signal as any,
  });

  const timeoutPromise = new Promise<Response>((_, reject) => {
    timeoutId = setTimeout(() => {
      try {
        controller?.abort();
      } catch {
      }

      reject(new ApiError(408, { message: "Request timed out" }, "Request timed out"));
    }, timeoutMs);
  });

  let res: Response;
  try {
    res = (await Promise.race([fetchPromise, timeoutPromise])) as Response;
  } catch (e: any) {
    if (__DEV__) {
      if (e instanceof ApiError && e.status === 408) {
        console.debug("[api] request timed out", { url, method, timeoutMs });
      } else if (isAbortError(e)) {
        console.debug("[api] request aborted", { url, method, timeoutMs });
      } else {
        console.error("[api] fetch failed", { url, method, error: e });
      }
    }
    throw e;
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }

  const raw = !res.ok || opts.responseType !== "blob" ? await res.text().catch(() => "") : "";
  assertCurrentSession();

  if (!res.ok) {
    const bodyParsed = isJsonContent(res) ? safeJsonParse(raw) : raw;

    if (res.status === 401 && opts.auth && opts.refreshAuth !== false && !hasRetriedAfterRefresh) {
      // Another request may already have refreshed this session's access token.
      const refreshedAccess = requestToken !== inMemoryToken && inMemoryToken
        ? inMemoryToken
        : await performTokenRefresh(timeoutMs, sessionId);
      assertCurrentSession();

      if (refreshedAccess) {
        return requestInternal<T>(path, method, body, opts, true, sessionId);
      }
    }

    if (res.status === 401 && opts.auth && opts.notifyUnauthorized !== false) {
      const config = tokenRefreshConfig;
      try {
        await config?.onRefreshFailed(sessionId);
      } catch {
      }
      if (sessionId === authSessionId) emitUnauthorized();
    }

    if (__DEV__) {
      const payload = { url, method, status: res.status, body: bodyParsed };

      if (isExpectedStatus(res.status)) {
        console.debug("[api] expected error", payload);
      } else {
        console.error("[api] error", payload);

        try {
          console.error("[api] error JSON", JSON.stringify(bodyParsed, null, 2));
        } catch {
        }
      }
    }

    throw new ApiError(res.status, bodyParsed, `Request failed with status ${res.status}`);
  }

  if (opts.responseType === "blob") {
    const maxBytes = opts.maxResponseBytes ?? 512_000;
    const advertisedSize = Number(res.headers.get("content-length"));
    if (Number.isFinite(advertisedSize) && advertisedSize > maxBytes) {
      try { controller?.abort(); } catch {}
      throw new ApiError(413, { code: "photo_response_too_large" }, "Photo response is too large");
    }
    let bodyTimer: ReturnType<typeof setTimeout> | undefined;
    try {
      const blob = await Promise.race([
        res.blob(),
        new Promise<Blob>((_, reject) => {
          bodyTimer = setTimeout(() => {
            try { controller?.abort(); } catch {}
            reject(new ApiError(408, { message: "Request timed out" }, "Request timed out"));
          }, timeoutMs);
        }),
      ]);
      assertCurrentSession();
      if (blob.size > maxBytes) {
        throw new ApiError(413, { code: "photo_response_too_large" }, "Photo response is too large");
      }
      // Android's native XHR Blob contains the bytes but omits its MIME type.
      // Keep the server's Content-Type so FileReader produces an image data URI.
      // slice creates a view of the same native bytes rather than copying them.
      const contentType = (res.headers.get("content-type") ?? "").split(";", 1)[0].trim().toLowerCase();
      if (!blob.type && /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/.test(contentType)) {
        return blob.slice(0, blob.size, contentType) as T;
      }
      return blob as T;
    } finally {
      if (bodyTimer) clearTimeout(bodyTimer);
    }
  }

  if (!raw) {
    return undefined as unknown as T;
  }

  if (isJsonContent(res)) {
    try {
      return JSON.parse(raw) as T;
    } catch {
      if (__DEV__) {
        console.error("[api] invalid JSON", { url, method, status: res.status, raw });
      }
      throw new ApiError(res.status, raw, "Invalid JSON response");
    }
  }

  return raw as unknown as T;
}

export async function request<T>(
  path: string,
  method: HttpMethod = "GET",
  body?: any,
  opts: RequestOpts = { auth: false, timeoutMs: 15000 }
): Promise<T> {
  return requestInternal<T>(path, method, body, opts, false);
}

/** Authenticated binary responses use the same refresh and session guards as JSON. */
export function requestBlob(path: string, opts: RequestOpts = { auth: true }): Promise<Blob> {
  return requestInternal<Blob>(path, "GET", undefined, { ...opts, responseType: "blob" });
}

/** Use the logged-out session's snapshot; never refresh or consult a later login. */
export function requestWithAccessToken<T>(
  path: string,
  method: HttpMethod,
  body: unknown,
  accessToken: string,
  timeoutMs: number
): Promise<T> {
  return requestInternal<T>(path, method, body, {
    auth: false, accessToken, timeoutMs, refreshAuth: false, notifyUnauthorized: false,
  });
}
