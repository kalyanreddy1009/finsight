-- ============================================================================
-- STATEMENT DISCARD EVENT
-- ============================================================================
-- Adds STATEMENT_DISCARDED to the event types of the audit log. SQLite cannot change a CHECK in
-- place, so the table is rebuilt with every existing event kept. No table refers to audit_events.
CREATE TABLE audit_events_new (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'DEVICE_LOGIN', 'DEVICE_REVOKED', 'STATEMENT_UPLOADED', 'STATEMENT_COMMITTED', 'STATEMENT_DISCARDED',
        'AI_CLOUD_CONSENT_GRANTED', 'BACKUP_CREATED', 'BACKUP_RESTORED', 'PASSWORD_VAULT_UPDATED'
    )),
    actor_device_id TEXT REFERENCES devices(id),
    target_object_type TEXT NOT NULL,
    target_object_id TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
INSERT INTO audit_events_new (
    id, event_type, actor_device_id, target_object_type, target_object_id, metadata_json, created_at
)
SELECT id, event_type, actor_device_id, target_object_type, target_object_id, metadata_json, created_at
FROM audit_events ORDER BY rowid;
DROP TABLE audit_events;
ALTER TABLE audit_events_new RENAME TO audit_events;
