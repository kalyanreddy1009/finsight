-- ============================================================================
-- MERCHANT DESCRIPTOR ALIASES
-- ============================================================================
-- Normalised statement descriptors (see app/ingestion/merchant_cleaner.py) mapped to a merchant.
-- LIBRARY rows come from the bundled brand library; USER rows come from the user's corrections.
CREATE TABLE merchant_aliases (
    id TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL REFERENCES merchants(id) ON DELETE CASCADE,
    descriptor_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK (source IN ('LIBRARY', 'USER')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_merchant_aliases_merchant ON merchant_aliases(merchant_id);
