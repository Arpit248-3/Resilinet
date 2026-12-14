-- Separate device-local SQLite reference. Never install on the server.
CREATE TABLE outbox (
    event_id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    event_json TEXT NOT NULL CHECK (json_extract(event_json, '$.event_id') IS event_id),
    state TEXT NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'sending', 'acknowledged', 'needs_review')),
    queued_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TEXT,
    committed_at TEXT,
    error_code TEXT,
    CHECK ((state = 'acknowledged') = (committed_at IS NOT NULL)),
    CHECK (state <> 'needs_review' OR error_code IS NOT NULL)
) STRICT;
CREATE INDEX ready_to_send ON outbox(actor_id, incident_id, state, next_attempt_at, queued_at);

CREATE TRIGGER freeze_event BEFORE UPDATE OF event_id, actor_id, incident_id, event_json ON outbox
BEGIN SELECT RAISE(ABORT, 'use a new event ID for edits'); END;

CREATE TRIGGER queue_order BEFORE UPDATE OF state ON outbox
WHEN NEW.state <> OLD.state AND NOT (
    (OLD.state = 'queued' AND NEW.state = 'sending') OR
    (OLD.state = 'sending' AND NEW.state IN ('queued', 'acknowledged', 'needs_review'))
)
BEGIN SELECT RAISE(ABORT, 'invalid queue transition'); END;
