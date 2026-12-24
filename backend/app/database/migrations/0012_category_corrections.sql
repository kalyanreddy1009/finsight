-- ============================================================================
-- CATEGORY CORRECTIONS
-- ============================================================================
-- A log of the owner's category corrections, one row per transaction. A higher id is a newer
-- correction, and a transaction corrected again moves to the newest position. taught_category_id is the
-- category this correction set as its merchant's default (NULL when it set none), so a mis-tap can be
-- undone. A statement row keeps original_category_id, the category the importer suggested, from its
-- first change on review until its transaction is committed; NULL means the row was never changed.
CREATE TABLE category_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(id),
    taught_category_id TEXT REFERENCES categories(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

ALTER TABLE statement_rows ADD COLUMN original_category_id TEXT REFERENCES categories(id);

-- Backfill: every EXPENSE recategorised before this log existed, ordered by its latest adjustment.
-- No merchant default is changed here, and no correction taught one.
INSERT INTO category_corrections (transaction_id)
SELECT t.id FROM journal_entries e
JOIN transactions t ON t.id = e.adjusts_transaction_id
WHERE t.transaction_type = 'EXPENSE' AND e.idempotency_key LIKE 'recategorize:%'
GROUP BY t.id
ORDER BY MAX(e.rowid);
