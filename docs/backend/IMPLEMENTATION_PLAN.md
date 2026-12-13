# Backend implementation order

1. Establish versioned SQL storage, explicit migrations and recovery. Implement authenticated scoped SOS writes, immutable intake, replay safety, fenced database jobs and honest dependency health. Gate on crash, contention, migration, isolation, rollback, privacy and restoration tests.
2. Extend identity provisioning, revocation, per-object permissions, device lifecycle and offline batch sync. Agree replay keys, schema versions, corrections and per-item conflicts with the IndexedDB client. Test disconnect after commit.
3. Integrate Arpit's intelligence functions through typed adapters. Test stale inputs, conflicting evidence, missing data and failure isolation. Review grouping with operators. Record distinct evidence, priority and zone history.
4. Implement stock ledger and conditional reservations. Test concurrent approvals, insufficient quantities and stale snapshots. Keep recommendations advisory until an authorized actor approves an exact version.
5. Add scoped hazard updates, NetworkX adapter, route invalidation and dispatch gates. Test blocked, unknown and outdated routes.
6. Add offline delivery observations, quantity reconciliation and validation. Implement Ed25519 signing, trusted key rotation and independent verification. Test tampering and repeated submissions. A signature proves integrity under a key only.
7. Integrate dashboard projections and exercise disaster simulations, redaction, load, recovery and field deployment. Fetch again and reconcile teammate history on an integration branch before final remote delivery.

Each stage updates the failure matrix, tests, contracts and handoff with executed evidence. Preserve original records and teammate work. No competing decision algorithms. Never claim completion from fixtures, response codes alone or unexecuted plans.
