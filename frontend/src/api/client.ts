import type { ApiErrorResponse, ApiSuccessResponse } from "../types/api";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly requestId: string;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function onUnauthorizedSession(
  listener: UnauthorizedListener,
): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

type MutationListener = () => void;
const mutationListeners = new Set<MutationListener>();

export function onDataMutation(listener: MutationListener): () => void {
  mutationListeners.add(listener);
  return () => {
    mutationListeners.delete(listener);
  };
}

const getCache = new Map<string, { expiresAt: number; payload: unknown }>();
const CACHE_TTL_MS = 10_000;

export function invalidateApiCache(prefix?: string): void {
  if (!prefix) {
    getCache.clear();
  } else {
    for (const key of getCache.keys()) {
      if (key.startsWith(prefix)) {
        getCache.delete(key);
      }
    }
  }
  for (const fn of mutationListeners) {
    fn();
  }
}

function getCsrfTokenFromCookie(): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const cookies = document.cookie ? document.cookie.split(";") : [];
  for (const raw of cookies) {
    const idx = raw.indexOf("=");
    if (idx === -1) continue;
    const key = raw.slice(0, idx).trim();
    if (key === "medsupply_csrf_token") {
      return decodeURIComponent(raw.slice(idx + 1).trim());
    }
  }
  return null;
}

export function generateIdempotencyKey(prefix: string): string {
  const rand =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID().slice(0, 12)
      : `${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
  return `${prefix}-${rand}`;
}

async function ensureCsrfToken(): Promise<string> {
  const existing = getCsrfTokenFromCookie();
  if (existing) {
    return existing;
  }
  const resp = await fetch("/api/v1/auth/csrf", {
    method: "GET",
    credentials: "include",
  });
  if (!resp.ok) {
    return "";
  }
  const body = (await resp.json()) as ApiSuccessResponse<{
    csrf_token: string;
  }>;
  return body.data.csrf_token;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  idempotencyKey?: string;
  skipUnauthorizedBroadcast?: boolean;
  signal?: AbortSignal;
  useCache?: boolean;
}

export async function apiRequest<T>(
  path: string,
  opts: RequestOptions = {},
): Promise<ApiSuccessResponse<T>> {
  const method = opts.method ?? "GET";

  if (method === "GET" && opts.useCache) {
    const hit = getCache.get(path);
    if (hit && hit.expiresAt > Date.now()) {
      return hit.payload as ApiSuccessResponse<T>;
    }
  }

  const headers: Record<string, string> = {};

  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  if (method !== "GET" && path !== "/api/v1/auth/login") {
    const csrf = await ensureCsrfToken();
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
  }

  if (opts.idempotencyKey) {
    headers["Idempotency-Key"] = opts.idempotencyKey;
  }

  let resp: Response;
  try {
    resp = await fetch(path, {
      method,
      credentials: "include",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(
      0,
      "NETWORK_OFFLINE",
      "Unable to reach the MedSupply API service. Check network connectivity.",
      "OFFLINE",
    );
  }

  if (
    resp.status === 401 &&
    !opts.skipUnauthorizedBroadcast &&
    path !== "/api/v1/auth/login"
  ) {
    for (const fn of unauthorizedListeners) {
      fn();
    }
  }

  let parsed: ApiSuccessResponse<T> | ApiErrorResponse;
  try {
    parsed = (await resp.json()) as ApiSuccessResponse<T> | ApiErrorResponse;
  } catch {
    throw new ApiClientError(
      resp.status,
      "NETWORK_PARSE_ERROR",
      `HTTP ${resp.status}`,
      "UNKNOWN",
    );
  }

  if (!resp.ok || !parsed.success) {
    const err = parsed as ApiErrorResponse;
    throw new ApiClientError(
      resp.status,
      err.error?.code ?? "HTTP_ERROR",
      err.error?.message ?? `Request failed (${resp.status})`,
      err.meta?.request_id ?? err.request_id ?? "UNKNOWN",
    );
  }

  if (method === "GET" && opts.useCache) {
    getCache.set(path, {
      expiresAt: Date.now() + CACHE_TTL_MS,
      payload: parsed,
    });
  } else if (method !== "GET") {
    invalidateApiCache();
  }

  return parsed;
}
