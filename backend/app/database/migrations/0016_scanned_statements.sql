-- ============================================================================
-- SCANNED STATEMENTS
-- ============================================================================
-- read_from_scan marks a statement whose rows were recognised from an image by text recognition.
-- Recognition can misread dates and descriptions, so the pipeline never auto-approves its rows, and
-- its layout never becomes the known layout for later PDFs. Existing statements were all read from
-- their files, so the default 0 keeps them as they are.
ALTER TABLE statements ADD COLUMN read_from_scan INTEGER NOT NULL DEFAULT 0 CHECK (read_from_scan IN (0, 1));
