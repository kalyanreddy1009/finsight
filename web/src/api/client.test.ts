import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { signOut } from "./auth";
import { clearLoaderCache, readCache, writeCache } from "../hooks/loaderCache";
import { ApiError, onSignedOut, request, requestFile, setAccessToken } from "./client";

type FetchHandler = (url: string, init: RequestInit) => Response | Promise<Response>;

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function envelope(data: unknown, meta: Record<string, unknown> | null = null): unknown {
  return { data, error: null, meta };
}

function errorEnvelope(code: string, message: string): unknown {
  return { data: null, error: { code, message }, meta: null };
}

function authHeader(init: RequestInit): string | null {
  const headers = init.headers as Record<string, string>;
  return headers.Authorization ?? null;
}

function mockFetch(handler: FetchHandler) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(String(input), init ?? {}),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function callsTo(fetchMock: ReturnType<typeof mockFetch>, path: string): RequestInit[] {
  return fetchMock.mock.calls
    .filter(([input]) => String(input) === `/api/v1${path}`)
    .map(([, init]) => init ?? {});
}

describe("api client", () => {
  let unsubscribe: (() => void) | null = null;

  beforeEach(() => {
    setAccessToken(null);
  });

  afterEach(() => {
    unsubscribe?.();
    unsubscribe = null;
    vi.unstubAllGlobals();
  });

  it("unwraps the envelope into data and meta", async () => {
    mockFetch(() => jsonResponse(200, envelope({ value: 42 }, { next_cursor: "abc" })));

    const result = await request<{ value: number }>("GET", "/dashboard/summary");

    expect(result.data).toEqual({ value: 42 });
    expect(result.meta).toEqual({ next_cursor: "abc" });
  });

  it("throws ApiError with status, code, message and meta for an error envelope", async () => {
    mockFetch(() =>
      jsonResponse(429, {
        data: null,
        error: { code: "TOO_MANY_ATTEMPTS", message: "Too many failed sign-in attempts." },
        meta: { retry: 1 },
      }),
    );

    const failure = await request("GET", "/dashboard/summary").catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({
      status: 429,
      code: "TOO_MANY_ATTEMPTS",
      message: "Too many failed sign-in attempts.",
      meta: { retry: 1 },
    });
  });

  it("reports a network failure as NETWORK_ERROR", async () => {
    mockFetch(() => {
      throw new TypeError("Failed to fetch");
    });

    const failure = await request("GET", "/dashboard/summary").catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 0, code: "NETWORK_ERROR" });
  });

  it("sends credentials and the bearer token from memory", async () => {
    setAccessToken("token-1");
    const fetchMock = mockFetch(() => jsonResponse(200, envelope([])));

    await request("GET", "/accounts");

    const firstCall = fetchMock.mock.calls[0];
    expect(String(firstCall?.[0])).toBe("/api/v1/accounts");
    expect(firstCall?.[1]?.credentials).toBe("include");
    expect(authHeader(firstCall?.[1] ?? {})).toBe("Bearer token-1");
  });

  it("shares one refresh between concurrent 401s and retries both requests", async () => {
    setAccessToken("expired");
    const fetchMock = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
      }
      return authHeader(init) === "Bearer fresh"
        ? jsonResponse(200, envelope({ ok: true }))
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    const [first, second] = await Promise.all([
      request<{ ok: boolean }>("GET", "/dashboard/summary"),
      request<{ ok: boolean }>("GET", "/accounts"),
    ]);

    expect(first.data).toEqual({ ok: true });
    expect(second.data).toEqual({ ok: true });
    expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(1);
    const refreshHeaders = callsTo(fetchMock, "/auth/refresh")[0]?.headers as Record<string, string>;
    expect(refreshHeaders["X-Requested-With"]).toBe("finsight");
  });

  it("notifies sign-out listeners and reports the original 401 when refresh fails", async () => {
    setAccessToken("expired");
    const onSignedOutSpy = vi.fn();
    unsubscribe = onSignedOut(onSignedOutSpy);
    mockFetch((url) =>
      url === "/api/v1/auth/refresh"
        ? jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."))
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required.")),
    );

    const failure = await request("GET", "/dashboard/summary").catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 401, code: "UNAUTHORIZED" });
    expect(onSignedOutSpy).toHaveBeenCalledTimes(1);
  });

  it("does not attempt a refresh for auth routes", async () => {
    const fetchMock = mockFetch(() => jsonResponse(401, errorEnvelope("INVALID_CREDENTIALS", "Invalid credentials.")));

    const failure = await request("POST", "/auth/login", { body: { password: "x" } }).catch(
      (error: unknown) => error,
    );

    expect(failure).toMatchObject({ code: "INVALID_CREDENTIALS" });
    expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(0);
  });

  it("reuses the same Idempotency-Key on the retry after a refresh", async () => {
    setAccessToken("expired");
    const fetchMock = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
      }
      return authHeader(init) === "Bearer fresh"
        ? jsonResponse(201, envelope({ id: "tx-1" }))
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    const result = await request<{ id: string }>("POST", "/transactions", {
      body: { kind: "expense" },
      idempotent: true,
    });

    const attempts = callsTo(fetchMock, "/transactions");
    expect(result.data).toEqual({ id: "tx-1" });
    expect(attempts).toHaveLength(2);
    const keys = attempts.map((init) => (init.headers as Record<string, string>)["Idempotency-Key"]);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
  });

  it("refreshes then retries logout once when the access token has expired", async () => {
    setAccessToken("expired");
    const fetchMock = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
      }
      return authHeader(init) === "Bearer fresh"
        ? jsonResponse(200, envelope({ revoked: true }))
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    await signOut();

    expect(callsTo(fetchMock, "/auth/logout")).toHaveLength(2);
    expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(1);
  });

  it("clears local state but rethrows when logout still fails", async () => {
    setAccessToken("token-1");
    mockFetch(() => {
      throw new TypeError("Failed to fetch");
    });

    const failure = await signOut().catch((error: unknown) => error);

    expect(failure).toMatchObject({ code: "NETWORK_ERROR" });
    const fetchMock = mockFetch(() => jsonResponse(200, envelope([])));
    await request("GET", "/accounts");
    expect(authHeader(fetchMock.mock.calls[0]?.[1] ?? {})).toBeNull();
  });

  it("keeps the token and does not sign out when refresh hits a network error", async () => {
    setAccessToken("expired");
    const onSignedOutSpy = vi.fn();
    unsubscribe = onSignedOut(onSignedOutSpy);
    mockFetch((url) => {
      if (url === "/api/v1/auth/refresh") {
        throw new TypeError("Failed to fetch");
      }
      return jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    await request("GET", "/accounts").catch((error: unknown) => error);
    const fetchMock = mockFetch(() => jsonResponse(200, envelope([])));
    await request("GET", "/accounts");

    expect(onSignedOutSpy).not.toHaveBeenCalled();
    expect(authHeader(fetchMock.mock.calls[0]?.[1] ?? {})).toBe("Bearer expired");
  });

  it("uses a caller-supplied idempotencyKey as is", async () => {
    const fetchMock = mockFetch(() => jsonResponse(201, envelope({ id: "tx-1" })));

    await request("POST", "/transactions", { body: {}, idempotencyKey: "key-abc" });
    await request("POST", "/transactions", { body: {}, idempotencyKey: "key-abc" });

    const keys = callsTo(fetchMock, "/transactions").map(
      (init) => (init.headers as Record<string, string>)["Idempotency-Key"],
    );
    expect(keys).toEqual(["key-abc", "key-abc"]);
  });

  it("sends a FormData body untouched with the bearer token and no JSON Content-Type", async () => {
    setAccessToken("token-1");
    const form = new FormData();
    form.append("account_id", "acc-1");
    const fetchMock = mockFetch(() => jsonResponse(200, envelope({ ok: true })));

    const result = await request<{ ok: boolean }>("POST", "/statements/upload", { body: form });

    const init = fetchMock.mock.calls[0]?.[1];
    expect(result.data).toEqual({ ok: true });
    expect(init?.body).toBe(form);
    const headers = init?.headers as Record<string, string>;
    expect(headers["Content-Type"]).toBeUndefined();
    expect(headers.Authorization).toBe("Bearer token-1");
  });

  it("retries a refresh that fails with 401 once after 300 ms before signing out", async () => {
    vi.useFakeTimers();
    try {
      setAccessToken("expired");
      const onSignedOutSpy = vi.fn();
      unsubscribe = onSignedOut(onSignedOutSpy);
      let refreshAttempts = 0;
      const fetchMock = mockFetch((url, init) => {
        if (url === "/api/v1/auth/refresh") {
          refreshAttempts += 1;
          return refreshAttempts === 1
            ? jsonResponse(401, errorEnvelope("INVALID_REFRESH_TOKEN", "Refresh token is no longer valid."))
            : jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
        }
        return authHeader(init) === "Bearer fresh"
          ? jsonResponse(200, envelope({ ok: true }))
          : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
      });

      const pending = request<{ ok: boolean }>("GET", "/dashboard/summary");
      await vi.runAllTimersAsync();
      const result = await pending;

      expect(result.data).toEqual({ ok: true });
      expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(2);
      expect(onSignedOutSpy).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  describe("clearing the loader cache on save", () => {
    beforeEach(() => {
      clearLoaderCache();
      writeCache("dashboard", { stale: true });
    });

    it.each(["POST", "PUT", "PATCH", "DELETE"] as const)("clears the cache after a successful %s", async (method) => {
      mockFetch(() => jsonResponse(200, envelope({ ok: true })));

      await request(method, "/transactions/t1");

      expect(readCache("dashboard")).toBeUndefined();
    });

    it("clears the cache when the save succeeds on the retry after a refresh", async () => {
      setAccessToken("expired");
      mockFetch((url, init) => {
        if (url === "/api/v1/auth/refresh") {
          return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
        }
        return authHeader(init) === "Bearer fresh"
          ? jsonResponse(200, envelope({ ok: true }))
          : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
      });

      await request("POST", "/goals", { body: { name: "Bike" } });

      expect(readCache("dashboard")).toBeUndefined();
    });

    it("keeps the cache after a read", async () => {
      mockFetch(() => jsonResponse(200, envelope({ ok: true })));

      await request("GET", "/dashboard/summary");

      expect(readCache("dashboard")).toEqual({ stale: true });
    });

    it("keeps the cache when the save fails", async () => {
      mockFetch(() => jsonResponse(422, errorEnvelope("VALIDATION_ERROR", "Enter an amount.")));

      await request("POST", "/goals", { body: {} }).catch(() => undefined);

      expect(readCache("dashboard")).toEqual({ stale: true });
    });

    it("keeps the cache for assistant requests, which save nothing", async () => {
      mockFetch(() => jsonResponse(200, envelope({ reply: "Hello" })));

      await request("POST", "/ai/chat", { body: { message: "Hi" } });

      expect(readCache("dashboard")).toEqual({ stale: true });
    });
  });
});

function csvResponse(disposition?: string): Response {
  const headers: Record<string, string> = { "Content-Type": "text/csv" };
  if (disposition !== undefined) {
    headers["Content-Disposition"] = disposition;
  }
  return new Response("a,b\n", { status: 200, headers });
}

describe("api client file requests", () => {
  let unsubscribe: (() => void) | null = null;

  beforeEach(() => {
    setAccessToken(null);
  });

  afterEach(() => {
    unsubscribe?.();
    unsubscribe = null;
    vi.unstubAllGlobals();
  });

  it("returns the blob and the filename from Content-Disposition", async () => {
    mockFetch(() => csvResponse('attachment; filename="finsight-tax-FY2026-27.csv"'));

    const file = await requestFile("/tax/summary/2026/export");

    expect(file.filename).toBe("finsight-tax-FY2026-27.csv");
    expect(await file.blob.text()).toBe("a,b\n");
  });

  it("reports a connection that drops partway through the file as a network error", async () => {
    const response = csvResponse();
    vi.spyOn(response, "blob").mockRejectedValue(new TypeError("terminated"));
    mockFetch(() => response);

    await expect(requestFile("/tax/summary/2026/export")).rejects.toMatchObject({ code: "NETWORK_ERROR" });
  });

  it("accepts an unquoted plain filename", async () => {
    mockFetch(() => csvResponse("attachment; filename=tax.csv"));

    expect((await requestFile("/tax/summary/2026/export")).filename).toBe("tax.csv");
  });

  it("returns a null filename when Content-Disposition is missing", async () => {
    mockFetch(() => csvResponse());

    const file = await requestFile("/tax/summary/2026/export");

    expect(file.filename).toBeNull();
  });

  it.each([
    ['attachment; filename="../x.csv"'],
    ['attachment; filename="my tax.csv"'],
    ['attachment; filename=finsight"x.csv'],
    ['attachment; filename="a"b.csv"'],
    ["attachment; filename*=UTF-8''tax.csv"],
  ])("returns a null filename for an unsafe name in %s", async (disposition) => {
    mockFetch(() => csvResponse(disposition));

    const file = await requestFile("/tax/summary/2026/export");

    expect(file.filename).toBeNull();
  });

  it("refreshes once after a 401, retries, and returns the file", async () => {
    setAccessToken("expired");
    const fetchMock = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
      }
      return authHeader(init) === "Bearer fresh"
        ? csvResponse()
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    const file = await requestFile("/tax/summary/2026/export");

    expect(await file.blob.text()).toBe("a,b\n");
    expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(1);
    expect(callsTo(fetchMock, "/tax/summary/2026/export")).toHaveLength(2);
  });

  it("throws the original 401 and notifies sign-out when the refresh fails", async () => {
    setAccessToken("expired");
    const onSignedOutSpy = vi.fn();
    unsubscribe = onSignedOut(onSignedOutSpy);
    mockFetch(() => jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required.")));

    const failure = await requestFile("/tax/summary/2026/export").catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 401, code: "UNAUTHORIZED" });
    expect(onSignedOutSpy).toHaveBeenCalledTimes(1);
  });

  it.each([
    [404, "NOT_FOUND"],
    [422, "VALIDATION_ERROR"],
  ])("throws the envelope code for a %i response", async (status, code) => {
    mockFetch(() => jsonResponse(status, errorEnvelope(code, "Rejected.")));

    const failure = await requestFile("/tax/summary/2026/export").catch((error: unknown) => error);

    expect(failure).toMatchObject({ status, code, message: "Rejected." });
  });

  it("reports a 200 JSON response as INVALID_RESPONSE", async () => {
    mockFetch(() => jsonResponse(200, envelope({ sections: [] })));

    const failure = await requestFile("/tax/summary/2026/export").catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 200, code: "INVALID_RESPONSE" });
  });

  it("reports a 200 HTML response as INVALID_RESPONSE", async () => {
    mockFetch(() => new Response("<html></html>", { status: 200, headers: { "Content-Type": "text/html" } }));

    const failure = await requestFile("/tax/summary/2026/export").catch((error: unknown) => error);

    expect(failure).toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("reports a network failure as NETWORK_ERROR", async () => {
    mockFetch(() => {
      throw new TypeError("Failed to fetch");
    });

    const failure = await requestFile("/tax/summary/2026/export").catch((error: unknown) => error);

    expect(failure).toMatchObject({ status: 0, code: "NETWORK_ERROR" });
  });

  it("shares one refresh between two file requests that both get a 401", async () => {
    setAccessToken("expired");
    const fetchMock = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") {
        return jsonResponse(200, envelope({ access_token: "fresh", token_type: "Bearer" }));
      }
      return authHeader(init) === "Bearer fresh"
        ? csvResponse()
        : jsonResponse(401, errorEnvelope("UNAUTHORIZED", "Authentication required."));
    });

    const [first, second] = await Promise.all([
      requestFile("/tax/summary/2026/export"),
      requestFile("/tax/summary/2025/export"),
    ]);

    expect(await first.blob.text()).toBe("a,b\n");
    expect(await second.blob.text()).toBe("a,b\n");
    expect(callsTo(fetchMock, "/auth/refresh")).toHaveLength(1);
  });
});
