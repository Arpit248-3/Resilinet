# Backend implementation order

1. **Verified in 747256f.** Establish versioned SQL storage, explicit migrations and recovery. Implement authenticated scoped SOS writes, immutable intake, replay safety, fenced database jobs and honest dependency health. Gate on crash, contention, migration, isolation, rollback, privacy and restoration tests.
2. **Security boundary verified.** Scoped account provisioning, revocation, guest status and private object filters are implemented. **Next** integrate device lifecycle and offline batch sync. Agree replay keys, schema versions, corrections and per-item conflicts with the IndexedDB client. Test disconnect after commit.
3. Integrate Arpit's intelligence functions through typed adapters. Test stale inputs, conflicting evidence, missing data and failure isolation. Review grouping with operators. Record distinct evidence, priority and zone history.
4. Extend the tested receive-only ledger and proposal approval to conditional reservations and execution. Test concurrent approvals, insufficient quantities and stale snapshots. Keep recommendations advisory until an authorized actor approves an exact version.
5. Add scoped hazard updates, NetworkX adapter, route invalidation and dispatch gates. Test blocked, unknown and outdated routes.
6. Build on the offline evidence and review intake with quantity reconciliation and final delivery validation. Implement Ed25519 signing, trusted key rotation and independent verification. Test tampering and repeated submissions. A signature proves integrity under a key only.
7. Integrate dashboard projections and exercise disaster simulations, redaction, load, recovery and field deployment. Fetch again and reconcile teammate history on an integration branch before final remote delivery.

Each stage updates the failure matrix, tests, contracts and handoff with executed evidence. Preserve original records and teammate work. No competing decision algorithms. Never claim completion from fixtures, response codes alone or unexecuted plans.

## Release checks

Before merging, fetch again and compare the actual frontend payloads, queue replay behavior, token provisioning, engine input shapes and sample route results with the [contract freeze](INTEGRATION_CONTRACTS.md). No matching code was available in this stage. Require shared fixtures for every observed incompatibility before changing wire formats. Treat a successful fixture adapter as evidence of backend behavior only.

Run [all regression gates](TEST_MATRIX.md) after each stage, including upgrades from 0001 and the latest shipped database. Keep migrations forward-only. Benchmark write contention and the worker backlog on the intended persistent disk before operational use. Exercise supervised restart, offline key custody and isolated disaster recovery before final delivery.
