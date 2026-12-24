-- ============================================================================
-- DISMISSED RECURRING SUGGESTIONS
-- ============================================================================
-- Merchants whose suggested recurring bill the owner dismissed. The detector never suggests them again.
-- A row only hides a suggestion; it does not change any ledger entry or recurring rule.
CREATE TABLE dismissed_recurring_merchants (
    merchant_id TEXT PRIMARY KEY REFERENCES merchants(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
