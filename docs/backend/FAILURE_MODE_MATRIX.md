# Failure mode matrix

Update on every implementation prompt. Resolve only after implementing the fix and passing the named regression. Discovery evidence is in [test matrix](TEST_MATRIX.md). Critical means potential data loss or unauthorized effects. High means unavailable or misleading operations.

| ID | Scenario | Cause | Severity | Required fix | Module | Dependency | Regression | Status | Evidence | Limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RN01 | Server cannot start | empty repo | High | pin stack, add API and health | backend | Python | start and inspect schema | Open | import failed | no previous API |
| RN02 | SOS lost or repeated | no storage | Critical | atomic ingest and replay | intake | SQLite | rollback and replay | Open | zero tests | no legacy data |
| RN03 | Work lost or stale | no worker | Critical | persisted fenced claims | jobs | engine adapter | restart and race | Open | zero tests | no real engine |
| RN04 | Cross-operation writes | no authorization | Critical | roles and scoped keys | DB/API | identity | isolation | Open | zero tests | no users |
| RN05 | Incorrect emergency assessment | algorithms absent | High | integrate typed boundary | intelligence | Arpit | compare real outputs | Open | no modules | fixtures only planned |
| RN06 | Offline client cannot sync | no PWA or batch protocol implementation | High | integrate queue | sync | Arpit | disconnected replay | Open | npm ENOENT | no client |
| RN07 | Over-allocation | no reservation logic | Critical | conditional stock ledger | inventory | planner | concurrent approval | Open | absent | no workflow |
| RN08 | Unsafe dispatch | no routing or hazard workflow | Critical | gate by current hazard version | routes | NetworkX | blocked route | Open | absent | no graph |
| RN09 | False delivery proof | no validation or signing | Critical | validation and key trust | delivery | Ed25519 | tampering | Open | absent | no signing keys |
| RN10 | No disaster recovery | no backup | Critical | online snapshot and restore | storage | local disk | recover rows | Open | absent | no backup target |
