-- ============================================================================
-- SPLIT REQUEST HASH
-- ============================================================================
-- A retried split expense is replayed only when it matches the request as first posted. Split rows and the
-- category can both be edited after creation, so the posted request is fingerprinted and the fingerprint is
-- compared on retry. Entries posted before this migration, and unsplit entries, stay NULL and keep the old rules.
ALTER TABLE journal_entries ADD COLUMN split_request_hash TEXT;

-- The fingerprint is fixed once posted, so the frozen-entry trigger from 0009 is recreated to cover it.
DROP TRIGGER trg_journal_entry_posted_is_frozen;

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
          OR NEW.split_request_hash IS NOT OLD.split_request_hash
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: Fields of a posted journal entry cannot be changed.')
        WHEN NEW.is_provisional IS NOT OLD.is_provisional
          AND NOT (OLD.is_provisional = 1 AND NEW.is_provisional = 0)
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: A posted entry can only change from provisional to committed.')
        WHEN NEW.source_statement_id IS NOT OLD.source_statement_id AND OLD.is_provisional = 0
        THEN RAISE(ABORT, 'IMMUTABILITY_ERROR: source_statement_id of a committed entry cannot be changed.')
    END;
END;
