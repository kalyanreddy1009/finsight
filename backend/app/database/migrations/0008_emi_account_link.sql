-- ============================================================================
-- CARD EMI ACCOUNT LINK
-- ============================================================================
-- A card's EMI loan account is linked to the card by id, so renaming either account keeps the link.
ALTER TABLE accounts ADD COLUMN emi_card_id TEXT REFERENCES accounts(id);

-- Backfill by the old name rule: "<card name> EMI" is the EMI account of the card with that name.
-- Per EMI name, only the earliest EMI account (created_at, id) is linked, to its earliest matching card.
UPDATE accounts SET emi_card_id = (
    SELECT c.id FROM accounts c
    WHERE c.name = substr(accounts.name, 1, length(accounts.name) - length(' EMI'))
      AND c.account_subtype = 'CREDIT_CARD'
    ORDER BY c.created_at, c.id
    LIMIT 1
)
WHERE account_class = 'LIABILITY' AND account_subtype = 'LOAN_PERSONAL' AND name LIKE '% EMI'
  AND id = (
    SELECT e.id FROM accounts e
    WHERE e.name = accounts.name AND e.account_class = 'LIABILITY' AND e.account_subtype = 'LOAN_PERSONAL'
    ORDER BY e.created_at, e.id
    LIMIT 1
);

CREATE UNIQUE INDEX idx_accounts_emi_card ON accounts(emi_card_id) WHERE emi_card_id IS NOT NULL;
