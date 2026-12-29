-- ============================================================================
-- INVESTMENT TRACKING
-- ============================================================================
-- NAVs have four or more decimals, so they are stored as integer micro-rupees (rupees x 1,000,000).
-- current_nav_minor stays filled, rounded half up. NULL means the holding has no units (FD, EPF, PPF).
ALTER TABLE investment_holdings ADD COLUMN current_nav_micro INTEGER;
ALTER TABLE investment_holdings ADD COLUMN version INTEGER NOT NULL DEFAULT 1;

-- One paisa is 10,000 micro-rupees.
UPDATE investment_holdings SET current_nav_micro = current_nav_minor * 10000
WHERE asset_class NOT IN ('FD', 'EPF_PPF');

-- The dated money and units that explain a holding. Holdings without units carry units_micro 0.
CREATE TABLE holding_cashflows (
    id TEXT PRIMARY KEY,
    holding_id TEXT NOT NULL REFERENCES investment_holdings(id) ON DELETE CASCADE,
    flow_date DATE NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('BUY', 'SELL', 'DIVIDEND_PAYOUT', 'DIVIDEND_REINVEST')),
    amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer' AND amount_minor > 0),
    units_micro INTEGER NOT NULL CHECK (typeof(units_micro) = 'integer' AND units_micro >= 0),
    source TEXT NOT NULL CHECK (source IN ('MANUAL', 'CAS_PDF')),
    fingerprint TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (kind != 'DIVIDEND_PAYOUT' OR units_micro = 0),
    CHECK (source = 'MANUAL' OR fingerprint IS NOT NULL)
);

CREATE INDEX idx_holding_cashflows_holding ON holding_cashflows(holding_id, flow_date);
CREATE UNIQUE INDEX idx_holding_cashflows_fingerprint ON holding_cashflows(holding_id, fingerprint)
    WHERE fingerprint IS NOT NULL;

-- One row per Idempotency-Key used on a /wealth POST, so a retried request replays the first result.
CREATE TABLE wealth_requests (
    idempotency_key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
