# ResiliNet backend

FastAPI accepts a single offline SOS per request and commits its processing job in the same SQLite transaction. An authorized operator can group reports or correct a grouping. Intake stays available when the optional analysis, routing and signing dependencies are absent.

Start with the [local setup and recovery runbook](docs/backend/HANDOFF.md). Use a local unsynced database outside this checkout. Migrations and demo seeding are explicit. The default server has no decision engines or signing keys.

## Verification

With uv and the pinned Python runtime, run `uv sync --locked` and `uv run --locked pytest -q`. Tests create separate file databases. The live test binds a temporary loopback port.

- [What is implemented](docs/backend/IMPLEMENTATION_STATUS.md)
- [Proposed integration contracts](docs/backend/INTEGRATION_CONTRACTS.md)
- [Failure tracking](docs/backend/FAILURE_MODE_MATRIX.md) and [test results](docs/backend/TEST_MATRIX.md)
- [Database invariants](docs/backend/DATABASE_INVARIANTS.md) and [state machines](docs/backend/STATE_MACHINES.md)
- [Implementation sequence](docs/backend/IMPLEMENTATION_PLAN.md)
