-- ============================================================================
-- ACCOUNT CREATION REQUESTS
-- ============================================================================
-- One row per Idempotency-Key used on POST /accounts, so a retried create replays the first result.
CREATE TABLE account_requests (
    idempotency_key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
