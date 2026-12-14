# Foundation smoke results

This is the initial run. See the [integration readiness review](integration-readiness.md)
for the expanded suite and latest results.

Run on 14 December 2026 (IST) with synthetic `flood-v1` on Windows, Python 3.11.9
and SQLite 3.45.1. Commands below use the project virtual environment from the
repository root.

| Command or procedure | Observed result |
| --- | --- |
| `python -m pip check` and compare installed versions against the lock file | No broken requirements. All 44 pins matched |
| `python -X utf8 -m openapi_spec_validator contracts/openapi.yaml` | OK. 13 operations on 12 paths, 39 component schemas |
| `python -m datasets.seed` | Scenario validated and loaded into memory |
| `python -m datasets.seed <new-file.db>` in a temporary directory, then reopen the file | Integrity check returned `ok`. Foreign-key check returned zero rows. Observed 7 nodes, 8 roads, 3 reports, 2 road reports, 5 receipts, 4 signals, 3 demands and 6 audit rows |
| Run seed again against the same file and compare SHA-256 before and after | Refused with exit code 2. File content unchanged |
| `python -m pytest -q -W error` | **21 passed in 7.44 seconds** |
| Start Uvicorn with `backend.main:app` on a temporary loopback port, GET `/api/v1/health`, stop server | HTTP 200, `{"status":"ok"}`. Server stopped |

The suite validated request and response examples, receipt fingerprints, ack
fields and the signed delivery vector. Changing either the reservation or issuer
invalidated the signature. The database checks covered reservation limits,
release, fulfillment, rollback of an unassigned delivery, triage order, immutable
records and device queue transitions. Interface imports succeeded with site
packages disabled. The open graph gave a 2,500 m detour and no path after
removing the first detour edge.

Only health was exercised over HTTP. The remaining checks use the design
contract, test doubles, synthetic data and SQLite. Live authentication, network
recovery, concurrent backend requests, deployment databases and algorithm quality
remain untested.
