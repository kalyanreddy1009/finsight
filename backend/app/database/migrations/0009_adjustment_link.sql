-- ============================================================================
-- ADJUSTMENT LINK
-- ============================================================================
-- A category or split edit posts an adjustment entry with no transaction row of its own. Linking the
-- entry to the transaction it adjusts lets merchant totals follow the edit. Existing entries stay NULL.
ALTER TABLE journal_entries ADD COLUMN adjusts_transaction_id TEXT REFERENCES transactions(id);

CREATE INDEX idx_journal_entries_adjusts ON journal_entries(adjusts_transaction_id)
    WHERE adjusts_transaction_id IS NOT NULL;
