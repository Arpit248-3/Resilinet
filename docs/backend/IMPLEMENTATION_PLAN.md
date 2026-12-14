# Backend implementation order

1. **Verified in 747256f.** Establish versioned SQL storage, explicit migrations and recovery. Implement authenticated scoped SOS writes, immutable intake, replay safety, fenced database jobs and honest dependency health. Gate on crash, contention, migration, isolation, rollback, privacy and restoration tests.
2. **Verified in 4a1049d.** Scoped account provisioning, revocation, guest status and private object filters are implemented.
3. **Synchronization & incident lifecycle stage.** Completed at `77a46f7` with `0004`, `POST /api/sync`, canonical SHA-256 fingerprinting, out-of-order correction dependency resolution, explicit versioned incident state transitions, `GET /sync/queue`, 10-state offline honesty mapping, `contracts/sync-client.mjs`, and Chromium IndexedDB tests (`browser_tests/`).
4. **Intelligence and decision-engine stage.** Completed at `3b2280b` with `0005`, `backend/engine_adapter.py`, `backend/assessments.py`, bounded worker timeouts, non-overwriting `human_overrides`, `zone_telemetry` / `zone_assessments`, and `/allocation-snapshot` + `/allocations/propose`.
5. **Inventory, allocation execution and assignment custody stage (completed).** Extended `0006` with exact fixed-precision unit conversion (`backend/units.py`), FEFO `stock_lots`, append-only `stock_ledger`, atomic conditional reservations, per-incident demand commitment guards, `all_or_nothing` vs `partial` execution, explicit assignment custody transitions (`pickup`/`dispatch`/`deliver`/`return`/`cancel`/`hold`/`fail`/`reconcile`), audited stock adjustments & transfers, silent-zone/hazard snapshot wiring, and medical safeguards (`tests/test_inventory_execution.py`).
6. Add scoped hazard updates, NetworkX / `decision_engine/routing.py` HTTP dispatch gates, Ed25519 delivery receipt verification/rotation, and reconcile `himanshu/backend-integration` with Arpit's `origin/main` (`645ae1c`) frontend PWA before remote merge.

Each stage updates the failure matrix, tests, contracts and handoff with executed evidence. Preserve original records and teammate work. No competing decision algorithms. Never claim completion from fixtures, response codes alone or unexecuted plans.

## Release checks

Before merging, fetch again and compare the actual frontend payloads, queue replay behavior, token provisioning, engine input shapes and sample route results with the [contract freeze](INTEGRATION_CONTRACTS.md). No matching code was available in this stage. Require shared fixtures for every observed incompatibility before changing wire formats. Treat a successful fixture adapter as evidence of backend behavior only.

Run [all regression gates](TEST_MATRIX.md) after each stage, including upgrades from 0001 and the latest shipped database. Keep migrations forward-only. Benchmark write contention and the worker backlog on the intended persistent disk before operational use. Exercise supervised restart, offline key custody and isolated disaster recovery before final delivery.
