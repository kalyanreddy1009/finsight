-- ============================================================================
-- MONTHLY CATEGORY ROLLUPS, KEPT CURRENT AT POSTING
-- ============================================================================
-- monthly_category_rollups (0001) is written when an entry is posted. The trigger below runs on the
-- DRAFT -> POSTED update that every posting path ends with. Posted entries are frozen, so a row changes
-- only when a new entry posts. No app code deletes entries. The schema lets a provisional one be deleted,
-- so code that ever does that must also lower the row here. The rules match app/finance/category_rollups.py, which checks the table.
--   * An expense line is a line on an EXPENSE account that is a category's ledger account. A split
--     expense books only the owner's share there, so only that share counts.
--   * A REFUND, and a REVERSAL of a REFUND, adds minus its signed sum to refund_credit_minor.
--   * Any other entry adds its signed sum to gross_debit_minor, so reversing or correcting an expense
--     lowers it.
--   * reimbursement_credit_minor stays 0. The ledger books only the owner's share to a category. Money
--     owed by others goes to a separate account, so nothing credits this column.
--   * net_expense_minor is the signed sum, so net = gross - refund - reimbursement in every row.
--   * tx_count counts the posted entries that touch the category.

-- Backfill from entries already posted, with the same rules as the trigger. Existing rows are dropped
-- first, so the backfill cannot double count.
DELETE FROM monthly_category_rollups;

INSERT INTO monthly_category_rollups (year_month, category_id, gross_debit_minor, refund_credit_minor,
    reimbursement_credit_minor, net_expense_minor, tx_count)
SELECT year_month, category_id,
    SUM(CASE WHEN is_refund THEN 0 ELSE amount END),
    SUM(CASE WHEN is_refund THEN -amount ELSE 0 END),
    0,
    SUM(amount),
    COUNT(*)
FROM (
    SELECT substr(e.entry_date, 1, 7) AS year_month, c.id AS category_id,
        SUM(l.signed_amount_minor) AS amount,
        (e.entry_type = 'REFUND' OR (e.entry_type = 'REVERSAL' AND EXISTS (
            SELECT 1 FROM journal_entries r WHERE r.id = e.reverses_journal_entry_id AND r.entry_type = 'REFUND'
        ))) AS is_refund
    FROM journal_lines l
    JOIN journal_entries e ON e.id = l.journal_entry_id
    JOIN accounts a ON a.id = l.account_id
    JOIN categories c ON c.ledger_account_id = l.account_id
    WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE'
    GROUP BY e.id, c.id
)
GROUP BY year_month, category_id;

CREATE TRIGGER trg_category_rollup_on_post
AFTER UPDATE OF status ON journal_entries
WHEN OLD.status = 'DRAFT' AND NEW.status = 'POSTED'
BEGIN
    INSERT INTO monthly_category_rollups (year_month, category_id, gross_debit_minor, refund_credit_minor,
        reimbursement_credit_minor, net_expense_minor, tx_count)
    SELECT substr(NEW.entry_date, 1, 7), c.id,
        CASE WHEN (NEW.entry_type = 'REFUND' OR (NEW.entry_type = 'REVERSAL' AND EXISTS (
            SELECT 1 FROM journal_entries r WHERE r.id = NEW.reverses_journal_entry_id AND r.entry_type = 'REFUND'
        ))) THEN 0 ELSE SUM(l.signed_amount_minor) END,
        CASE WHEN (NEW.entry_type = 'REFUND' OR (NEW.entry_type = 'REVERSAL' AND EXISTS (
            SELECT 1 FROM journal_entries r WHERE r.id = NEW.reverses_journal_entry_id AND r.entry_type = 'REFUND'
        ))) THEN -SUM(l.signed_amount_minor) ELSE 0 END,
        0,
        SUM(l.signed_amount_minor),
        1
    FROM journal_lines l
    JOIN accounts a ON a.id = l.account_id
    JOIN categories c ON c.ledger_account_id = l.account_id
    WHERE l.journal_entry_id = NEW.id AND a.account_class = 'EXPENSE'
    GROUP BY c.id
    ON CONFLICT (year_month, category_id) DO UPDATE SET
        gross_debit_minor = gross_debit_minor + excluded.gross_debit_minor,
        refund_credit_minor = refund_credit_minor + excluded.refund_credit_minor,
        net_expense_minor = net_expense_minor + excluded.net_expense_minor,
        tx_count = tx_count + excluded.tx_count;
END;
