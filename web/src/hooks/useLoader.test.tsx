import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { clearLoaderCache, readCache, writeCache } from "./loaderCache";
import { useLoader } from "./useLoader";

// Lets queued promise callbacks and React state updates run.
async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason: unknown) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve: (value: T) => void = () => undefined;
  let reject: (reason: unknown) => void = () => undefined;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  clearLoaderCache();
});

describe("useLoader without a cache key", () => {
  it("loads on mount and shows the data", async () => {
    const load = vi.fn(() => Promise.resolve("first"));

    const { result } = renderHook(() => useLoader(load));

    expect(result.current.state).toEqual({ status: "loading" });
    await waitFor(() => expect(result.current.state).toEqual({ status: "ready", data: "first" }));
  });

  it("shows an error when a reload fails, as before", async () => {
    const load = vi.fn().mockResolvedValueOnce("first").mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useLoader(load));
    await waitFor(() => expect(result.current.state.status).toBe("ready"));

    act(() => result.current.reload());

    await waitFor(() => expect(result.current.state.status).toBe("error"));
  });

  it("does not write to the cache", async () => {
    const { result } = renderHook(() => useLoader(() => Promise.resolve("v1")));
    await waitFor(() => expect(result.current.state.status).toBe("ready"));

    act(() => result.current.update(() => "v2"));

    expect(result.current.state).toEqual({ status: "ready", data: "v2" });
    expect(readCache("accounts")).toBeUndefined();
  });
});

describe("useLoader with a cache key", () => {
  it("shows cached data at once on a second mount and still revalidates", async () => {
    const first = renderHook(() => useLoader(() => Promise.resolve("v1"), "accounts"));
    await waitFor(() => expect(first.result.current.state).toEqual({ status: "ready", data: "v1" }));
    first.unmount();
    const revalidate = vi.fn(() => Promise.resolve("v2"));

    const second = renderHook(() => useLoader(revalidate, "accounts"));

    expect(second.result.current.state).toEqual({ status: "ready", data: "v1" });
    expect(revalidate).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(second.result.current.state).toEqual({ status: "ready", data: "v2" }));
  });

  it("shares one request between two mounts at the same time", async () => {
    const load = vi.fn(() => Promise.resolve("shared"));

    const first = renderHook(() => useLoader(load, "goals"));
    const second = renderHook(() => useLoader(load, "goals"));

    expect(load).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(second.result.current.state).toEqual({ status: "ready", data: "shared" }));
    expect(first.result.current.state).toEqual({ status: "ready", data: "shared" });
  });

  it("keeps cached data on screen when the revalidation fails", async () => {
    writeCache("recurring", "cached");
    const load = vi.fn(() => Promise.reject(new Error("offline")));

    const { result } = renderHook(() => useLoader(load, "recurring"));
    expect(result.current.state).toEqual({ status: "ready", data: "cached" });
    await flush();

    expect(load).toHaveBeenCalledTimes(1);
    expect(result.current.state).toEqual({ status: "ready", data: "cached" });
  });

  it("shows an error when the first load fails and there is nothing cached", async () => {
    const { result } = renderHook(() => useLoader(() => Promise.reject(new Error("offline")), "splits"));

    await waitFor(() => expect(result.current.state.status).toBe("error"));
  });

  it("writes update() through to the cache", async () => {
    const { result } = renderHook(() => useLoader(() => Promise.resolve(["a"]), "statements"));
    await waitFor(() => expect(result.current.state.status).toBe("ready"));

    act(() => result.current.update((items) => [...items, "b"]));

    expect(result.current.state).toEqual({ status: "ready", data: ["a", "b"] });
    expect(readCache<string[]>("statements")).toEqual(["a", "b"]);
  });

  it("reload() asks the server again even when the cache has data", async () => {
    writeCache("goals", "cached");
    const load = vi.fn(() => Promise.resolve("fresh"));
    const { result } = renderHook(() => useLoader(load, "goals"));
    await flush();

    act(() => result.current.reload());

    expect(load).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(result.current.state).toEqual({ status: "ready", data: "fresh" }));
  });

  it("reload() while a request is pending asks again, and the newer result wins", async () => {
    const older = deferred<string>();
    const newer = deferred<string>();
    const load = vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    const { result } = renderHook(() => useLoader(load, "splits"));

    act(() => result.current.reload());
    expect(load).toHaveBeenCalledTimes(2);
    newer.resolve("newer");
    await flush();
    older.resolve("older");
    await flush();

    expect(result.current.state).toEqual({ status: "ready", data: "newer" });
    expect(readCache("splits")).toBe("newer");
  });

  it("keeps an update() when an older refresh resolves afterwards", async () => {
    writeCache("tax:2026", "cached");
    const refresh = deferred<string>();
    const { result } = renderHook(() => useLoader(() => refresh.promise, "tax:2026"));

    act(() => result.current.update(() => "edited"));
    refresh.resolve("server");
    await flush();

    expect(result.current.state).toEqual({ status: "ready", data: "edited" });
    expect(readCache("tax:2026")).toBe("edited");
  });

  it("asks the server again instead of showing a superseded result when the cache was cleared mid-request", async () => {
    const late = deferred<string>();
    const fresh = deferred<string>();
    const load = vi.fn().mockReturnValueOnce(late.promise).mockReturnValueOnce(fresh.promise);
    const { result } = renderHook(() => useLoader(load, "goals"));

    clearLoaderCache();
    late.resolve("late");
    await flush();

    expect(load).toHaveBeenCalledTimes(2);
    expect(result.current.state).toEqual({ status: "loading" });
    expect(readCache("goals")).toBeUndefined();

    fresh.resolve("fresh");
    await flush();

    expect(result.current.state).toEqual({ status: "ready", data: "fresh" });
    expect(readCache("goals")).toBe("fresh");
  });

  it("shows newer cached data in place of a superseded result", async () => {
    const pending = deferred<string>();
    const { result } = renderHook(() => useLoader(() => pending.promise, "superseded-newer"));

    writeCache("superseded-newer", "newer");
    pending.resolve("older");
    await flush();

    expect(result.current.state).toEqual({ status: "ready", data: "newer" });
    expect(readCache("superseded-newer")).toBe("newer");
  });

  it("drops a superseded result when the view is already ready and the cache is empty", async () => {
    writeCache("superseded-stale", "cached");
    const pending = deferred<string>();
    const load = vi.fn(() => pending.promise);
    const { result } = renderHook(() => useLoader(load, "superseded-stale"));
    expect(result.current.state).toEqual({ status: "ready", data: "cached" });

    clearLoaderCache();
    pending.resolve("stale");
    await flush();

    expect(load).toHaveBeenCalledTimes(1);
    expect(result.current.state).toEqual({ status: "ready", data: "cached" });
    expect(readCache("superseded-stale")).toBeUndefined();
  });

  it("drops a superseded failure when the view is already ready", async () => {
    writeCache("superseded-failure-ready", "cached");
    const pending = deferred<string>();
    const { result } = renderHook(() => useLoader(() => pending.promise, "superseded-failure-ready"));

    clearLoaderCache();
    pending.reject(new Error("offline"));
    await flush();

    expect(result.current.state).toEqual({ status: "ready", data: "cached" });
  });

  it("shows a superseded failure when the view is still loading", async () => {
    const pending = deferred<string>();
    const { result } = renderHook(() => useLoader(() => pending.promise, "superseded-failure-loading"));

    clearLoaderCache();
    pending.reject(new Error("offline"));
    await flush();

    expect(result.current.state.status).toBe("error");
  });
});
