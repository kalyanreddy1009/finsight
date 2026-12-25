-- ============================================================================
-- STATEMENT ACCOUNT NUMBERS
-- ============================================================================
-- account_number_masked is the number as the statement printed it, kept until the statement is
-- committed. An account gets its number from a committed statement, never from an upload that a
-- person may still refuse, so a wrong choice cannot stick. Existing statements have none, so the
-- default NULL keeps them as they are.
ALTER TABLE statements ADD COLUMN account_number_masked TEXT;
