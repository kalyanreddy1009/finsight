-- Transfer matching, reversal pairing, card EMI detection and credit-card balance provenance.

-- Where a statement's opening/closing balance came from:
--   STATEMENT     taken from the file (balance column) or a non-card account
--   USER_SUPPLIED opening/closing outstanding typed in at upload (credit cards)
--   UNVERIFIED    credit card with no balance column and no supplied outstanding
ALTER TABLE statements ADD COLUMN balance_source TEXT NOT NULL DEFAULT 'STATEMENT'
    CHECK (balance_source IN ('STATEMENT', 'USER_SUPPLIED', 'UNVERIFIED'));

-- NONE        no transfer signal
-- SUGGESTED   a possible transfer the user must accept (or reject)
-- AUTO        paired automatically; posts as a transfer on commit
-- CONFIRMED   the user accepted the suggestion or picked the target account
-- REJECTED    the user said "not a transfer"; posts as expense/income
ALTER TABLE statement_rows ADD COLUMN transfer_status TEXT NOT NULL DEFAULT 'NONE'
    CHECK (transfer_status IN ('NONE', 'SUGGESTED', 'AUTO', 'CONFIRMED', 'REJECTED'));
ALTER TABLE statement_rows ADD COLUMN transfer_account_id TEXT REFERENCES accounts(id);
-- Committed transaction this row was paired with (an expense/income to replace, or a booked transfer).
ALTER TABLE statement_rows ADD COLUMN transfer_counterpart_tx_id TEXT REFERENCES transactions(id);
ALTER TABLE statement_rows ADD COLUMN transfer_score INTEGER;
-- JSON array of machine-readable reason codes, e.g. ["AMOUNT_EXACT","DATE_GAP_1","LAST4"].
ALTER TABLE statement_rows ADD COLUMN transfer_reasons TEXT;

-- ORIGINAL: a debit later cancelled by a failed/reversed-payment credit; REVERSAL: that credit.
ALTER TABLE statement_rows ADD COLUMN reversal_role TEXT
    CHECK (reversal_role IS NULL OR reversal_role IN ('ORIGINAL', 'REVERSAL'));

-- Credit-card EMI structure of the row, when known; NULL otherwise.
ALTER TABLE statement_rows ADD COLUMN emi_kind TEXT
    CHECK (emi_kind IS NULL OR emi_kind IN ('CONVERSION', 'PRINCIPAL', 'INTEREST', 'FEE'));

-- Free-text hint shown in the review ("possible loan EMI", cashback credit, ambiguous EMI row, ...).
ALTER TABLE statement_rows ADD COLUMN review_hint TEXT;
