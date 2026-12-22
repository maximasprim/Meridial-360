"use client";

/**
 * Thin API client for the FastAPI backend built in apps/api.
 *
 * Access tokens are held in memory + localStorage (short-lived, 15 min per
 * apps/api/app/core/config.py); refresh tokens are localStorage-only and
 * used to silently mint a new access token on a 401. This mirrors exactly
 * the token contract apps/api/app/modules/identity already implements -
 * nothing here is invented, it's a client for a real, tested backend.
 */

export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const ACCESS_KEY = "farm.access_token";
const REFRESH_KEY = "farm.refresh_token";

import { getWorkspaceSession } from "@/lib/impersonation";

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  // A superadmin's workspace session (lib/impersonation.ts) takes precedence over - and never touches - the stored login.
  const workspace = getWorkspaceSession();
  if (workspace) return workspace.token;
  return localStorage.getItem(ACCESS_KEY);
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(REFRESH_KEY);
}

export function setTokens(access: string, refresh: string) {
  localStorage.setItem(ACCESS_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
}

/** Why the user landed on the login page (read once by /login): "idle:60" or "expired". */
export const SIGNOUT_REASON_KEY = "farm.signout_reason";

export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(ME_CACHE_KEY);   // the cached profile must not outlive the session
  localStorage.removeItem("farm.advisor_available");   // lib/advisor-availability.ts: last known "is the AI on" answer
  localStorage.removeItem("farm.last_activity");     // inactivity clock (lib/use-idle-logout.ts): a new login starts fresh
  localStorage.removeItem("farm.last_keepalive");
}

// The last successful "who am I" answer, kept so the app can open with no signal (see useMe).
const ME_CACHE_KEY = "farm.me_cache";

export function readCachedMe<T>(): T | null {
  if (typeof window === "undefined") return null;
  if (getWorkspaceSession()) return null;   // the cached profile belongs to the real login, not a workspace session
  try {
    const raw = localStorage.getItem(ME_CACHE_KEY);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function writeCachedMe(me: unknown): void {
  if (getWorkspaceSession()) return;        // never overwrite the real login's cached profile
  try {
    localStorage.setItem(ME_CACHE_KEY, JSON.stringify(me));
  } catch {
    /* storage full or blocked: offline start-up is a convenience, never required */
  }
}

/** True when the request never reached the server (offline, DNS, timeout) - as opposed to the server
 * answering with an error status, which is an ApiError. A lost connection is not a lost session. */
export function isNetworkFailure(e: unknown): boolean {
  return e instanceof TypeError;
}

import { fetchAllPages, formatErrorDetail, type FetchAllOptions } from "@/lib/api-utils";
import { scopeBody, scopePath } from "@/lib/cycle-scope";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// The backend ROTATES refresh tokens: using one revokes it. If several requests
// hit an expired access token at the same moment (a dashboard fires many in
// parallel) and each refreshed on its own, the first would win and the rest
// would be rejected - and their failure cleared the tokens, logging the user
// out mid-session. So all concurrent refreshes share one in-flight request.
let refreshInFlight: Promise<string | null> | null = null;

function refreshAccessToken(): Promise<string | null> {
  if (!refreshInFlight) {
    refreshInFlight = performRefresh().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

/** Called after a 401. If a different access token is now stored, another
 * request already refreshed while this one was in flight - just use that one
 * instead of rotating the refresh token again. */
async function tokenAfter401(tokenUsed: string | null): Promise<string | null> {
  const current = getAccessToken();
  if (current && current !== tokenUsed) return current;
  return refreshAccessToken();
}

async function performRefresh(): Promise<string | null> {
  if (getWorkspaceSession()) return null;   // a workspace session has no refresh token; it simply ends when it expires
  const refresh_token = getRefreshToken();
  if (!refresh_token) return null;
  const resp = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token }),
  });
  if (!resp.ok) {
    if (resp.status === 401) { try { sessionStorage.setItem(SIGNOUT_REASON_KEY, "expired"); } catch { /* ignore */ } }
    clearTokens();
    return null;
  }
  const data = await resp.json();
  setTokens(data.access_token, data.refresh_token);
  return data.access_token as string;
}

/** Renews the login while the user is active (used by the inactivity timer). Failures are ignored here. */
export async function keepSessionAlive(): Promise<void> {
  try { await refreshAccessToken(); } catch { /* offline etc: the next real request retries */ }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & { auth?: boolean; cycleScope?: boolean } = {},
): Promise<T> {
  const { auth = true, cycleScope = true, headers, ...opts } = options;
  // Production-cycle filter (see lib/cycle-scope.ts): lists/reports are narrowed to the cycle chosen in the
  // header and new records are stamped with it. `cycleScope: false` opts a call out (e.g. the cycles page itself).
  const rest = cycleScope ? { ...opts, body: scopeBody(path, opts.method, opts.body) } : opts;
  if (cycleScope) path = scopePath(path, opts.method);
  const doFetch = async (token: string | null) => {
    const finalHeaders: Record<string, string> = {
      "Content-Type": "application/json",
      ...(headers as Record<string, string> | undefined),
    };
    // Multipart uploads: the browser must generate the Content-Type (with its
    // boundary) itself - forcing application/json would break the request.
    if (typeof FormData !== "undefined" && rest.body instanceof FormData) delete finalHeaders["Content-Type"];
    if (auth && token) finalHeaders.Authorization = `Bearer ${token}`;
    return fetch(`${API_BASE}${path}`, { ...rest, headers: finalHeaders });
  };

  const tokenUsed = getAccessToken();
  let resp = await doFetch(tokenUsed);

  if (resp.status === 401 && auth) {
    const newToken = await tokenAfter401(tokenUsed);
    if (newToken) {
      resp = await doFetch(newToken);
    }
  }

  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail ?? JSON.stringify(body);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, formatErrorDetail(detail));
  }

  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

/** fetch-compatible upload that reports how much of the body has been sent (0..1). Resolves to a Response so the
 * caller's existing 401 / error / JSON handling is reused unchanged. */
function xhrUpload(
  url: string, method: string, headers: Record<string, string>, body: FormData, onProgress: (f: number) => void,
): Promise<Response> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url);
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable && e.total > 0) onProgress(e.loaded / e.total); };
    xhr.upload.onload = () => onProgress(1);
    xhr.onload = () => resolve(new Response(xhr.responseText, { status: xhr.status, statusText: xhr.statusText }));
    xhr.onerror = () => reject(new TypeError("Network request failed"));
    xhr.onabort = () => reject(new TypeError("Upload cancelled"));
    xhr.send(body);
  });
}

/** For multipart/form-data endpoints (bulk import) - apiFetch always sets
 * Content-Type: application/json, which would break a file upload; this
 * intentionally omits that header so fetch sets the correct multipart
 * boundary itself. */
export async function apiUpload<T>(
  path: string,
  formData: FormData,
  options: { method?: string; onProgress?: (fractionUploaded: number) => void } = {},
): Promise<T> {
  const doFetch = async (token: string | null) => {
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    // Only when a caller asks for progress do we use XMLHttpRequest (fetch cannot report upload progress);
    // every other caller keeps the exact fetch path it always had.
    if (options.onProgress) {
      return xhrUpload(`${API_BASE}${path}`, options.method ?? "POST", headers, formData, options.onProgress);
    }
    return fetch(`${API_BASE}${path}`, { method: options.method ?? "POST", headers, body: formData });
  };

  const tokenUsed = getAccessToken();
  let resp = await doFetch(tokenUsed);
  if (resp.status === 401) {
    const newToken = await tokenAfter401(tokenUsed);
    if (newToken) resp = await doFetch(newToken);
  }
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail ?? JSON.stringify(body);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, formatErrorDetail(detail));
  }
  return resp.json() as Promise<T>;
}

/** For binary responses (invoice/report PDFs, animal QR SVGs) - triggers a
 * browser download rather than trying to parse the response as JSON. */
export async function apiDownload(path: string, filename: string): Promise<void> {
  path = scopePath(path, "GET");        // exports follow the selected production cycle too
  const doFetch = (token: string | null) =>
    fetch(`${API_BASE}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : undefined });

  // Same silent refresh as apiFetch - downloads used to simply fail once the
  // 15-minute access token had expired.
  const tokenUsed = getAccessToken();
  let resp = await doFetch(tokenUsed);
  if (resp.status === 401) {
    const newToken = await tokenAfter401(tokenUsed);
    if (newToken) resp = await doFetch(newToken);
  }
  if (!resp.ok) {
    let detail: unknown = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, formatErrorDetail(detail));
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** GET a binary resource (e.g. an animal photo) as a Blob, with the same silent token refresh as apiFetch.
 * Resolves to null on 404 so callers can show an empty state instead of an error. */
export async function apiBlob(path: string): Promise<Blob | null> {
  const doFetch = (token: string | null) =>
    fetch(`${API_BASE}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : undefined });
  const tokenUsed = getAccessToken();
  let resp = await doFetch(tokenUsed);
  if (resp.status === 401) {
    const newToken = await tokenAfter401(tokenUsed);
    if (newToken) resp = await doFetch(newToken);
  }
  if (resp.status === 404) return null;
  if (!resp.ok) throw new ApiError(resp.status, resp.statusText);
  return resp.blob();
}

/** GET a list endpoint that paginates, returning every row (see api-utils.fetchAllPages). */
export function apiFetchAll<T>(path: string, options?: FetchAllOptions): Promise<T[]> {
  return fetchAllPages<T>(path, (url) => apiFetch<T[]>(url), options);
}
