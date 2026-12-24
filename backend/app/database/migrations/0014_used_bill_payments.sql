-- ============================================================================
-- USED BILL PAYMENTS
-- ============================================================================
-- A payment listed here has already moved a bill's stored date, or was rejected by the owner, and never
-- settles any bill again. rule_id is the bill it settled; it becomes NULL when that bill is deleted.
CREATE TABLE used_bill_payments (
    transaction_id TEXT PRIMARY KEY REFERENCES transactions(id),
    rule_id TEXT REFERENCES recurring_rules(id) ON DELETE SET NULL,
    used_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
