import { useCallback, useEffect, useRef, useState } from "react";
import { messageFor } from "../pages/accounts/format";
import { cacheSeq, fetchShared, readCache, writeCache } from "./loaderCache";

export type LoadState<T> =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: T };

export interface Loader<T> {
  state: LoadState<T>;
  reload: () => void;
  update: (next: (current: T) => T) => void;
}

// Starts from the cache when the key has data, so a repeat visit shows the last result at once.
function initialState<T>(cacheKey: string | undefined): LoadState<T> {
  const cached = cacheKey === undefined ? undefined : readCache<T>(cacheKey);
  return cached === undefined ? { status: "loading" } : { status: "ready", data: cached };
}

// With a key, data already on screen stays on screen when a refresh fails.
function failedState<T>(previous: LoadState<T>, error: unknown, cacheKey: string | undefined): LoadState<T> {
  if (cacheKey !== undefined && previous.status === "ready") {
    return previous;
  }
  return { status: "error", message: messageFor(error) };
}

// The result is dropped if the cache changed (an update, a clear or a newer request) after this one started.
function startKeyed<T>(cacheKey: string, load: () => Promise<T>, force: boolean) {
  const promise = fetchShared(cacheKey, load, { force });
  const seq = cacheSeq(cacheKey);
  return { promise, isCurrent: () => cacheSeq(cacheKey) === seq };
}

// Loads once on mount. reload() keeps the cached data on screen and only shows loading after an error.
// With a cacheKey, requests are shared across mounts and results are kept in the loader cache.
// The key is read at mount: callers must remount (React key) when cacheKey changes.
export function useLoader<T>(load: () => Promise<T>, cacheKey?: string): Loader<T> {
  const [state, setState] = useState<LoadState<T>>(() => initialState<T>(cacheKey));
  const stateRef = useRef(state);
  const [version, setVersion] = useState(0);
  const loadRef = useRef(load);

  const commit = useCallback((next: LoadState<T>) => {
    stateRef.current = next;
    setState(next);
  }, []);

  useEffect(() => {
    loadRef.current = load;
  });

  useEffect(() => {
    let active = true;
    const keyed = cacheKey === undefined ? null : startKeyed(cacheKey, () => loadRef.current(), version > 0);
    const request = keyed === null ? loadRef.current() : keyed.promise;
    const isCurrent = () => keyed === null || keyed.isCurrent();
    request.then(
      (data) => {
        if (!active) {
          return;
        }
        if (isCurrent()) {
          commit({ status: "ready", data });
          return;
        }
        // Superseded: prefer the newer cached data. With none (a save cleared the cache), this result
        // predates the save, so a view with nothing to show asks again instead of showing it.
        const newer = cacheKey === undefined ? undefined : readCache<T>(cacheKey);
        if (newer !== undefined) {
          commit({ status: "ready", data: newer });
        } else if (stateRef.current.status !== "ready") {
          setVersion((current) => current + 1);
        }
      },
      (error: unknown) => {
        // A superseded failure is dropped, unless the view is still on loading and would otherwise stay there.
        if (active && (isCurrent() || stateRef.current.status === "loading")) {
          commit(failedState(stateRef.current, error, cacheKey));
        }
      },
    );
    return () => {
      active = false;
    };
  }, [version, cacheKey, commit]);

  const reload = useCallback(() => {
    if (stateRef.current.status === "error") {
      commit({ status: "loading" });
    }
    setVersion((current) => current + 1);
  }, [commit]);

  const update = useCallback(
    (next: (current: T) => T) => {
      const previous = stateRef.current;
      if (previous.status !== "ready") {
        return;
      }
      const data = next(previous.data);
      if (cacheKey !== undefined) {
        writeCache(cacheKey, data);
      }
      commit({ status: "ready", data });
    },
    [cacheKey, commit],
  );

  return { state, reload, update };
}
