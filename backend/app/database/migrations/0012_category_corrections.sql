-- ============================================================================
-- CATEGORY CORRECTIONS
-- ============================================================================
-- A log of the owner's category corrections, one row per transaction. A higher id is a newer
-- correction, and a transaction corrected again moves to the newest position. taught_default marks a
-- correction that set its merchant's default, so a mis-tap can be undone. A statement row whose category
-- was changed on review carries category_corrected until its transaction is committed.
CREATE TABLE category_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(id),
    taught_default INTEGER NOT NULL DEFAULT 0 CHECK (taught_default IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

ALTER TABLE statement_rows ADD COLUMN category_corrected INTEGER NOT NULL DEFAULT 0
    CHECK (category_corrected IN (0, 1));

-- Backfill: every EXPENSE recategorised before this log existed, ordered by its latest adjustment.
-- No merchant default is changed here.
INSERT INTO category_corrections (transaction_id)
SELECT t.id FROM journal_entries e
JOIN transactions t ON t.id = e.adjusts_transaction_id
WHERE t.transaction_type = 'EXPENSE' AND e.idempotency_key LIKE 'recategorize:%'
GROUP BY t.id
ORDER BY MAX(e.rowid);
