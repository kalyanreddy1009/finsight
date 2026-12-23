-- ============================================================================
-- ADJUSTMENT LINK
-- ============================================================================
-- A category or split edit posts an adjustment entry with no transaction row of its own. Linking the
-- entry to the transaction it adjusts lets merchant totals follow the edit. Existing category edits are
-- linked from their idempotency key, "recategorize:<transaction id>:<version>"; other entries stay NULL.
ALTER TABLE journal_entries ADD COLUMN adjusts_transaction_id TEXT REFERENCES transactions(id);

CREATE INDEX idx_journal_entries_adjusts ON journal_entries(adjusts_transaction_id)
    WHERE adjusts_transaction_id IS NOT NULL;

-- The link is fixed once posted, so the frozen-entry trigger from 0001 is recreated to cover it.
DROP TRIGGER trg_journal_entry_posted_is_frozen;

UPDATE journal_entries SET adjusts_transaction_id = substr(idempotency_key, length('recategorize:') + 1, 36)
WHERE idempotency_key LIKE 'recategorize:%'
  AND substr(idempotency_key, length('recategorize:') + 1, 36) IN (SELECT id FROM transactions);

-- A POSTED entry is frozen. The only permitted change is upgrading a provisional entry in place
-- (is_provisional 1 -> 0), optionally setting source_statement_id in the same UPDATE.
CREATE TRIGGER trg_journal_entry_posted_is_frozen
BEFORE UPDATE ON journal_entries
WHEN OLD.status = 'POSTED'
BEGIN
    SELECT CASE
        WHEN NEW.id IS NOT OLD.id
          OR NEW.entry_date IS NOT OLD.entry_date
          OR NEW.entry_type IS NOT OLD.entry_type
          OR NEW.reverses_journal_entry_id IS NOT OLD.reverses_journal_entry_id
          OR NEW.idempotency_key IS NOT OLD.idempotency_key
          OR NEW.created_at IS NOT OLD.created_at
          OR NEW.adjusts_transaction_id IS NOT OLD.adjusts_transaction_id
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: Fields of a posted journal entry cannot be changed.')
        WHEN NEW.is_provisional IS NOT OLD.is_provisional
          AND NOT (OLD.is_provisional = 1 AND NEW.is_provisional = 0)
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: A posted entry can only change from provisional to committed.')
        WHEN NEW.source_statement_id IS NOT OLD.source_statement_id AND OLD.is_provisional = 0
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: source_statement_id of a committed entry cannot be changed.')
    END;
END;
