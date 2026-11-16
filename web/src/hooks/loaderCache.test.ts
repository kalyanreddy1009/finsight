import { beforeEach, describe, expect, it, vi } from "vitest";
import { clearLoaderCache, fetchShared, readCache, writeCache } from "./loaderCache";

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (error: unknown) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve: (value: T) => void = () => undefined;
  let reject: (error: unknown) => void = () => undefined;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  clearLoaderCache();
});

describe("fetchShared", () => {
  it("shares one in-flight request per key", async () => {
    // Arrange
    const pending = deferred<number>();
    const load = vi.fn(() => pending.promise);

    // Act
    const first = fetchShared("accounts", load);
    const second = fetchShared("accounts", load);
    pending.resolve(7);

    // Assert
    expect(second).toBe(first);
    expect(load).toHaveBeenCalledTimes(1);
    await expect(first).resolves.toBe(7);
  });

  it("writes the result to the cache on success", async () => {
    await fetchShared("goals", () => Promise.resolve(["goal"]));

    expect(readCache<string[]>("goals")).toEqual(["goal"]);
  });

  it("keeps existing data when the request fails and starts a new request next time", async () => {
    // Arrange
    writeCache("recurring", "old");
    const failing = vi.fn(() => Promise.reject(new Error("offline")));

    // Act
    await expect(fetchShared("recurring", failing)).rejects.toThrow("offline");

    // Assert
    expect(readCache("recurring")).toBe("old");
    const retry = vi.fn(() => Promise.resolve("new"));
    await expect(fetchShared("recurring", retry)).resolves.toBe("new");
    expect(retry).toHaveBeenCalledTimes(1);
  });
});

describe("clearLoaderCache", () => {
  it("drops cached data and in-flight requests", async () => {
    // Arrange
    writeCache("budget:2026-11", "saved");
    const pending = deferred<string>();
    const first = fetchShared("tax:2026", () => pending.promise);

    // Act
    clearLoaderCache();

    // Assert
    expect(readCache("budget:2026-11")).toBeUndefined();
    const fresh = vi.fn(() => Promise.resolve("fresh"));
    const second = fetchShared("tax:2026", fresh);
    expect(second).not.toBe(first);
    expect(fresh).toHaveBeenCalledTimes(1);
    pending.resolve("late");
    await first;
  });

  it("does not write a request that settles after the clear", async () => {
    // Arrange
    const pending = deferred<string>();
    const request = fetchShared("dashboard", () => pending.promise);

    // Act
    clearLoaderCache();
    pending.resolve("late");

    // Assert
    await expect(request).resolves.toBe("late");
    expect(readCache("dashboard")).toBeUndefined();
  });
});
