# Himanshu · Backend and resilience

**Start with report sync and retrieval.** Use a fresh local fixture, a scoped
test principal and the existing Python doubles. Development can begin without
Arpit’s UI or algorithms. Only `GET /api/v1/health` runs today. The tasks below
describe work to implement.

## Windows startup

Run in PowerShell at the repository root. Verify that `python --version` shows
3.11.x. Skip the first two setup commands below if the locked environment exists.
No activation script is needed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 -m openapi_spec_validator contracts/openapi.yaml
.\.venv\Scripts\python.exe -m datasets.seed
.\.venv\Scripts\python.exe -m pytest -q -W error
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health` in a second PowerShell
window. Expect status `ok`. Stop Uvicorn with Ctrl+C. For manual SQL work, run
`.\.venv\Scripts\python.exe -m datasets.seed flood-dev.db` once. A new filename
is required for a fresh copy. The scaffold does not connect to this file.
For a focused check of the current API and SQL fixtures, run
`.\.venv\Scripts\python.exe -m pytest -q -W error backend/tests/test_contract.py backend/tests/test_storage.py`.

## Owned files and dependencies

| Responsibility | Paths |
| --- | --- |
| All of `backend/`, including FastAPI, auth, database, server sync, idempotency, inventory and delivery verification | `backend/__init__.py`, `backend/main.py`, `backend/requirements.in`, `backend/requirements.lock.txt` |
| All backend tests and doubles | `backend/tests/__init__.py`, `backend/tests/conftest.py`, `backend/tests/doubles.py`, `backend/tests/test_contract.py`, `backend/tests/test_interfaces.py`, `backend/tests/test_storage.py` |
| Server database design and backend guides | `contracts/schema.sql` and `docs/DATA_MODEL.md` under shared review, `docs/HIMANSHU_HANDOFF.md` and `docs/BACKEND_HANDOFF.md` |
| Proposed paths for the first implementation | `backend/db.py`, `backend/dependencies.py`, `backend/errors.py`, `backend/routers/`, `backend/services/`, `backend/tests/test_sync.py`, `backend/tests/test_reports.py` |

**Both Arpit and Himanshu must agree before any shared contract change.**
This includes `contracts/`, both Python `interfaces.py` files, the storage rules
and [fixture formats and expectations](../datasets/README.md). Keep the seed
importer compatible with SQL. [Arpit](ARPIT_HANDOFF.md) owns the frontend,
device queue, simulation, algorithms and end-to-end tests. His
[outbox reference](../contracts/outbox.sql) belongs on the device only.
Pin any new direct dependency and update the lock together.

## Integration contracts

Use [OpenAPI 3.1](../contracts/openapi.yaml) for the planned `/api/v1` routes,
including each operation’s roles, error responses and examples. Use the
[storage contract](DATA_MODEL.md) for transactions and signature bytes.
Preserve lowercase UUIDs and the original UTC timestamp ending in `Z` when
hashing an event. Convert to Python UUIDs and aware datetimes at the adapter
boundary. Return tuples as JSON arrays. The two interface modules take no
database connections or HTTP types.

| Existing function or method | Backend responsibility |
| --- | --- |
| [`load_flood() -> tuple[dict, dict]`, `seed(db: sqlite3.Connection) -> None`](../datasets/seed.py) | Load the scenario and context, or initialize a fresh database for a test |
| [`validate_event_ids(events, *, acks=None) -> None`](../contracts/events.py) | Check unique IDs after validating the batch. In tests supply `acks=` to check complete response coverage |
| `event_digest(event: dict) -> str` | Persist the canonical SHA-256 hex digest alongside the authenticated actor and incident |
| `delivery_message(event: dict, *, issuer_id: str) -> bytes` | Verify the Ed25519 signature using the authenticated responder and trusted registry key |
| [`analyze_sos`, `assess_evidence`](../intelligence/interfaces.py) | Pass `SosInput` or signals for one claim and keyword `as_of`. Map analysis and confidence to separate fields |
| [`calculate_priority`, `detect_silent_zones`, `recommend_allocations`, `calculate_route`](../decision_engine/interfaces.py) | Build typed inputs from one snapshot. Add cutoff and algorithm version where required by the response |

See the [six exact signatures](ARPIT_HANDOFF.md#python-integration-contracts) and
[mapping tests](../backend/tests/test_interfaces.py). Keep [doubles](../backend/tests/doubles.py)
in test overrides only. The server owns authorization and transaction outcomes.

## First implementation and acceptance

1. **Database and identity.** Give each request its own connection. For local
   SQLAlchemy use `sqlite:///flood-dev.db` and enable `PRAGMA foreign_keys = ON`
   on every connection. Inject a UTC clock and a verified principal with actor ID,
   incident ID and role. Default to denied access until authentication exists.
   Override identity only in tests. Use the `db_path` pytest fixture for worker
   connections, `db` for same-thread SQL. Close connections before teardown.
2. **Sync admission.** Implement `POST /api/v1/sync/events` for `report.created`
   first. Validate the complete `SyncBatch`, then call `validate_event_ids(events)`
   before writes. Cover malformed JSON (400), invalid identity (401), forbidden
   operation (403) and invalid envelopes or repeated IDs (422). Assert zero writes
   for each. Use the contract's `Error` shape instead of FastAPI's default detail.
3. **Write and retry.** Process events in order. Each receipt, report and audit
   entry commits in a single transaction. Use `event_digest` on the original validated
   event and compare actor and incident separately. Roll back a failed event as a
   unit. Return one ack per ID. A dropped response followed by a retry must leave
   exactly one row of each kind and the original commit time.
4. **Read and triage.** Implement `GET /api/v1/reports/{id}` and coordinator-only
   `PATCH /api/v1/reports/{id}/triage`. An unrelated citizen or another incident
   gets 404. Test received → triaged → resolved, repeated target as a no-op, and
   a 409 for skipped or reversed transitions. Replaying creation preserves triage.

**First acceptance case.** Load [sync-mixed.json](../contracts/examples/sync-mixed.json)
against a fresh seed. Override the principal with the fixture citizen and use
`server_time` for the test clock. Send only `request` and compare with `response`
by event ID, allowing the service to generate a request UUID. Expect HTTP 200.

| Event suffix | First attempt | Exact retry |
| --- | --- | --- |
| 101 | replayed | replayed |
| 102 | conflict | conflict |
| 104 | committed | replayed |
| 105 | rejected | rejected |

After both requests expect **4 reports, 6 receipts and 7 audit rows** in total.
No analysis service should run inside a write transaction. Keep the new report
readable if enrichment fails. Add handler tests before marking these routes live.

## Subsequent work and acceptance

| Next work | Contract and expected behavior |
| --- | --- |
| Authentication | `createToken` returns the actor, incident, role and expiring bearer token. Test disabled accounts and expired tokens. All seeded users have disabled logins |
| Road sync and snapshot | Apply latest observations per the [ordering rules](DATA_MODEL.md#state-and-transaction-rules). `getIncidentSnapshot` includes all five villages, both other nodes and empty advisory arrays when unavailable |
| Decision adapters | Inject [Intelligence](../intelligence/interfaces.py) and [DecisionEngine](../decision_engine/interfaces.py). `recommendAllocations` changes no stock. `calculateRoute` excludes blocked roads. Return 503 when required computation is unavailable |
| Inventory | `reserveInventory`, `listActiveReservations` and `releaseInventory` respect assignment, stock and retries. Two competing reservations cannot oversell. The SQL triggers apply stock deltas once |
| Proof | For `delivery.recorded`, verify the assigned issuer, key status and canonical bytes before insertion. Test `getDelivery` and `getSigningKey`, modified data, revocation, replay and a release race. One valid five-pack delivery leaves 13 on hand and zero reserved |

Use the [backend examples](BACKEND_HANDOFF.md) for injecting doubles. Verify
responses with `check_schema` and keep the foundation suite green.

## Known blockers

There is no technical blocker for database, sync or retrieval work once you
have this source tree. Login needs an authentication implementation and separate
test credentials. All fixture logins are disabled. The fixed signature covers
one example only. Generate ephemeral keys for additional proof tests. Live
recommendations and routes need Arpit’s implementations. Until then, exercise the
adapters with doubles and keep unavailable analyses out of snapshots.
