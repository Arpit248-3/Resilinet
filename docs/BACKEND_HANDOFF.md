# Backend integration examples

Use [Himanshu’s handoff](HIMANSHU_HANDOFF.md) for file ownership, startup,
task order and acceptance criteria. The examples below support planned handlers.

Start with the [root setup](../README.md#run-locally). Use the contract in
[openapi.yaml](../contracts/openapi.yaml) and the [storage rules](DATA_MODEL.md)
as the shared interface. No frontend, model weights or external services are required.

## First local database

```powershell
.\.venv\Scripts\python.exe -m datasets.seed flood-dev.db
```

This creates a **new** SQLite file after validating an in-memory copy. Use a different
filename for a clean run. Existing files are refused. For SQLAlchemy the corresponding
URL is `sqlite:///flood-dev.db` from the repository root. Enable foreign keys on
**each connection** and use a transaction per event. The scaffold does not open
this file automatically. In pytest request the function-scoped `db` fixture for a
fresh same-thread in-memory connection. Use `db_path` for FastAPI workers and
open a connection per request. Other fixtures include `flood`, `operations`, `sync_examples` and
`check_schema` from [conftest.py](../backend/tests/conftest.py).

All four [demo users](../datasets/flood-v1-context.json) have disabled logins.
Use a test-only FastAPI dependency override for a scoped principal while developing
routes. Provision credentials separately for login tests. Never accept an actor or
role from an event body.

## Suggested first pull request

1. Add database session, clock and current-principal dependencies. Convert request
   validation and HTTP failures to the contract's `Error` envelope. Test an invalid
   token, forbidden role and out-of-scope record.
2. Implement `POST /api/v1/sync/events` for `report.created` and `GET /api/v1/reports/{id}`.
   The OpenAPI **report** example is already committed in the seed as citizen
   `…501`. Post it unchanged as that citizen and expect `replayed` with the original
   time. Change its text under the same ID and expect `conflict`. For a new write,
   copy the example with a fresh UUID and expect `committed`, then `replayed`.
3. Simulate losing the first response. Check for exactly one report, one receipt
   and one creation audit row after retry. Test mixed outcomes in one valid batch
   and zero writes for a structurally invalid batch. A citizen must only see their
   own reports. A model outage must leave the committed report readable.
4. Add coordinator triage and scoped snapshot reads. Use a left join from village
   nodes so Reed Crossing and Silt Hollow stay visible with zero reports.

## Work independently of the algorithms

Inject the protocols from [intelligence](../intelligence/interfaces.py) and
[decision_engine](../decision_engine/interfaces.py). Configure responses in tests.

```python
from backend.tests.doubles import DecisionEngineStub, IntelligenceStub
from decision_engine.interfaces import Priority
from intelligence.interfaces import SosInput

intelligence = IntelligenceStub()
decisions = DecisionEngineStub(priority=Priority(0.75, ("Fixture only",)))
analysis = intelligence.analyze_sos(SosInput("Four people trapped on a roof.", "en-IN"))
assert analysis.people_estimate == 4
```

[Interface tests](../backend/tests/test_interfaces.py) show the full input mapping
and JSON output validation. The doubles return configured constants for any input.
Keep them under test overrides. If no real analysis exists, return empty assessment
lists in snapshots and a retryable error for operations that require an unavailable
engine. Keep evidence confidence separate from urgency and priority.

## Next integration checks

| Slice | Exercise |
| --- | --- |
| Device queue and road sync | Restart while sending, replay a receipt, submit an older reopening, confirm blocked edges stay excluded |
| Inventory | Use the reservation example as coordinator `…503`. Expect 201 then 200 on retry, 409 on changed quantity or insufficient stock. Verify responder `…502` sees the assignment |
| Delivery | Use **delivery** in the sync examples as `…502` after reserving. Verify the proof, record it once and read it back. Test a revoked key, modified bytes, wrong actor and release race |
| Release | Use a fresh database or reservation for this alternative to fulfillment. Two releases keep the original on-hand balance |
| Integration | Compare handler responses with `check_schema`, test transaction failure and concurrent writers on the target DB, then replace each double independently |

The seed contains the **public** test key only. The signed example is fixed. Use
ephemeral key pairs for new signing tests. There is no shared private key or working
demo password.
