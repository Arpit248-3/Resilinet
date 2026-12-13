# Database invariants

## Storage and upgrades

- Alembic 0001 creates operation, user, device, intake, grouping, analysis and audit tables. 0002 adds the operational tables. The revision modules use frozen table definitions in backend/persistence/v1.py and v2.py. Add a new revision for changes. Do not edit released definitions, stamp an unknown database or recreate tables on startup.
- Only the migration command creates the database. Regular sessions open existing files in read/write mode. Readiness checks the revision, table names and columns. It does not run an integrity check, simulate a write, or certify free disk space. A failed write still fails its request.
- Every SQLAlchemy connection enables foreign_keys and recursive_triggers, WAL, synchronous FULL and a finite busy timeout (500 ms by default). Use a local, unsynced persistent volume on one host. The runtime rejects unsupported SQLite versions, UNC paths, Windows mapped network drives and OneDrive directory names. Operators must check mount type and disk persistence, including on Unix. See [SQLite WAL behavior and the WAL-reset fix](https://sqlite.org/wal.html).
- Every operation opens a fresh synchronous Session. NullPool closes its connection afterward. Writers reserve the SQLite writer using BEGIN IMMEDIATE before checking state. No engine call, sleep or remote request belongs inside this transaction. SQLAlchemy rolls back on exceptions. Lock errors return 503. The API never retries an ambiguous commit internally.
- Storage access is privileged. Trigger protections and token hashes cannot defend against an administrator rewriting the SQLite file. Restrict directory access, encrypt storage and backups, and test retention and restore policies before deployment.

## Intake and identity

The primary key of every operational row includes disaster_id. Cross-table references carry disaster_id, including user membership references. Users are global. Active membership on an active disaster is required for every write. Operators can regroup within that scope. Reporters can submit and replay their own observations. Identical event IDs across different operations remain independent.

A transaction records the original v1 report, input version 1 job and audit event. The acknowledgement follows commit. Replay requires the original author and the same Pydantic-normalized JSON, including all accepted fields. Object key order and omitted defaults are immaterial. Byte-level formatting is not stored. Replays recover the first job even after regrouping. Changed inputs conflict. Report corrections require a separate future event.

Capture, reported occurrence and location capture times preserve client offsets at microsecond precision. A difference of more than seven days from receipt in either direction or occurrence after capture sets clock_suspect. This is a review signal only. Use server UTC receipt time for ordering, with event_id to break ties. Created, processed, completed, changed and updated times are separate UTC instants. Coordinates must be paired, bounded and nullable. The origin (0,0) is valid only if supplied.

## History and concurrency

- Reports, grouping changes, report analyses, incident assessments, audit events, stock movements, route versions, hazard and delivery observations, validated deliveries and receipts reject updates and deletes. No cascading removal of historical rows. Deactivate or close operational entities.
- Latest report_links.version identifies membership. A null target is an explicit unlink. Jobs reference immutable (disaster_id,event_id) plus input_version equal to link version plus one. Unique keys prevent two jobs for one report, job type and input version. Job identity is immutable and its claim counter cannot decrease. Claim and completion rules are in [state machines](STATE_MACHINES.md).
- One analysis per job and at most one linked contribution per incident version. Group changes advance incident versions, invalidate prior work and keep old contributions as history. Never infer current grouping from historical assessments or add citizens' affected-person estimates. Confidence and priority have independent checks and can both be null.
- Inventory has a single row per disaster, warehouse and resource. Stored quantities are integers with 0 <= reserved <= on_hand. Movement and assignment item quantities are positive. Future execution must check snapshot versions and update counters, movement history and approvals atomically. Constraints alone cannot implement that workflow.
- Unique keys cover event lookup and stock identity. The tested query plans use indexes for due and expired jobs, incident state, assignment owner, hazard zone and ordered audit history. Recheck with representative volumes before scaling. A query plan on fixtures is not a throughput benchmark.

## Recovery boundary

Normal process restart preserves committed records on the same volume. FULL synchronization depends on storage honoring flushes. It cannot recover a lost volume. Restore a [consistent online backup](https://www.sqlite.org/backup.html) to a new isolated path and inspect data before cutover. See [runbook](HANDOFF.md).
