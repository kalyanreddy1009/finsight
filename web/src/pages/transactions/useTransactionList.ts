import { useCallback, useEffect, useMemo, useState } from "react";
import { listTransactions, type TransactionListParams, type TransactionPage } from "../../api/transactions";
import type { Transaction } from "../../api/types";
import { fetchShared, readCache } from "../../hooks/loaderCache";
import type { TransactionFilterValues } from "./useTransactionFilters";

export interface TransactionListView {
  status: "loading" | "error" | "ready";
  items: Transaction[];
  nextCursor: string | null;
  isLoadingMore: boolean;
  loadMoreFailed: boolean;
  loadMore: () => void;
  reload: () => void;
}

// A snapshot belongs to one query key (filters plus reload count). Other keys show as loading.
interface ListSnapshot {
  key: string;
  status: "ready" | "error";
  items: Transaction[];
  nextCursor: string | null;
  isLoadingMore: boolean;
  loadMoreFailed: boolean;
}

function toListParams(filters: TransactionFilterValues): TransactionListParams {
  return {
    q: filters.q.trim() || undefined,
    accountId: filters.accountId || undefined,
    categoryId: filters.categoryId || undefined,
    needsReview: filters.needsReview,
  };
}

// Only the first page of an unsearched list is cached. Search results are never cached.
function firstPageKey(params: TransactionListParams): string | undefined {
  return params.q === undefined ? `transactions:${JSON.stringify(params)}` : undefined;
}

function cachedPage(cacheKey: string | undefined): TransactionPage | undefined {
  return cacheKey === undefined ? undefined : readCache<TransactionPage>(cacheKey);
}

function readySnapshot(key: string, page: TransactionPage): ListSnapshot {
  return { key, status: "ready", items: page.items, nextCursor: page.nextCursor, isLoadingMore: false, loadMoreFailed: false };
}

// A failed refresh keeps the cached first page on screen.
function failedSnapshot(key: string, cacheKey: string | undefined): ListSnapshot {
  const cached = cachedPage(cacheKey);
  if (cached !== undefined) {
    return readySnapshot(key, cached);
  }
  return { key, status: "error", items: [], nextCursor: null, isLoadingMore: false, loadMoreFailed: false };
}

// Rows from an earlier load of the same filters, re-keyed for the reload in progress. Other filters get nothing.
function heldRows(previous: ListSnapshot | null, paramsKey: string, key: string): ListSnapshot | null {
  if (previous === null || previous.status !== "ready" || !previous.key.startsWith(`${paramsKey}#`)) {
    return null;
  }
  return { ...previous, key, isLoadingMore: false };
}

// reload() passes force so the request is never answered by an older in-flight one.
function requestFirstPage(params: TransactionListParams, cacheKey: string | undefined, force: boolean) {
  if (cacheKey === undefined) {
    return listTransactions(params);
  }
  return fetchShared(cacheKey, () => listTransactions(params), { force });
}

export function useTransactionList(filters: TransactionFilterValues): TransactionListView {
  const [generation, setGeneration] = useState(0);
  const [snapshot, setSnapshot] = useState<ListSnapshot | null>(null);
  const params = useMemo(() => toListParams(filters), [filters]);
  const cacheKey = firstPageKey(params);
  const paramsKey = JSON.stringify(params);
  const key = `${paramsKey}#${generation}`;

  useEffect(() => {
    let active = true;
    requestFirstPage(params, cacheKey, generation > 0).then(
      (page) => {
        if (active) {
          setSnapshot(readySnapshot(key, page));
        }
      },
      () => {
        if (active) {
          setSnapshot((previous) => heldRows(previous, paramsKey, key) ?? failedSnapshot(key, cacheKey));
        }
      },
    );
    return () => {
      active = false;
    };
  }, [key, paramsKey, params, cacheKey, generation]);

  // Until this key's own snapshot exists, a cached first page stands in, so repeat visits show rows at once.
  const seeded = useMemo(() => {
    const page = cachedPage(cacheKey);
    return page === undefined ? null : readySnapshot(key, page);
  }, [cacheKey, key]);
  // A save clears the cache, so during a reload the rows already on screen for these filters stand in.
  const held = useMemo(() => heldRows(snapshot, paramsKey, key), [snapshot, paramsKey, key]);
  const current = snapshot !== null && snapshot.key === key ? snapshot : (seeded ?? held);

  const loadMore = useCallback(() => {
    if (current === null || current.nextCursor === null || current.isLoadingMore) {
      return;
    }
    const cursor = current.nextCursor;
    setSnapshot({ ...current, isLoadingMore: true, loadMoreFailed: false });
    listTransactions({ ...params, cursor }).then(
      (page) =>
        setSnapshot((latest) =>
          latest !== null && latest.key === key
            ? { ...latest, items: [...latest.items, ...page.items], nextCursor: page.nextCursor, isLoadingMore: false }
            : latest,
        ),
      () =>
        setSnapshot((latest) =>
          latest !== null && latest.key === key ? { ...latest, isLoadingMore: false, loadMoreFailed: true } : latest,
        ),
    );
  }, [current, key, params]);

  const reload = useCallback(() => setGeneration((value) => value + 1), []);

  if (current === null) {
    return { status: "loading", items: [], nextCursor: null, isLoadingMore: false, loadMoreFailed: false, loadMore, reload };
  }
  return {
    status: current.status,
    items: current.items,
    nextCursor: current.nextCursor,
    isLoadingMore: current.isLoadingMore,
    loadMoreFailed: current.loadMoreFailed,
    loadMore,
    reload,
  };
}
