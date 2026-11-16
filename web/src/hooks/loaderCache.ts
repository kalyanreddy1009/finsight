// In-memory only. This is private financial data, so nothing is written to localStorage.
const dataByKey = new Map<string, unknown>();
const inFlightByKey = new Map<string, InFlight>();
// Latest request start or cache write per key. Lets a caller tell whether the cache changed under it.
const seqByKey = new Map<string, number>();
// Global, so a sequence number is never reused after clearLoaderCache().
let sequence = 0;
// Bumped by clearLoaderCache(). A request that started before a clear does not write its result.
let generation = 0;

interface InFlight {
  promise: Promise<unknown>;
  seq: number;
}

export interface FetchOptions {
  // Starts a new request even when one is in flight, and replaces that one.
  force?: boolean;
}

export function readCache<T>(key: string): T | undefined {
  return dataByKey.get(key) as T | undefined;
}

// 0 when the key has never been used since the last clear.
export function cacheSeq(key: string): number {
  return seqByKey.get(key) ?? 0;
}

function bumpSeq(key: string): number {
  sequence += 1;
  seqByKey.set(key, sequence);
  return sequence;
}

export function writeCache<T>(key: string, data: T): void {
  bumpSeq(key);
  dataByKey.set(key, data);
}

// Shares one request per key. A caller joins the in-flight request only if the cache has not changed since it started.
export function fetchShared<T>(key: string, load: () => Promise<T>, options: FetchOptions = {}): Promise<T> {
  const existing = inFlightByKey.get(key);
  if (existing !== undefined && options.force !== true && existing.seq === cacheSeq(key)) {
    return existing.promise as Promise<T>;
  }
  const startedIn = generation;
  const seq = bumpSeq(key);
  const shared: Promise<T> = (async () => load())()
    .then((data) => {
      if (startedIn === generation && cacheSeq(key) === seq) {
        dataByKey.set(key, data);
      }
      return data;
    })
    .finally(() => {
      if (inFlightByKey.get(key)?.promise === shared) {
        inFlightByKey.delete(key);
      }
    });
  inFlightByKey.set(key, { promise: shared, seq });
  return shared;
}

// Called on sign-out so one user's data never shows for the next.
export function clearLoaderCache(): void {
  dataByKey.clear();
  inFlightByKey.clear();
  seqByKey.clear();
  generation += 1;
}
