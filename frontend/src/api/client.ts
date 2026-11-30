const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api';

// ---------------------------------------------------------------------------
// In-memory access token (never persisted to localStorage/cookies)
// ---------------------------------------------------------------------------
let _accessToken: string | null = null;

export function getAccessToken(): string | null {
  return _accessToken;
}

export function setAccessToken(token: string): void {
  _accessToken = token;
  _refreshFailed = false;
  _sessionExpired = false;
}

export function clearAccessToken(): void {
  _accessToken = null;
}

// ---------------------------------------------------------------------------
// API error class
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  status: number;
  data: unknown;
  response: Response | undefined;

  constructor(status: number, message: string, data?: unknown, response?: Response) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
    this.response = response;
  }
}

// ---------------------------------------------------------------------------
// Token refresh state
// ---------------------------------------------------------------------------

let _refreshPromise: Promise<boolean> | null = null;
let _refreshFailed = false;
let _sessionExpired = false;
let _onSessionExpired: (() => void) | null = null;

/**
 * Register a callback that fires once when the session expires and cannot be
 * refreshed.  The callback should clear query cache and redirect to /login.
 */
export function setOnSessionExpired(cb: () => void) {
  _onSessionExpired = cb;
}

// ---------------------------------------------------------------------------
// CSRF: the backend's auth endpoints use Django's csrf_protect. The token lives
// in the `csrftoken` cookie (set by GET /auth/csrf) and must be echoed back in
// the X-CSRFToken header on every unsafe request.
// ---------------------------------------------------------------------------

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
let _csrfPromise: Promise<string | null> | null = null;

function readCsrfCookie(): string | null {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

async function getCsrfToken(): Promise<string | null> {
  const existing = readCsrfCookie();
  if (existing) return existing;
  if (!_csrfPromise) {
    _csrfPromise = fetch(`${BASE_URL}/auth/csrf`, { credentials: 'include' })
      .then(() => readCsrfCookie())
      .catch(() => null)
      .finally(() => {
        _csrfPromise = null;
      });
  }
  return _csrfPromise;
}

async function withCsrf(method: string | undefined, headers: Record<string, string>): Promise<void> {
  if (!UNSAFE_METHODS.has((method || 'GET').toUpperCase())) return;
  const token = await getCsrfToken();
  if (token) headers['X-CSRFToken'] = token;
}

async function postRefresh(): Promise<Response> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  await withCsrf('POST', headers);
  return fetch(`${BASE_URL}/auth/refresh`, {
    method: 'POST',
    headers,
    credentials: 'include', // send the httpOnly refresh cookie
    body: JSON.stringify({}), // empty body — backend requires valid JSON when Content-Type is set
  });
}

/**
 * Refresh the session using the httpOnly refresh cookie.
 *
 * This is the single shared refresh path — the auth store's silent re-auth on
 * app load and every 401 interceptor all funnel through it. Concurrent callers
 * (StrictMode double-mount, `initAuth` racing an in-flight API retry, multiple
 * components hitting 401 together) share one in-flight promise so only a single
 * request is sent.
 *
 * Refresh tokens are rotated server-side. If a simultaneous request already
 * rotated the token, the backend answers 409 and the browser cookie now holds
 * the fresh token — so we retry once (twice max) with the updated cookie.
 */
export function refreshSession(): Promise<boolean> {
  if (_refreshPromise) return _refreshPromise;

  _refreshPromise = doRefresh().finally(() => {
    _refreshPromise = null;
  });
  return _refreshPromise;
}

async function doRefresh(): Promise<boolean> {
  try {
    let res = await postRefresh();

    let retries = 0;
    while (res.status === 409 && retries < 2) {
      retries += 1;
      res = await postRefresh();
    }

    if (!res.ok) return false;

    const data = await res.json();
    if (data.accessToken) {
      _accessToken = data.accessToken;
      _refreshFailed = false;
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// Core request function with automatic 401 retry
// ---------------------------------------------------------------------------

export async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${BASE_URL}${path}`;

  const headers: Record<string, string> = {
    ...((options.headers as Record<string, string>) || {}),
  };

  // Multipart (FormData) requests get their own Content-Type + boundary from fetch.
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  if (_accessToken) {
    headers['Authorization'] = `Bearer ${_accessToken}`;
  }

  await withCsrf(options.method, headers);

  // Always include credentials so the refresh cookie is sent on /refresh
  const res = await fetch(url, { ...options, headers, credentials: 'include' });

  // --- 401 interceptor: attempt a single token refresh and retry ---
  if (res.status === 401 && !path.includes('/auth/refresh') && !path.includes('/auth/login')) {
    // If a refresh already failed in this session, don't try again
    if (_refreshFailed) {
      _accessToken = null;
      _fireSessionExpired();
      throw new ApiError(401, 'Session expired. Please log in again.');
    }

    // Deduplicate concurrent refresh attempts (single shared in-flight promise)
    const refreshed = await refreshSession();

    if (refreshed) {
      // Retry the original request with the new access token
      headers['Authorization'] = `Bearer ${_accessToken}`;
      const retryRes = await fetch(url, { ...options, headers, credentials: 'include' });
      return handleResponse<T>(retryRes);
    }

    // Refresh failed — lock out further attempts and notify the app
    _refreshFailed = true;
    _accessToken = null;
    _fireSessionExpired();
    throw new ApiError(401, 'Session expired. Please log in again.');
  }

  return handleResponse<T>(res);
}

export interface BlobResult {
  blob: Blob;
  filename: string;
  contentType: string;
}

/**
 * Fetch a binary resource (e.g. a protected file download) as a Blob.
 * Shares the auth token and the automatic 401-refresh-and-retry path.
 * The caller owns the returned object URL.
 */
export async function requestBlob(
  path: string,
  options: RequestInit = {},
  disposition: 'inline' | 'attachment' = 'attachment'
): Promise<BlobResult> {
  const sep = path.includes('?') ? '&' : '?';
  const url = `${BASE_URL}${path}${sep}disposition=${disposition}`;
  const headers: Record<string, string> = {
    ...((options.headers as Record<string, string>) || {}),
  };

  if (_accessToken) {
    headers['Authorization'] = `Bearer ${_accessToken}`;
  }

  const res = await fetch(url, { ...options, headers, credentials: 'include' });

  if (res.status === 401 && !path.includes('/auth/refresh') && !path.includes('/auth/login')) {
    if (_refreshFailed) {
      _accessToken = null;
      _fireSessionExpired();
      throw new ApiError(401, 'Session expired. Please log in again.');
    }
    const refreshed = await refreshSession();
    if (refreshed) {
      headers['Authorization'] = `Bearer ${_accessToken}`;
      const retryRes = await fetch(url, { ...options, headers, credentials: 'include' });
      return handleBlobResponse(retryRes);
    }
    _refreshFailed = true;
    _accessToken = null;
    _fireSessionExpired();
    throw new ApiError(401, 'Session expired. Please log in again.');
  }

  return handleBlobResponse(res);
}

async function handleBlobResponse(res: Response): Promise<BlobResult> {
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      message = String(
        (data && typeof data === 'object' && 'detail' in data && (data as Record<string, unknown>).detail) ||
        (data && typeof data === 'object' && 'message' in data && (data as Record<string, unknown>).message) ||
        message
      );
    } catch {
      // non-JSON error body — keep the generic message
    }
    throw new ApiError(res.status, message);
  }
  const blob = await res.blob();
  const dispositionHeader = res.headers.get('Content-Disposition') || '';
  let filename = 'download';
  const utf8Match = dispositionHeader.match(/filename\*=UTF-8''([^;]+)/i);
  const asciiMatch = dispositionHeader.match(/filename="([^"]+)"/i);
  if (utf8Match) {
    try { filename = decodeURIComponent(utf8Match[1]); } catch { filename = utf8Match[1]; }
  } else if (asciiMatch) {
    filename = asciiMatch[1];
  }
  return {
    blob,
    filename,
    contentType: res.headers.get('Content-Type') || blob.type || 'application/octet-stream',
  };
}

function _fireSessionExpired() {
  if (!_sessionExpired) {
    _sessionExpired = true;
    _onSessionExpired?.();
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  const body = await res.text();
  let data: unknown;
  try {
    data = JSON.parse(body);
  } catch {
    data = body;
  }

  if (!res.ok) {
    const message = String(
      (data && typeof data === 'object' && 'detail' in data && (data as Record<string, unknown>).detail) ||
      (data && typeof data === 'object' && 'message' in data && (data as Record<string, unknown>).message) ||
      `Request failed (${res.status})`
    );
    throw new ApiError(res.status, message, data, res);
  }

  return data as T;
}
