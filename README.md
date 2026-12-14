# ResiliNet

FastAPI accepts a guest or authenticated SOS and commits its processing job in the same SQLite transaction. A private capability protects guest status. Signed sessions and current disaster permissions govern operational reads, report grouping, stock receipts, allocation approval and offline evidence review. Intake stays available when optional intelligence, routing and signing dependencies are absent.

Start with the [local setup and recovery runbook](docs/backend/HANDOFF.md). Use a local unsynced database outside this checkout. Migrations and demo seeding are explicit. Use the connected build and explicit synthetic seed for the React desk, intelligence worker, routing and receipt signing. The default frontend build runs Arpit’s fixture exercise.

## Verification

See the [full verification report](docs/backend/FINAL_VERIFICATION.md) and [consistency runbook](docs/backend/RECONCILIATION.md) for browser tests, load results, recovery and limitations.

With uv and the pinned Python runtime, run `uv sync --locked` and `uv run --locked pytest -q`. Tests create separate file databases. The live test binds a temporary loopback port.

- [What is implemented](docs/backend/IMPLEMENTATION_STATUS.md)
- [Permissions, privacy and credential handling](docs/backend/SECURITY.md)
- [Operational API and engine contracts](docs/backend/INTEGRATION_CONTRACTS.md)
- [Failure tracking](docs/backend/FAILURE_MODE_MATRIX.md) and [test results](docs/backend/TEST_MATRIX.md)
- [Database invariants](docs/backend/DATABASE_INVARIANTS.md) and [state machines](docs/backend/STATE_MACHINES.md)
- [Implementation sequence](docs/backend/IMPLEMENTATION_PLAN.md)

## Historical prototype setup (superseded by docs/backend/HANDOFF.md)

# ResiliNet

Offline-first flood response prototype. The shared foundation defines the API, storage
and decision-support interfaces for parallel development. Use synthetic data only.

Start with **[Himanshu’s backend handoff](docs/HIMANSHU_HANDOFF.md)** for the first
API tasks or **[Arpit’s handoff](docs/ARPIT_HANDOFF.md)** for the frontend,
simulation, intelligence and decision engine. The [client fixtures](docs/ARCHITECTURE.md#client-fixtures)
support development without a running API. Both developers must agree before
changing [shared contracts](docs/ARCHITECTURE.md#parallel-work).

| Resource | Purpose |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Ownership, data flow, role boundaries and Python integration |
| [OpenAPI 3.1](contracts/openapi.yaml) | Versioned HTTP design, requests, responses and permissions |
| [Data model](docs/DATA_MODEL.md) | Executable SQL, transaction boundaries, sync and signing rules |
| [Flood exercise](datasets/README.md) | Scenario IDs, synthetic inputs and expected observations |
| [Integration readiness report](evidence/integration-readiness.md) | Final checks, fixes and limits of verification |

Only `GET /api/v1/health` from the original prototype namespace is implemented in [FastAPI](backend/main.py). The app's
`/docs` reflects running code. Import the design YAML into an API client to work
on the remaining operations. Authentication, persistence, offline sync, production
algorithms and the UI are still implementation work.

## Run locally

Use Python 3.11 with SQLite 3.38+ and JSON functions. In PowerShell at the repository
root, check `python --version` for 3.11.x. Use the interpreter's full path if
needed. Skip creation and installation if the locked environment is ready.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
```

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 -m openapi_spec_validator contracts/openapi.yaml
.\.venv\Scripts\python.exe -m datasets.seed
.\.venv\Scripts\python.exe -m pytest -q -W error
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health`
should return status `ok`. Stop the server with Ctrl+C. On POSIX systems
use `python3.11` to create the environment and `.venv/bin/python` for the commands.

The tests and seed check run locally without credentials, a running server or a
separate database service. Keep local databases, private proposal files, secrets
and generated caches outside shared changes.
