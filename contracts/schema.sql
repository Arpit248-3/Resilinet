-- SQLite reference for a new, empty development database. See docs/DATA_MODEL.md.
PRAGMA foreign_keys = ON;

CREATE TABLE incidents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
) STRICT;

-- One incident and role per account in the prototype. NULL hash disables login.
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    role TEXT NOT NULL CHECK (role IN ('citizen', 'responder', 'coordinator', 'auditor')),
    UNIQUE (incident_id, id)
) STRICT;

CREATE TABLE nodes (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    kind TEXT NOT NULL CHECK (kind IN ('village', 'depot', 'shelter')),
    name TEXT NOT NULL,
    latitude REAL NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    population_estimate INTEGER CHECK (population_estimate > 0),
    hazard_severity REAL CHECK (hazard_severity BETWEEN 0 AND 1),
    connectivity_estimate REAL CHECK (connectivity_estimate BETWEEN 0 AND 1),
    capacity INTEGER CHECK (capacity > 0),
    CHECK ((kind = 'village') = (population_estimate IS NOT NULL)),
    CHECK ((kind = 'village') = (hazard_severity IS NOT NULL)),
    CHECK ((kind = 'village') = (connectivity_estimate IS NOT NULL)),
    CHECK ((kind = 'shelter') = (capacity IS NOT NULL)),
    UNIQUE (incident_id, id)
) STRICT;

CREATE TABLE roads (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    source_node_id TEXT NOT NULL,
    destination_node_id TEXT NOT NULL,
    distance_m INTEGER NOT NULL CHECK (distance_m > 0),
    hazard_severity REAL NOT NULL CHECK (hazard_severity BETWEEN 0 AND 1),
    blocked INTEGER NOT NULL CHECK (blocked IN (0, 1)),
    CHECK (source_node_id <> destination_node_id),
    FOREIGN KEY (incident_id, source_node_id) REFERENCES nodes(incident_id, id),
    FOREIGN KEY (incident_id, destination_node_id) REFERENCES nodes(incident_id, id),
    UNIQUE (incident_id, id)
) STRICT;

-- Durable receipts exist only for committed events. Each child reuses event_id as id.
CREATE TABLE sync_events (
    event_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('report.created', 'road.status_reported', 'delivery.recorded')),
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    observed_at TEXT NOT NULL,
    committed_at TEXT NOT NULL,
    event_sha256 TEXT NOT NULL CHECK (length(event_sha256) = 64 AND event_sha256 NOT GLOB '*[^0-9a-f]*'),
    FOREIGN KEY (incident_id, actor_id) REFERENCES users(incident_id, id),
    UNIQUE (incident_id, event_id),
    UNIQUE (incident_id, event_id, actor_id)
) STRICT;

CREATE TRIGGER keep_receipt BEFORE UPDATE ON sync_events
BEGIN SELECT RAISE(ABORT, 'immutable receipt'); END;
CREATE TRIGGER retain_receipt BEFORE DELETE ON sync_events
BEGIN SELECT RAISE(ABORT, 'immutable receipt'); END;

CREATE TABLE reports (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    village_id TEXT NOT NULL,
    text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 4000),
    locale TEXT NOT NULL CHECK (length(locale) BETWEEN 2 AND 35),
    status TEXT NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'triaged', 'resolved')),
    FOREIGN KEY (incident_id, id) REFERENCES sync_events(incident_id, event_id),
    FOREIGN KEY (incident_id, village_id) REFERENCES nodes(incident_id, id)
) STRICT;
CREATE INDEX reports_by_village ON reports(incident_id, village_id, status);

CREATE TRIGGER triage_order BEFORE UPDATE OF status ON reports
WHEN NEW.status <> OLD.status AND NOT (
    (OLD.status = 'received' AND NEW.status = 'triaged') OR
    (OLD.status = 'triaged' AND NEW.status = 'resolved')
)
BEGIN SELECT RAISE(ABORT, 'invalid triage transition'); END;

CREATE TABLE road_reports (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    road_id TEXT NOT NULL,
    blocked INTEGER NOT NULL CHECK (blocked IN (0, 1)),
    reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    FOREIGN KEY (incident_id, id) REFERENCES sync_events(incident_id, event_id),
    FOREIGN KEY (incident_id, road_id) REFERENCES roads(incident_id, id)
) STRICT;
CREATE INDEX observations_by_road ON road_reports(incident_id, road_id);

CREATE TABLE evidence_signals (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    village_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('citizen', 'field_team', 'hazard_feed')),
    independent_source_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    supports_claim INTEGER NOT NULL CHECK (supports_claim IN (0, 1)),
    FOREIGN KEY (incident_id, village_id) REFERENCES nodes(incident_id, id)
) STRICT;
CREATE INDEX evidence_by_village ON evidence_signals(incident_id, village_id, observed_at);

CREATE TABLE report_analyses (
    report_id TEXT NOT NULL REFERENCES reports(id),
    algorithm_version TEXT NOT NULL,
    as_of TEXT NOT NULL,
    needs TEXT NOT NULL CHECK (json_type(needs) = 'array'),
    urgency_signal REAL NOT NULL CHECK (urgency_signal BETWEEN 0 AND 1),
    people_estimate INTEGER CHECK (people_estimate >= 0),
    reasons TEXT NOT NULL CHECK (json_type(reasons) = 'array'),
    PRIMARY KEY (report_id, as_of, algorithm_version)
) STRICT;

CREATE TABLE village_assessments (
    incident_id TEXT NOT NULL,
    village_id TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    as_of TEXT NOT NULL,
    evidence_confidence REAL NOT NULL CHECK (evidence_confidence BETWEEN 0 AND 1),
    evidence_reasons TEXT NOT NULL CHECK (json_type(evidence_reasons) = 'array'),
    need_priority REAL NOT NULL CHECK (need_priority BETWEEN 0 AND 1),
    priority_reasons TEXT NOT NULL CHECK (json_type(priority_reasons) = 'array'),
    silent_zone_reasons TEXT CHECK (json_type(silent_zone_reasons) = 'array'),
    PRIMARY KEY (incident_id, village_id, as_of, algorithm_version),
    FOREIGN KEY (incident_id, village_id) REFERENCES nodes(incident_id, id)
) STRICT;

CREATE TABLE demands (
    incident_id TEXT NOT NULL,
    village_id TEXT NOT NULL,
    sku TEXT NOT NULL CHECK (length(sku) > 0),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (incident_id, village_id, sku),
    FOREIGN KEY (incident_id, village_id) REFERENCES nodes(incident_id, id)
) STRICT;

CREATE TABLE inventory (
    incident_id TEXT NOT NULL,
    depot_id TEXT NOT NULL,
    sku TEXT NOT NULL CHECK (length(sku) > 0),
    on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved BETWEEN 0 AND on_hand),
    PRIMARY KEY (incident_id, depot_id, sku),
    FOREIGN KEY (incident_id, depot_id) REFERENCES nodes(incident_id, id)
) STRICT;

CREATE TABLE reservations (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    coordinator_id TEXT NOT NULL,
    responder_id TEXT,
    depot_id TEXT NOT NULL,
    village_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    status TEXT NOT NULL DEFAULT 'reserved' CHECK (status IN ('reserved', 'released', 'fulfilled')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id, coordinator_id) REFERENCES users(incident_id, id),
    FOREIGN KEY (incident_id, responder_id) REFERENCES users(incident_id, id),
    FOREIGN KEY (incident_id, village_id) REFERENCES nodes(incident_id, id),
    FOREIGN KEY (incident_id, depot_id, sku) REFERENCES inventory(incident_id, depot_id, sku),
    UNIQUE (incident_id, id, responder_id)
) STRICT;
CREATE INDEX assignments ON reservations(incident_id, status, responder_id);

CREATE TABLE signing_keys (
    id TEXT PRIMARY KEY,
    issuer_id TEXT NOT NULL REFERENCES users(id),
    public_key TEXT NOT NULL UNIQUE CHECK (length(public_key) = 43),
    revoked_at TEXT,
    UNIQUE (id, issuer_id)
) STRICT;

-- The application must verify the proof before inserting. A row means verified.
CREATE TABLE deliveries (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    reservation_id TEXT NOT NULL UNIQUE,
    issuer_id TEXT NOT NULL,
    key_id TEXT NOT NULL,
    signature TEXT NOT NULL CHECK (length(signature) = 86),
    FOREIGN KEY (incident_id, id, issuer_id) REFERENCES sync_events(incident_id, event_id, actor_id),
    FOREIGN KEY (incident_id, reservation_id, issuer_id) REFERENCES reservations(incident_id, id, responder_id),
    FOREIGN KEY (key_id, issuer_id) REFERENCES signing_keys(id, issuer_id)
) STRICT;

-- In this schema only these triggers change stock for reservations.
CREATE TRIGGER reserve_stock AFTER INSERT ON reservations
BEGIN
    SELECT RAISE(ABORT, 'expected reserved') WHERE NEW.status <> 'reserved';
    UPDATE inventory SET reserved = reserved + NEW.quantity
      WHERE incident_id = NEW.incident_id AND depot_id = NEW.depot_id AND sku = NEW.sku
        AND on_hand - reserved >= NEW.quantity;
    SELECT RAISE(ABORT, 'stock unavailable') WHERE changes() <> 1;
END;

CREATE TRIGGER freeze_reservation BEFORE UPDATE OF
    id, incident_id, coordinator_id, responder_id, depot_id, village_id, sku, quantity, reason, created_at
ON reservations
BEGIN SELECT RAISE(ABORT, 'immutable reservation terms'); END;
CREATE TRIGGER retain_reservation BEFORE DELETE ON reservations
BEGIN SELECT RAISE(ABORT, 'release instead of deleting'); END;

CREATE TRIGGER finalize_reservation AFTER UPDATE OF status ON reservations
WHEN NEW.status <> OLD.status
BEGIN
    SELECT RAISE(ABORT, 'reservation closed') WHERE OLD.status <> 'reserved';
    SELECT RAISE(ABORT, 'missing delivery') WHERE NEW.status = 'fulfilled'
      AND NOT EXISTS (SELECT 1 FROM deliveries WHERE reservation_id = NEW.id);
    UPDATE inventory SET reserved = reserved - NEW.quantity,
        on_hand = on_hand - CASE WHEN NEW.status = 'fulfilled' THEN NEW.quantity ELSE 0 END
      WHERE incident_id = NEW.incident_id AND depot_id = NEW.depot_id AND sku = NEW.sku;
END;

CREATE TRIGGER fulfill_on_delivery AFTER INSERT ON deliveries
BEGIN
    UPDATE reservations SET status = 'fulfilled'
      WHERE id = NEW.reservation_id AND status = 'reserved';
    SELECT RAISE(ABORT, 'reservation closed') WHERE changes() <> 1;
END;
CREATE TRIGGER keep_delivery BEFORE UPDATE ON deliveries
BEGIN SELECT RAISE(ABORT, 'immutable delivery'); END;
CREATE TRIGGER retain_delivery BEFORE DELETE ON deliveries
BEGIN SELECT RAISE(ABORT, 'immutable delivery'); END;

CREATE TABLE audit_log (
    sequence INTEGER PRIMARY KEY,
    incident_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    record_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    reason TEXT,
    FOREIGN KEY (incident_id, actor_id) REFERENCES users(incident_id, id)
) STRICT;
CREATE INDEX audit_by_record ON audit_log(incident_id, record_id, sequence);
CREATE TRIGGER keep_audit BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'append-only audit'); END;
CREATE TRIGGER retain_audit BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'append-only audit'); END;
