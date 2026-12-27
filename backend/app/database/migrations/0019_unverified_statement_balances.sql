-- ============================================================================
-- UNVERIFIED STATEMENT BALANCES
-- ============================================================================
-- A CSV whose last row states no balance has no stated closing balance, so FinSight computed the
-- closing figure from the rows and could not check that every row is present. Such statements are
-- marked UNVERIFIED. Only CSV statements are changed: PDF statements state their own balances.
-- The rule matches the parser: the row with the highest row_index decides. Existing snapshots stay.
UPDATE statements
SET balance_source = 'UNVERIFIED'
WHERE balance_source = 'STATEMENT'
  AND statement_kind = 'CSV'
  AND EXISTS (SELECT 1 FROM statement_rows r WHERE r.statement_id = statements.id)
  AND (
      SELECT r.stated_balance_minor FROM statement_rows r
      WHERE r.statement_id = statements.id
      ORDER BY r.row_index DESC
      LIMIT 1
  ) IS NULL;
