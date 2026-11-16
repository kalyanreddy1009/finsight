import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { listTransactions, type TransactionPage } from "../../api/transactions";
import { clearLoaderCache, readCache, writeCache } from "../../hooks/loaderCache";
import { makeTransaction } from "./testFixtures";
import type { TransactionFilterValues } from "./useTransactionFilters";
import { useTransactionList } from "./useTransactionList";

vi.mock("../../api/transactions", () => ({ listTransactions: vi.fn() }));

const listMock = vi.mocked(listTransactions);

// The cache key for unfiltered params: undefined values drop out of the JSON.
const UNFILTERED_KEY = 'transactions:{"needsReview":false}';
const SEARCH_KEY = 'transactions:{"q":"rent","needsReview":false}';

const noFilters: TransactionFilterValues = { q: "", accountId: "", categoryId: "", needsReview: false };
const searchFilters: TransactionFilterValues = { ...noFilters, q: "rent" };

function page(id: string, nextCursor: string | null = null): TransactionPage {
  return { items: [makeTransaction({ id })], nextCursor };
}

beforeEach(() => {
  clearLoaderCache();
  listMock.mockReset();
});

describe("useTransactionList cache", () => {
  it("shows cached rows at once with no loading state, then refreshes", async () => {
    writeCache(UNFILTERED_KEY, page("cached"));
    listMock.mockReturnValue(new Promise(() => undefined));

    const { result } = renderHook(() => useTransactionList(noFilters));

    expect(result.current.status).toBe("ready");
    expect(result.current.items.map((item) => item.id)).toEqual(["cached"]);
  });

  it("replaces cached rows with the fresh first page", async () => {
    writeCache(UNFILTERED_KEY, page("cached"));
    listMock.mockResolvedValue(page("fresh"));

    const { result } = renderHook(() => useTransactionList(noFilters));

    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["fresh"]));
    expect(result.current.status).toBe("ready");
    expect(readCache<TransactionPage>(UNFILTERED_KEY)?.items[0]?.id).toBe("fresh");
  });

  it("keeps cached rows on screen when the refresh fails", async () => {
    writeCache(UNFILTERED_KEY, page("cached"));
    listMock.mockRejectedValue(new Error("offline"));

    const { result } = renderHook(() => useTransactionList(noFilters));

    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["cached"]));
    expect(result.current.status).toBe("ready");
  });

  it("reload() keeps cached rows while the fresh request is pending", async () => {
    writeCache(UNFILTERED_KEY, page("cached"));
    listMock.mockResolvedValueOnce(page("first")).mockReturnValueOnce(new Promise(() => undefined));
    const { result } = renderHook(() => useTransactionList(noFilters));
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["first"]));

    act(() => result.current.reload());

    expect(listMock).toHaveBeenCalledTimes(2);
    expect(result.current.status).toBe("ready");
    expect(result.current.items.map((item) => item.id)).toEqual(["first"]);
  });

  it("does not cache search results or seed a search from the cache", async () => {
    listMock.mockResolvedValue(page("found"));

    const { result } = renderHook(() => useTransactionList(searchFilters));

    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["found"]));
    expect(readCache(SEARCH_KEY)).toBeUndefined();
  });

  it("does not cache later pages", async () => {
    listMock.mockResolvedValueOnce(page("first", "c1")).mockResolvedValueOnce(page("second"));
    const { result } = renderHook(() => useTransactionList(noFilters));
    await waitFor(() => expect(result.current.nextCursor).toBe("c1"));

    act(() => result.current.loadMore());

    await waitFor(() => expect(result.current.items).toHaveLength(2));
    expect(readCache<TransactionPage>(UNFILTERED_KEY)?.items.map((item) => item.id)).toEqual(["first"]);
  });
});

describe("useTransactionList after a save cleared the cache", () => {
  it("reload() keeps the rows on screen while the fresh request is pending", async () => {
    listMock.mockResolvedValueOnce(page("first")).mockReturnValueOnce(new Promise(() => undefined));
    const { result } = renderHook(() => useTransactionList(noFilters));
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["first"]));

    clearLoaderCache();
    act(() => result.current.reload());

    expect(listMock).toHaveBeenCalledTimes(2);
    expect(result.current.status).toBe("ready");
    expect(result.current.items.map((item) => item.id)).toEqual(["first"]);
  });

  it("reload() shows the fresh rows when they arrive", async () => {
    listMock.mockResolvedValueOnce(page("first")).mockResolvedValueOnce(page("second"));
    const { result } = renderHook(() => useTransactionList(noFilters));
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["first"]));

    clearLoaderCache();
    act(() => result.current.reload());

    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["second"]));
  });

  it("keeps the rows on screen when the reload fails", async () => {
    listMock.mockResolvedValueOnce(page("first")).mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useTransactionList(noFilters));
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["first"]));

    clearLoaderCache();
    act(() => result.current.reload());

    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(2));
    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.status).toBe("ready");
    expect(result.current.items.map((item) => item.id)).toEqual(["first"]);
  });

  it("does not carry rows over to different filters", async () => {
    listMock.mockResolvedValueOnce(page("first")).mockReturnValueOnce(new Promise(() => undefined));
    const { result, rerender } = renderHook(({ filters }) => useTransactionList(filters), {
      initialProps: { filters: noFilters },
    });
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(["first"]));

    rerender({ filters: searchFilters });

    expect(result.current.status).toBe("loading");
    expect(result.current.items).toEqual([]);
  });
});
