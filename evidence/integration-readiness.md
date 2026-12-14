# ResiliNet integration readiness

**14 December 2026 · flood-v1 · Windows PowerShell 5.1 · Python 3.11.9 · SQLite 3.45.1**

**Ready for parallel foundation development.** [Himanshu](../docs/HIMANSHU_HANDOFF.md)
can start with report sync, reads and retry tests. [Arpit](../docs/ARPIT_HANDOFF.md)
can build the frontend, offline queue, simulation and algorithms against local
fixtures. Changes to shared contracts require agreement from both developers.
This review covers the synthetic, single-depot prototype.

## December 14 handoff verification

The local `main` branch has no commits. All 35 project files are untracked and
the local `origin/main` reference is missing. Himanshu needs a copy of these
files to start on a separate machine. Nothing was staged, committed or pushed.

| Check in the existing project environment | Observed result |
| --- | --- |
| `python -m pytest -q -W error` | Before edits, 31 passed in 5.76 s. After adding a health contract regression test, **32 passed in 3.36 s** |
| Focused commands in the two handoffs | Arpit’s selection passed 17 tests. Himanshu’s passed 28. Both include the API tests |
| Dependency and contract checks from the [README](../README.md#run-locally) | `pip check` passed. All 12 direct pins matched the lock and all 44 locked versions matched the installation. OpenAPI validated. All six Python signatures matched the test doubles |
| Seed and client fixtures | In-memory and file-backed seeds passed integrity and foreign-key checks. A repeat seed refused the existing file without changing it. The JavaScript projection validated against `IncidentSnapshot`. All eight roads resolved. Reversed acks matched all four events |
| Uvicorn on a temporary loopback port | Health returned HTTP 200 and `{"status":"ok"}`. The live operation now uses `getHealth` and requires exactly that response shape. Snapshot and sync returned 404. The test server stopped |
| Git exclusions and candidate scan | The private proposal and project environment are ignored. All 25 sampled sensitive or generated paths were excluded. No private files or live credentials were identified among the 35 candidates |

The previous handoffs assigned the UI, SOS work and several backend tests to
different owners. The [ownership table](../docs/ARCHITECTURE.md#parallel-work)
now matches the two-developer split. The design YAML, SQL, event helpers, Python
interfaces, dependencies and synthetic data were unchanged in this pass.

## Earlier foundation review

| Check | Observed result |
| --- | --- |
| 1. API design | OpenAPI 3.1 validation passed for 13 operations on 12 paths and 39 schemas. Request and response examples validated. Cross-record rules still require handler checks |
| 2. Python interfaces | All six annotated method signatures matched the configurable doubles. Both interface modules imported with site packages disabled |
| 3. Independent development | Ran the documented [JavaScript projection](../docs/ARCHITECTURE.md#client-fixtures) without a backend. The snapshot validated, all eight roads resolved and reordered acks matched. A separate backend worker opened a fresh seeded file |
| 4. Synthetic data | Seed passed integrity and foreign-key checks. Observed 4 disabled test accounts, 7 nodes, 8 roads, 3 reports, 2 inventory rows, 4 signals, 3 demands, 5 receipts and 6 audit rows |
| 5. Ownership | Both handoffs identify owned files, proposed paths, shared boundaries, development order and acceptance criteria |
| 6. Dependencies | Installed the lock in a separate Windows virtual environment using cached packages. All 12 direct pins matched the lock, all 44 locked versions matched both environments and `pip check` passed |
| 7. Startup | PowerShell ran Uvicorn on 127.0.0.1 port 8000. `Invoke-RestMethod` returned status `ok` with HTTP 200. Stopped the test process |
| 8. Smoke tests | `python -m pytest -q -W error` passed 31 tests in 7.86 s in the clean environment and 31 in 9.61 s in the project environment |
| 9. Git and privacy | No secrets or private documents identified among current Git candidates. No staged files. The private proposal and local data are ignored |
| 10. Runtime scope | Live `/openapi.json` listed only `/api/v1/health`. The planned snapshot route returned 404 as expected. The other twelve operations remain designs |

### Corrections made during the earlier review

- Replaced the failing Windows `py -3.11` launcher invocation with the working
  `python -m venv` command. Declared the already locked AnyIO test dependency.
  The sandboxed install stalled, then succeeded on retry outside the sandbox.
- Added the actor and incident IDs needed for outbox scope and required depot
  and shelter arrays for snapshot references. Clients should refresh types from
  [the design YAML](../contracts/openapi.yaml). Added missing malformed-body
  responses, constrained active reservations, route distances and ack errors,
  and aligned the seeded report example with its existing receipt.
- Added a shared [mixed batch](../contracts/examples/sync-mixed.json) and explicit
  ID checks for different bodies sharing an ID and missing or repeated acks.
  Schema validation alone cannot match IDs across a request and response.
- Tightened synthetic node, demand and evidence validation. Added a file-backed
  pytest fixture for worker threads. A per-test temporary directory avoids the
  Windows sandbox restriction on pytest's shared temporary directory.

### Reproduction and limits of the earlier review

Follow the [Windows commands](../README.md#run-locally) from the repository root.
The two smoke runs used the same source and lock. The tests verify fixture
expectations, SQL transitions, signatures and protocol wiring. Live login,
authorization, sync, concurrent writes, offline client recovery, routing and
scoring implementations have yet to be exercised end to end. No UI or production
services were added.

The privacy review enumerated tracked and non-ignored files with
`git ls-files --cached --others --exclude-standard`, checked sensitive filenames,
scanned text for credential patterns and reviewed matches. The example password
and token are inert. The delivery example contains a public key and signature.
`git check-ignore` confirmed exclusions for the private proposal, local settings,
credential containers, databases and caches. Repeat this check on any future
staged changes. No commit or push was performed.
