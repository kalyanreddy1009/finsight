import { clearLoaderCache } from "../hooks/loaderCache";
import type { ApiEnvelope, ApiMeta, SessionData } from "./types";

// A successful write under any other path is a save, and every save clears the loader cache.
const NOT_A_SAVE_PREFIXES: readonly string[] = ["/auth/", "/ai/"];

// Paths passed to request() are relative to /api/v1, e.g. "/dashboard/summary".
const API_BASE = "/api/v1";
// Only these auth routes skip the 401 refresh retry. Logout needs a valid session, so it may refresh once.
const NO_REFRESH_PATHS: readonly string[] = ["/auth/login", "/auth/setup", "/auth/refresh"];
const UNAUTHORIZED = 401;
const FORBIDDEN = 403;
const REFRESH_RACE_RETRY_MS = 300;
const CSRF_HEADERS = { "X-Requested-With": "finsight" } as const;
const NETWORK_MESSAGE = "FinSight cannot be reached. Check your connection and try again.";
const GENERIC_MESSAGE = "Something went wrong. Try again.";
// A file response must not be JSON or HTML: those mean the server sent an error page or envelope.
const NOT_A_FILE_TYPES: readonly string[] = ["application/json", "text/html"];
const FILENAME_PARAM = /filename=([^;]*)/i;
const SAFE_FILENAME = /^[A-Za-z0-9._-]+$/;

export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestOptions {
  body?: unknown;
  headers?: Record<string, string>;
  idempotent?: boolean;
  // Caller-supplied key so a user retry of the same action reuses it. Implies idempotent.
  idempotencyKey?: string;
}

export interface ApiResult<T> {
  data: T;
  meta: ApiMeta;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly meta: ApiMeta;

  constructor(status: number, code: string, message: string, meta: ApiMeta = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.meta = meta;
  }
}

// The access token lives in memory only. Never persist it or put it in a URL.
let accessToken: string | null = null;
const signedOutListeners = new Set<() => void>();
let inFlightRefresh: Promise<void> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function onSignedOut(listener: () => void): () => void {
  signedOutListeners.add(listener);
  return () => {
    signedOutListeners.delete(listener);
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function skipsRefreshRetry(path: string): boolean {
  return NO_REFRESH_PATHS.includes(path);
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    // A body that is not JSON is reported by the caller as an unexpected response.
    return null;
  }
}

function errorFromBody(status: number, body: unknown, ok: boolean): ApiError {
  const detail = isRecord(body) && isRecord(body.error) ? body.error : null;
  const meta = isRecord(body) && isRecord(body.meta) ? body.meta : null;
  if (detail !== null && typeof detail.code === "string" && typeof detail.message === "string") {
    return new ApiError(status, detail.code, detail.message, meta);
  }
  return ok
    ? new ApiError(status, "INVALID_RESPONSE", GENERIC_MESSAGE)
    : new ApiError(status, "HTTP_ERROR", GENERIC_MESSAGE);
}

async function parseEnvelope<T>(response: Response): Promise<ApiResult<T>> {
  const body = await readJson(response);
  if (response.ok && isRecord(body) && body.error === null && "data" in body) {
    const envelope = body as unknown as ApiEnvelope<T>;
    return { data: envelope.data as T, meta: envelope.meta };
  }
  throw errorFromBody(response.status, body, response.ok);
}

async function send(
  method: HttpMethod,
  path: string,
  options: RequestOptions,
  token: string | null,
  idempotencyKey: string | null,
): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  const init: RequestInit = { method, credentials: "include", headers };
  if (options.body instanceof FormData) {
    // The browser sets the multipart Content-Type with its boundary, so no header is set here.
    init.body = options.body;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  if (token !== null) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (idempotencyKey !== null) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  try {
    return await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", NETWORK_MESSAGE);
  }
}

async function refreshOnce(): Promise<void> {
  const response = await send("POST", "/auth/refresh", { headers: { ...CSRF_HEADERS } }, null, null);
  const { data } = await parseEnvelope<SessionData>(response);
  accessToken = data.access_token;
}

// A refresh that raced with another tab fails with 401. Retry exactly once before signing out.
async function refreshWithRaceRetry(): Promise<void> {
  try {
    await refreshOnce();
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== UNAUTHORIZED) {
      throw error;
    }
    await new Promise<void>((resolve) => {
      setTimeout(resolve, REFRESH_RACE_RETRY_MS);
    });
    await refreshOnce();
  }
}

async function performRefresh(): Promise<void> {
  try {
    await refreshWithRaceRetry();
  } catch (error) {
    // Only a rejected session ends it. Network and server errors leave the session as it is.
    if (error instanceof ApiError && (error.status === UNAUTHORIZED || error.status === FORBIDDEN)) {
      accessToken = null;
      signedOutListeners.forEach((listener) => listener());
    }
    throw error;
  }
}

// Concurrent callers share one refresh. Refresh tokens rotate, so a second refresh would fail.
export function refreshSession(): Promise<void> {
  if (inFlightRefresh === null) {
    inFlightRefresh = performRefresh().finally(() => {
      inFlightRefresh = null;
    });
  }
  return inFlightRefresh;
}

// Sends one request. On a 401 it refreshes once (shared with other callers) and retries once.
// Returns the final response, whatever its status.
async function sendWithRefresh(method: HttpMethod, path: string, options: RequestOptions): Promise<Response> {
  const idempotencyKey =
    options.idempotencyKey ?? (options.idempotent === true ? crypto.randomUUID() : null);
  const sentWith = accessToken;
  const response = await send(method, path, options, sentWith, idempotencyKey);
  if (response.status !== UNAUTHORIZED || skipsRefreshRetry(path)) {
    return response;
  }

  const unauthorized = errorFromBody(response.status, await readJson(response), false);
  if (accessToken === sentWith) {
    try {
      await refreshSession();
    } catch {
      // The session is gone and sign-out listeners were notified. Report the original 401.
      throw unauthorized;
    }
  }
  return send(method, path, options, accessToken, idempotencyKey);
}

export async function request<T>(
  method: HttpMethod,
  path: string,
  options: RequestOptions = {},
): Promise<ApiResult<T>> {
  const response = await sendWithRefresh(method, path, options);
  return afterSave(method, path, await parseEnvelope<T>(response));
}

export interface DownloadedFile {
  blob: Blob;
  // Null when the response names no file, or names one with characters outside SAFE_FILENAME.
  filename: string | null;
}

// Reads the name from a Content-Disposition header. Only plain names are accepted, so nothing with a path or quotes reaches a download.
function filenameFromDisposition(header: string | null): string | null {
  const match = header === null ? null : FILENAME_PARAM.exec(header);
  if (match === null) {
    return null;
  }
  const name = (match[1] ?? "").trim().replace(/^"(.*)"$/, "$1");
  return SAFE_FILENAME.test(name) ? name : null;
}

// A GET for a file (for example a CSV export). Same auth and refresh handling as request().
export async function requestFile(path: string): Promise<DownloadedFile> {
  const response = await sendWithRefresh("GET", path, { headers: { Accept: "*/*" } });
  if (!response.ok) {
    throw errorFromBody(response.status, await readJson(response), false);
  }
  const contentType = response.headers.get("Content-Type") ?? "";
  if (NOT_A_FILE_TYPES.some((type) => contentType.includes(type))) {
    throw new ApiError(response.status, "INVALID_RESPONSE", GENERIC_MESSAGE);
  }
  const filename = filenameFromDisposition(response.headers.get("Content-Disposition"));
  try {
    return { blob: await response.blob(), filename };
  } catch {
    // The connection dropped partway through the file.
    throw new ApiError(0, "NETWORK_ERROR", NETWORK_MESSAGE);
  }
}

// Saved data can change what any page shows (a transaction moves the dashboard, budgets and tax),
// so nothing cached before a save is shown again. The page that saved reloads its own data.
function afterSave<T>(method: HttpMethod, path: string, result: ApiResult<T>): ApiResult<T> {
  if (method !== "GET" && !NOT_A_SAVE_PREFIXES.some((prefix) => path.startsWith(prefix))) {
    clearLoaderCache();
  }
  return result;
}
