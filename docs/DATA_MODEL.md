# Storage and event contract

[Server SQL](../contracts/schema.sql) and [device SQL](../contracts/outbox.sql)
are executable SQLite reference schemas for new local databases. Use SQLite 3.38+
with JSON functions. Enable `PRAGMA foreign_keys = ON` on every server connection.
These scripts are initial definitions. Use migrations for an existing database.
The longer-term PostgreSQL/PostGIS deployment needs its own migrations and concurrency
tests. The OpenAPI file defines external objects, including fields computed by joins.

## Representation and relationships

Use lowercase hyphenated UUID text and validated RFC 3339 UTC strings ending in
`Z`, with optional 1–6 fractional digits. Preserve the exact observed timestamp
for signatures and retries. Compare timestamps as instants. Use the server clock
for commits, a client clock for observations and a single cutoff for each snapshot.
SQLite stores booleans as 0 or 1 and explanation lists as JSON arrays. Validate
wire types, nonempty fields, role, scope, node kind, ranges and references in the
service before writes. Foreign keys and checks provide additional constraints.

| Server tables | Keys, joins and meanings |
| --- | --- |
| `incidents`, `users` | One incident and role per user in this prototype. Unique username. A null password hash disables login |
| `nodes`, `roads` | Node kind selects village, depot or shelter fields. Map latitude and longitude to nested `location`. Edges are directed with integer metres. Reverse travel needs a separate edge |
| `sync_events` | Globally unique event ID, scoped actor, version, kind, two timestamps and SHA-256 digest. Successful receipt and origin of the matching record |
| `reports`, `road_reports` | Primary key equals event ID. Use the matching receipt for owner and observation time. Road observations preserve blocked and open reports separately from the current projection |
| `evidence_signals` | For this exercise all signals for one village address the claim that flood assistance is needed there. Source keys group related observations. Future multiple claims need an explicit claim ID |
| `report_analyses`, `village_assessments` | Versioned snapshots keyed by subject, cutoff and algorithm version. Read the latest eligible version at the requested cutoff. Null silent-zone reasons mean no flag |
| `demands`, `inventory` | One quantity by village/SKU and one balance by depot/SKU. SKU identifies a unit, never a person. This prototype has one depot per exercise |
| `reservations` | Client UUID, coordinator, optional assigned responder, immutable terms and status. Omit `responder_id` from JSON when null |
| `signing_keys`, `deliveries` | Public Ed25519 key bound to issuer. One verified proof per reservation. The receipt, key and assignment must share the issuer. Project algorithm `Ed25519` and verification status `verified` |
| `audit_log` | Append a row with actor, action, record ID, server time and appropriate reason in the same write transaction. Sequence orders entries. Never copy report bodies, signatures or credentials into this log |

The application must enforce **exactly one** matching domain record per receipt,
actor roles, node types, proof verification and audit completeness. SQLite does
not perform those checks on its own. Use plain inserts. Avoid replacement writes
that could bypass identity or lifecycle rules.

## Sync and recovery

**Device.** Store the `actor_id` and `incident_id` from the token response alongside
each event in the outbox. Keep the original event free of identity fields. Use
a random UUID per new event, schema version 1 and the original observation time.
Send 1–50 entries for the same principal, ordered by queue time then identifier.
Claim rows in a short local transaction, increment attempts and move `queued` to
`sending`. Requeue interrupted sends on restart. Retain the original body and ID
across connection loss, an incomplete response, server unavailability and token
renewal. Use bounded exponential backoff with jitter for transient errors. Pause
on authentication failure until the same principal can resume.

**Server.** Authenticate, scope and validate the entire batch before writes. Run
`validate_event_ids(events)` from [events.py](../contracts/events.py) after schema
validation. JSON Schema's `uniqueItems` only compares whole objects. Return
400 for malformed JSON, 401 for missing or invalid credentials, 403 for roles
outside the operation and 422 for invalid fields, unsupported versions or repeated
IDs inside a batch. Reject duplicate JSON member names before decoding into maps.
Use the shared `Error` shape, including an opaque request UUID and a details array.
Keep error messages free of private input. Use 404 for inaccessible or missing
individual resources and 409 for incompatible online state changes.

For admitted batches, process in request order, independently for each event.

1. Check allowed event kind and scope. Look up the globally unique receipt under
   a write transaction. Match incident, actor and full event digest. Return the
   original commit time on exact replay, even if the domain state has advanced.
   An ID collision returns conflict without revealing the earlier record.
2. For a fresh event validate business rules and references, insert the receipt,
   write the matching domain record and append audit. Roll back **the entire
   event** on failure. Only acknowledge after commit. If another writer wins a
   unique-key race, roll back and recheck the receipt.
3. Return HTTP 200 with exactly one ack per event when processing finishes.
   A 503 or lost response may follow earlier commits. Retrying the same IDs is
   safe under the receipt rule. Failed events create no success receipts.

| Ack | Fields and device action |
| --- | --- |
| `committed`, `replayed` | Original `committed_at`, null error. Mark `acknowledged` |
| `rejected` | Null commit time and `forbidden` for role/scope, `not_found` for missing reference or `validation_error` for invalid proof. Mark `needs_review` |
| `conflict` | Null commit time and `state_conflict` error for a changed event or incompatible state. Mark `needs_review` |

Match acks by event ID. Use `validate_event_ids(events, acks=acks)` to check
coverage and uniqueness before applying results. A corrected terminal item becomes a new event with a
fresh ID. Retain pending data until the outcome is known. The client queue is
separate from server records. Its SQL illustrates durable states for client
implementations, including those using browser storage.

## State and transaction rules

- **Reports** start at `received`. Coordinator triage advances to `triaged` then
  `resolved` with a reason. Repeating the target is a no-op. Skipping or reversing
  a state conflicts. A replay never restores old content or status.
- **Roads** retain every accepted observation. Update the projection from the
  latest observation time, preferring blocked on equal timestamps, then the
  lexicographically largest event ID. An older reopening cannot undo a newer
  closure. Exclude blocked edges. Return 404 for unknown endpoints. Equal known
  endpoints give a zero-length path. Disconnected endpoints give `unreachable`,
  empty IDs and null distance.
- **Recommendations** read an internally consistent snapshot. Treat demand as the
  requested total for the exercise. Subtract reserved and fulfilled units per village
  and SKU, floor at zero, and cap suggested totals by `on_hand - reserved`.
  Recommendations never change balances.
- **Reservation** uses the supplied ID. Look up prior terms and coordinator before
  testing stock. Return 200 with current state for an exact retry, 409 for changed
  terms or insufficient units, 404 for missing scoped resources. Creating a new
  reservation returns 201. An unassigned hold must be released and replaced for
  dispatch. No partial fulfillment in v1.
- **Release or delivery** is terminal. Release twice returns the same released
  row. A different delivery for a closed reservation or release after fulfillment
  conflicts. Use a write transaction such as `BEGIN IMMEDIATE` in SQLite. Recheck
  assignment, key and state in that transaction. The SQL triggers below own the
  stock changes. **Do not increment or decrement balances again in the handler.**

| Write for quantity q | Change in on-hand | Change in reserved |
| --- | --- | --- |
| Insert reserved row | 0 | +q |
| Change reserved to released | 0 | −q |
| Insert verified delivery, which marks fulfilled | −q | −q |
| Retry or rollback | 0 | 0 |

## Canonical bytes and delivery verification

[events.py](../contracts/events.py) is the reference encoder for already validated
v1 events. Use integer `1` for schema version. Object member names are ASCII.
Serialize recursively sorted keys as compact UTF-8 JSON, no whitespace or BOM,
no Unicode normalization, no ASCII escaping of non-ASCII text, and no final newline.
Use JSON escaping as in the reference encoder. Keep string content and timestamp
precision unchanged. The replay fingerprint is lowercase hexadecimal SHA-256 of
the entire event including the signature. Compare actor and incident separately.

For a delivery, reconstruct the unsigned event by omitting only `payload.signature`
and adding the authenticated responder's UUID as top-level `issuer_id`. Prefix
the canonical bytes with ASCII `ResiliNet.delivery.v1` followed by **one LF byte**.
Sign those bytes directly with Ed25519. Encode the 64-byte signature and 32-byte
raw public key as unpadded base64url. Validate lengths and canonical encoding.

The server must check that the reservation is currently reserved for that
responder, the registry key belongs to them and is unrevoked at acceptance, and
the signature verifies. Reject invalid proofs without moving stock. No private
key belongs in the database or fixture. For local verification reconstruct the
same event from the delivery response using `id` as `event_id`, version 1 and kind
`delivery.recorded`. Obtain the public key through a trusted registry. Unknown
or stale trust information leaves verification pending. Never trust a key solely
because it was included with a QR code.

The OpenAPI **delivery** event, `getDelivery` and `getSigningKey` examples are one
test vector. [The vector test](../backend/tests/test_contract.py) verifies it and
checks tampering. Reuse these bytes for cross-client tests.
