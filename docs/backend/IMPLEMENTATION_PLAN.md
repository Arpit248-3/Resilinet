# Backend implementation order

1. **Verified in 747256f.** Establish versioned SQL storage, explicit migrations and recovery. Implement authenticated scoped SOS writes, immutable intake, replay safety, fenced database jobs and honest dependency health. Gate on crash, contention, migration, isolation, rollback, privacy and restoration tests.
2. **Verified in 4a1049d.** Scoped account provisioning, revocation, guest status and private object filters are implemented.
3. **Synchronization & incident lifecycle stage.** Implemented `POST /api/sync`, canonical SHA-256 payload fingerprinting, out-of-order correction dependency resolution, explicit versioned incident state transitions, `GET /sync/queue`, 10-state offline honesty mapping, `contracts/sync-client.mjs` and Chromium IndexedDB tests (`browser_tests/`). Compared against Arpit's `origin/main` (`645ae1c`) PWA and documented required compatibility alignments before branch merge.
4. Integrate Arpit's intelligence functions (`intelligence/`) through typed adapters. Test stale inputs, conflicting evidence, missing data and failure isolation. Review grouping with operators. Record distinct evidence, priority and zone history.
5. Extend the tested receive-only ledger and proposal approval to conditional reservations and execution. Test concurrent approvals, insufficient quantities and stale snapshots. Keep recommendations advisory until an authorized actor approves an exact version.
6. Add scoped hazard updates, NetworkX / `decision_engine/routing.py` adapter, route invalidation and dispatch gates. Test blocked, unknown and outdated routes.
7. Build on the offline evidence and review intake with quantity reconciliation and final delivery validation. Implement Ed25519 signing, trusted key rotation and independent verification. Test tampering and repeated submissions. A signature proves integrity under a key only.
8. Reconcile `himanshu/backend-integration` and Arpit's `origin/main` (`645ae1c`) routes/schemas on an integration branch, exercise disaster simulations, redaction, load, recovery and field deployment before final remote delivery.

Each stage updates the failure matrix, tests, contracts and handoff with executed evidence. Preserve original records and teammate work. No competing decision algorithms. Never claim completion from fixtures, response codes alone or unexecuted plans.

## Release checks

Before merging, fetch again and compare the actual frontend payloads, queue replay behavior, token provisioning, engine input shapes and sample route results with the [contract freeze](INTEGRATION_CONTRACTS.md). No matching code was available in this stage. Require shared fixtures for every observed incompatibility before changing wire formats. Treat a successful fixture adapter as evidence of backend behavior only.

Run [all regression gates](TEST_MATRIX.md) after each stage, including upgrades from 0001 and the latest shipped database. Keep migrations forward-only. Benchmark write contention and the worker backlog on the intended persistent disk before operational use. Exercise supervised restart, offline key custody and isolated disaster recovery before final delivery.
