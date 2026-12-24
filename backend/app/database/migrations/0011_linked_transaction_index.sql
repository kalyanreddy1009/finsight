-- ============================================================================
-- LINKED TRANSACTION INDEX
-- ============================================================================
-- Refunds are found through the transaction they are linked to. The tax totals look them up once per tagged
-- row, so without this index every lookup reads the whole transactions table.
CREATE INDEX idx_transactions_linked ON transactions(linked_transaction_id)
    WHERE linked_transaction_id IS NOT NULL;
