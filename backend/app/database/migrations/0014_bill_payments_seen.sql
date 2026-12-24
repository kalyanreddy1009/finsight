-- ============================================================================
-- BILL PAYMENTS SEEN
-- ============================================================================
-- When the owner last edited or marked a bill paid, as a transactions.created_at value. A payment recorded
-- at or before that moment no longer settles the merchant's bills, so a wrong match undoes itself.
-- NULL means every payment may count.
ALTER TABLE recurring_rules ADD COLUMN payments_seen_until TEXT;
