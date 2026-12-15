# Test matrix

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

## Integration gate

The [final run](FINAL_VERIFICATION.md) supersedes historical path counts and integration availability. Default pytest discovery spans `tests/`, `backend/tests/`, `decision_engine/tests/`, and `intelligence/tests/`. Verified totals across all suites on `integration/full-system`:

- **Default `pytest` (`uv run --locked pytest -q --tb=short`)**: **382 passed, 0 failed, 0 skipped** (`188.43s`: `146` `tests/`, `32` `backend/tests/`, `114` `decision_engine/tests/`, `90` `intelligence/tests/`). Note: isolated `tests/test_worker.py` passed `10/10` (`14.13s`), and `test_two_workers` passed `40/40` sequential concurrency iterations; `test_deliveries_trust.py` passed `8/8` (`16.39s`) including explicit `reported_at` and flipped-signature-byte tampering assertions.
- **Chromium connected acceptance & IndexedDB (`uv run --locked --group browser pytest -q --tb=short browser_tests`, connected `dist/`)**: **7 passed, 0 failed, 0 skipped** (`43.12s`: `6` `test_sync_browser.py` + `1` `test_acceptance.py` with live Uvicorn, SQLite `0008`, workers, restart, and backup/restore; refreshed `evidence/acceptance/` captures `159` HTTP requests with `0` 5xx responses).
- **Frontend build & Playwright (`frontend/` `npm.cmd test`)**: **32 passed, 0 failed, 0 skipped** (`36.4s`, including `tsc --noEmit` and `vite build`).
- **Combined passing total**: **421 passed, 0 failed, 0 skipped**.
- **Loopback load & crash recovery (`uv run --locked --with psutil python -m tests.load_exercise --seconds 60`)**: **716 persisted reports, 716 completed jobs, 0 discrepancies** across `10`/`50`/`100` surges, `500`-event `20`-client server+worker restart, `60s` sustained traffic, and `reconciliation.check`.

| Case | Test |
| --- | --- |
| Cross-operation dashboard isolation, non-additive report evidence, stale zone race, 20-way allocation race, competing incident transitions, partial delivery -> receipt verify -> reconciliation | `tests/test_integration.py` (`test_snapshot`, `test_late_zone_assessment`, `test_twenty_competing_allocations`, `test_competing_transitions`, `test_execution`, `test_lease_and_orphan_checks`) |
| Abrupt `os._exit(77)` crash recovery across 7 intake & worker lease boundaries | `tests/test_recovery_faults.py` (`test_abrupt_exit`) |
| Connected React PWA citizen offline capture, multi-tab sync, AI intake, regrouping, override, silent zones, reservation, dynamic route hazards/clearance, partial delivery, Ed25519 verification, restart, backup/restore | `browser_tests/test_acceptance.py` (`test_citizen_to_receipt`) |
| Direct delivery replay checking `location`/`reason`/`reconcile_assignment_change` and cross-channel `event_id` collision (`409`) | `tests/test_deliveries_trust.py` (`test_direct_delivery_replay_and_cross_channel_collision`) |
| Pending field observation blocked from direct promotion (`409`) and `rejected` review blocked from confirmation (`409 evidence_rejected`) | `tests/test_deliveries_trust.py` (`test_pending_observation_cannot_be_replaced_or_rejected_then_confirmed`) |
| Incident transitions counting only current custody-backed verified owner lines, flagging `obsolete_evidence` after delivery correction/reversal, and clearing on reassessment | `tests/test_deliveries_trust.py` (`test_incident_uses_current_reviewed_custody_only`) |

## Before implementation

From the workspace root, after an empty clone and git fetch --all --tags

| Command | Observed result |
| --- | --- |
| git status -sb, git branch -avv, git rev-list --all --count, git ls-remote origin | unborn branch, zero commits, no remote refs |
| gh api repos/Arpit248-3/Resilinet/branches and gh api repos/Arpit248-3/Resilinet/pulls?state=all | empty |
| python -m pytest -q | zero tests, exit 5 |
| python -m uvicorn backend.main:app --host 127.0.0.1 --port 18061 | import failed, backend missing |
| python -c "from backend.main import app; print(app.openapi()['paths'])" | same error, no schema |
| npm.cmd run build | ENOENT package.json, Windows exit -4058 |

These are absence checks. No pre-existing regression suite failed. Future gates require file-backed SQLite, independent connections, persisted assertions, failure injection and an explicit count of passed, skipped and failed tests. Test fixtures must never be activated as production engines.

## Foundation run on 14 December 2026

The following PowerShell commands were executed from the repository root. The test runner uses individual temporary files outside the checkout. The installation uses uv 0.13.15 with the runtime and lockfile from commit 747256f.

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
uv sync --locked
uv run --locked python -c "import sys,sqlite3; print(sys.version,sqlite3.sqlite_version)"
uv run --locked ruff check backend migrations tests
uv run --locked ruff format --check backend migrations tests
uv run --locked pytest -q --tb=short
```

Result on Windows with Python 3.13.18, SQLite 3.55.0 and pytest 9.2.0 was **55 passed, 0 failed, 0 skipped in 12.79 seconds**. Ruff lint passed and all 28 Python files passed formatting. Counts by file are 29 API, 7 storage, 10 worker, 4 advisory, 4 boundary and 1 live server.

Repeating `uv run --locked pytest -q --tb=short` after the documentation update passed all 55 again in 9.93 seconds. Local checks also verified the relative links, named test references, SOS example, PowerShell syntax and all 28 unique failure IDs with 11 fields each.

## Mandatory evidence

Test names below are pytest functions under tests/. Each passed in the full run. Database assertions reopen a connection rather than inspecting an in-memory mock. A real Uvicorn server binds an ephemeral loopback port in test_live.py.

| Gate | Test | Observed evidence |
| --- | --- | --- |
| 1 Startup | test_uvicorn_loopback, test_startup_and_openapi | Live GET health, five OpenAPI paths, 202 and persisted SOS plus job |
| 2 Upgrade | test_existing_upgrade | Populated 0001 with membership, report and job preserved through 0002 and second upgrade |
| 3 Foreign keys | test_connections_and_fk | Two independent connections, four PRAGMAs each, both reject orphan rows |
| 4 Duplicate ID | test_append_only_and_duplicate, test_replay_and_conflict | Direct duplicate and replacement rejected, API replay returns original job, changed text conflicts |
| 5 Rollback | test_seed_and_rollback | Forced exception after user update preserves active status |
| 6 Commit failure | test_commit_refusal | Deferred SQLite FK fails at actual COMMIT, 503, zero reports/jobs/audits, retry succeeds |
| 7 Intelligence failure | test_failure_and_backoff | Unchanged report survives retries and exhaustion |
| 8 Atomic intake | test_job_insert_failure_rolls_back_sos | Trigger aborts job insertion, all three tables remain empty |
| 9 Process restart | test_restart_subprocess | Submitting process exits abruptly after 202, independent worker CLI completes the persisted job |
| 10 Lease recovery | test_expired_fence, test_expired_last_attempt | Expired job reclaimed with higher fence, exhausted crash enters review |
| 11 Stale worker | test_expired_fence, test_group_change_supersedes_input | Old owner cannot fail or complete reclaimed work, regrouped result refused |
| 12 Atomic completion | test_completion_atomicity | Late assessment failure rolls back job, analysis and incident version, retry commits once |
| 13 Two workers | test_two_workers | Barrier releases two engines, one analysis and completion audit, independent write succeeds during computation |
| 14 Lock handling | test_lock_contention | External reserved writer produces bounded 503 database_busy with Retry-After and clean replay |
| 15 Missing location | test_unknown_location_and_clock, test_real_zero_is_preserved | Null remains null, actual (0,0) and accuracy preserved |
| 16 Device clock | test_unknown_location_and_clock | Future then past times flagged, client offset retained, receipt order unaffected |
| 17 Disaster isolation | test_authorization_and_scope | Missing membership blocked, cross-scope FK fails, same event in authorized second scope remains separate |
| 18 Repeated seed | test_seed_and_rollback | One user, membership and disaster, mismatched token refused |
| 19 Recovery | test_backup_restore_live_wal | Active old reader, committed WAL pages, verified separate restoration and overwrite refusal |
| 20 Dependency health | test_missing_database_and_schema, test_engine_outage_does_not_block | Liveness independent, missing DB, old revision and missing column detected, engine failure permits intake |
| 21 Privacy | test_no_sensitive_logs, test_review_is_scoped_and_redacted | Tested tokens, address, medical text, validation inputs, diagnostic and key markers absent |

Additional coverage includes strict SOS validation, real zero coordinates, request deadlines, CORS, operation and actor checks, concurrent retries, grouping correction, append-only history, integer stock constraints, query plan selection and fixture-only engine boundaries. The full run does not establish frontend interoperability, real inference quality, production key safety, high-load throughput, power-loss behavior or recovery from hardware loss.

## CLI migration and recovery drill

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$dir = Join-Path $env:TEMP ("resilinet-check-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dir | Out-Null
$env:RESILINET_DB_PATH = Join-Path $dir 'fresh.sqlite3'
$env:RESILINET_DEMO_TOKEN = [guid]::NewGuid().ToString('N')
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
uv run --locked python -m backend.maintenance seed
uv run --locked python -m backend.maintenance seed
Remove-Item Env:RESILINET_DEMO_TOKEN
uv run --locked python -m backend.maintenance backup "$dir/backup.sqlite3"
uv run --locked python -m backend.maintenance restore "$dir/backup.sqlite3" "$dir/restored.sqlite3"
$env:RESILINET_DB_PATH = Join-Path $dir 'restored.sqlite3'
uv run --locked python -m backend.maintenance review cd5601cb-79ba-4cc4-91c0-7dcaeeee0001
uv run --locked python -c "from backend.persistence.db import Session, Settings, database, ready; from sqlalchemy import text; s=Session(database(Settings())); print(ready(s),s.scalar(text('select count(*) from memberships'))); assert ready(s)=='ready' and s.scalar(text('select count(*) from memberships'))==1; s.close()"
uv run --locked python -c "from backend.main import app; print([(k,list(v)) for k,v in app.openapi()['paths'].items()])"
```

The commands returned success. Fresh migration reported 0002 at head with no upgrade operations detected. Both seed calls selected the same demo operation. The restored database reported ready and one membership. No failed demo jobs were present. The generated schema exposed three GET, one POST and one PUT paths.

## Intermediate failures and repairs

- The initial storage run (`uv run pytest -q tests/test_storage.py --tb=short`) had 6 pass and 1 fail. The first test connection held its transaction after the expected FK error. Rolling back before the next writer fixed the test. The isolated rerun passed 7/7. The locked database behavior is covered independently.
- Starlette warned about the legacy httpx test client. The development lock now uses its supported httpx2 client. Ruff flagged a constructed default probe and import hygiene. These were corrected before the full run.
- During development, the API subset passed 27 tests, worker subset 10, and the first combined run passed 47 after timestamp and live-server additions. Advisory and boundary subsets then passed 4 each. Final counts above supersede the subsets.

## Security gate on 14 December 2026

Starting branch himanshu/backend-integration at 474e64e passed 55 tests in 9.64 seconds. After migrating the test clients to signed login, all 55 passed again in 20.61 seconds. The first route import check caught an incorrect read-session import and a stale variable from the bearer migration. Both were corrected before regression testing. Focused identity and operations checks subsequently passed 18 tests. The full locked run passed **73 tests, zero failed, zero skipped in 31.68 seconds**. Ruff check and formatting passed for 41 files.

The exact locked gate and management commands follow. No real credentials were used. The recovery run repeated seeding, backed up and restored the migrated database, verified one membership, bootstrapped a scoped administrator on the isolated restore and ran expired-access cleanup. Alembic reported 0003 at head and no new upgrade operations. The generated schema listed 22 paths. There are 34 application tables.

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
uv sync --locked
uv run --locked python -c "import sys,sqlite3; print(sys.version,sqlite3.sqlite_version)"
uv run --locked ruff check backend migrations tests
uv run --locked ruff format --check backend migrations tests
uv run --locked pytest -q --tb=short
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$dir = Join-Path $env:TEMP ("resilinet-check-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dir | Out-Null
$env:RESILINET_DB_PATH = Join-Path $dir 'fresh.sqlite3'
$env:RESILINET_DEMO_TOKEN = [guid]::NewGuid().ToString('N')
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
uv run --locked python -m backend.maintenance seed
uv run --locked python -m backend.maintenance seed
Remove-Item Env:RESILINET_DEMO_TOKEN
uv run --locked python -m backend.maintenance backup "$dir/backup.sqlite3"
uv run --locked python -m backend.maintenance restore "$dir/backup.sqlite3" "$dir/restored.sqlite3"
$env:RESILINET_DB_PATH = Join-Path $dir 'restored.sqlite3'
uv run --locked python -m backend.maintenance review cd5601cb-79ba-4cc4-91c0-7dcaeeee0001
uv run --locked python -c "from backend.persistence.db import Session, Settings, database, ready; from sqlalchemy import text; s=Session(database(Settings())); print(ready(s),s.scalar(text('select count(*) from memberships'))); assert ready(s)=='ready' and s.scalar(text('select count(*) from memberships'))==1; s.close()"
uv run --locked python -c "from backend.main import app; print([(k,list(v)) for k,v in app.openapi()['paths'].items()])"
$env:RESILINET_BOOTSTRAP_PASSWORD = [guid]::NewGuid().ToString('N')
uv run --locked python -m backend.maintenance bootstrap cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 local-admin
Remove-Item Env:RESILINET_BOOTSTRAP_PASSWORD
uv run --locked python -m backend.maintenance prune-access
uv run --locked python -c "from backend.persistence.db import TABLES; from backend.main import app; print(len(TABLES),len(app.openapi()['paths']))"
```

### Security regression mapping

Each row passed on file-backed SQLite except pure validation assertions within the same tests. Reused tests may cover multiple mandatory cases.

| Gate | Requirement | Test and observed evidence |
| --- | --- | --- |
| S1 | Guest SOS | test_guest_status_and_replay accepts 202 without a user. test_guest_rollback_no_credential_leak rolls back all guest inserts after an audit failure |
| S2 | Authorized private status | test_guest_offline_secret uses a pre-generated private secret and survives replay |
| S3 | Unauthorized private status | test_guest_status_and_replay denies bare UUIDs, other identities, scope and ID substitutions, wrong and expired secrets |
| S4 | Signed credentials | test_malformed_or_forged_never_becomes_guest rejects unsigned, malformed, wrongly signed, invalid issuer, audience and session inputs. test_legacy_upgrade_closes_static_bearer preserves membership |
| S5 | Expiry | test_malformed_or_forged_never_becomes_guest rejects expired signed claims. test_offline_expired_and_renewed rejects expired persisted session |
| S6 | Disabled or revoked | test_disabled_revoked_and_passwords rejects disabled login and disabled or signed-out use |
| S7 | Privilege escalation | test_scoped_admin_provision_and_revocation refuses self-grant, client role injection, non-admin provisioning and wrong scope. A valid grant revokes previous sessions |
| S8 | Stock and approval permissions | test_inventory_permission_and_stale_plan denies citizen, ungranted coordinator, administrator and volunteer writes. One authorized movement survives replay. test_approval_is_explicit approves once without stock effects |
| S9 | Volunteer object ownership | test_record_scope_bulk_and_filters verifies assignment, route, delivery and receipt metadata for owner and non-owner |
| S10 | Cross-disaster access | test_authorization_and_scope, test_scoped_admin_provision_and_revocation and test_record_scope_bulk_and_filters deny wrong scope |
| S11 | Bulk | test_record_scope_bulk_and_filters rejects a mixed unauthorized lookup as a whole and caps at 50 |
| S12 | Dashboard and error privacy | test_privacy_and_production checks suppression, filters and no personal markers |
| S13 | Client-owned fields | test_no_mass_assignment_or_engine_authority rejects ten server-owned fields before storage |
| S14 | Oversize | test_no_mass_assignment_or_engine_authority and test_limits_and_cors exercise 413 and no accepted row |
| S15 | Temporary throttling | test_temporary_throttle_shared_network checks 429, Retry-After, no row while limited and successful retry after the clock advances |
| S16 | Shared network | Same test accepts another client from the same connection source. An operation quota still bounds rotating identifiers |
| S17 | Malicious instructions | test_no_mass_assignment_or_engine_authority preserves hostile text and sends extra model commands to manual review without business writes |
| S18 | Offline expiry | test_offline_expired_and_renewed verifies unchanged evidence on 401 and one submission after login and retry |
| S19 | Revoked assignment | test_reassigned_offline_and_review accepts prior-owner evidence for review only. test_coordinator_recovery_separation rejects self-review. No stock issue or validated delivery created |
| S20 | Passwords | test_disabled_revoked_and_passwords verifies actual Argon2id storage. test_password_change_revokes_sessions revokes both sessions, rejects the old password and accepts the new one |
| S21 | Secret redaction | test_no_sensitive_logs, test_privacy_and_production and test_production_rejects_demo_and_validates_schema check tested markers, production failures, write-only secret schemas and minimal output |

No real PWA, deployed TLS endpoint, external decision engines, production signing infrastructure, load environment or off-host storage were available for verification.

## Synchronization and incident lifecycle gate on 14 December 2026

Continuing from `4a1049d` with migration `0004`:

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
uv run --locked --group browser ruff check backend migrations tests browser_tests
uv run --locked --group browser ruff format --check backend migrations tests browser_tests
uv run --locked pytest -q --tb=short
uv run --locked --group browser pytest -q --tb=short browser_tests
```

Observed results:
- `ruff check`: `All checks passed!`
- `ruff format --check`: `51 files already formatted`
- Backend suite (`tests/`): **95 passed, 0 failed, 0 skipped in 57.43s**
- Chromium Playwright IndexedDB suite (`browser_tests/`): **6 passed, 0 failed, 0 skipped in 8.54s**
- Isolated CLI drill (`alembic upgrade head`, `alembic current`, `alembic check`, idempotent `seed`, `backup`, `restore`, `review`, `bootstrap`, `prune-access`): reported `0004 (head)`, `No new upgrade operations detected.`, `READY: ready TABLES: 36 PATHS: 25`.

### Synchronization mandatory test mapping

| Scenario | Test and observed evidence |
| --- | --- |
| First SOS submission | `test_lost_ack_and_canonical_identity`, `test_startup_and_openapi` |
| Same event retry | `test_lost_ack_and_canonical_identity`, `test_replay_and_conflict` |
| Lost acknowledgement followed by retry | `test_lost_ack_and_canonical_identity`, `test_lost_response_reload_and_permanent_error` |
| Concurrent duplicate submissions (separate DB connections) | `test_concurrent_replay_separate_connections` |
| Same ID with conflicting payload | `test_lost_ack_and_canonical_identity` |
| Unauthorized duplicate/status lookup | `test_guest_duplicate_and_correction_isolation`, `test_authenticated_cross_user_isolation`, `test_guest_status_and_replay` |
| Mixed valid and invalid batch | `test_mixed_and_ambiguous_inputs`, `test_clock_skew_causal_correction_and_non_finite` |
| Batch commit failure | `test_independent_commit_failure` |
| Worker failure after ingestion | `test_late_unlocated_and_processing_failure`, `test_failure_and_backoff`, `test_bad_output_requires_review` |
| Server restart after acknowledgement | `test_server_restart_after_ack`, `test_dependency_order_and_restart`, `test_restart_subprocess` |
| Old report received late | `test_late_unlocated_and_processing_failure` |
| Incorrect client clock | `test_clock_skew_causal_correction_and_non_finite`, `test_unknown_location_and_clock` |
| Missing location & invalid coordinates | `test_late_unlocated_and_processing_failure`, `test_mixed_and_ambiguous_inputs`, `test_strict_input` |
| Correction arriving before original report | `test_dependency_order_and_restart` |
| Competing corrections | `test_competing_branches_and_stale_result`, `test_out_of_order_competing_corrections` |
| Invalid correction cycles & cross-scope | `test_invalid_correction_graph`, `test_foreign_pending_parent_cannot_attach` |
| Multiple citizens reporting one incident | `test_independent_grouping_and_split` |
| Incorrect incident grouping corrected without data loss | `test_independent_grouping_and_split`, `test_grouping_correction` |
| Two browser tabs attempting synchronization | `test_two_indexeddb_tabs`, `test_multitab_lock_and_inflight_recovery` |
| Temporary network failure | `test_offline_and_real_reconnect`, `test_bounded_retries_pause_until_manual` |
| Permanent validation failure | `test_lost_response_reload_and_permanent_error` |
| Reconnection surge | `test_reconnect_pressure`, `test_concurrent_reconnection_surge` |
| Authentication-required operational event | `test_operational_authentication` |
| Legal and illegal incident transitions | `test_authorized_versioned_transitions`, `test_direct_assessment_to_resolution_shortcut` |
| Reopening an incident | `test_authorized_versioned_transitions`, `test_partial_needs_resolution_and_reopening` |
| Partial fulfillment without premature resolution | `test_partial_needs_resolution_and_reopening` |
| 10-state offline honesty progression | `test_honest_ten_state_progression` |

Arpit's React PWA on separate root `origin/main` (`645ae1c`, `frontend/`) was inspected at source/contract level (`outbox.ts`, `api/sync.ts`, `api/contracts.ts`, `components/SyncPanel.tsx`, `contracts/openapi.yaml`, `contracts/events.py`); Arpit's Playwright suite (`frontend/tests/*.spec.ts`) was not executed in this checkout because `frontend/` lives on `origin/main` and targets `/api/v1/sync/events`. Browser-level IndexedDB verification here executed `contracts/sync-client.mjs` and `browser_tests/fixture.html` against live FastAPI/SQLite in Chromium (`6/6` passing).

## Intelligence & decision-engine integration gate on 14 December 2026

Continuing from `77a46f7` with migration `0005` (`backend/persistence/v5.py`) and integrated `intelligence/`, `decision_engine/`, and `datasets/`:

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
uv run --locked --group browser ruff check backend migrations tests browser_tests
uv run --locked --group browser ruff format --check backend migrations tests browser_tests
uv run --locked pytest -q --tb=short
uv run --locked --group browser pytest -q --tb=short browser_tests
uv run --locked python -m pytest -q intelligence/tests decision_engine/tests/test_priority.py decision_engine/tests/test_silent_zones.py decision_engine/tests/test_allocation.py decision_engine/tests/test_routing.py
```

Observed results:
- `ruff check`: `All checks passed!`
- `ruff format`: `56 files left unchanged`
- Backend suite (`tests/`): **107 passed, 0 failed, 0 skipped in 58.32s**
- Chromium Playwright IndexedDB suite (`browser_tests/`): **6 passed, 0 failed, 0 skipped in 7.98s**
- Arpit intelligence & decision-engine suites (`intelligence/tests` + `test_priority.py`, `test_silent_zones.py`, `test_allocation.py`, `test_routing.py`): **181 passed, 0 failed, 0 skipped in 0.84s** (`networkx==3.7` resolved via `uv.lock`; `decision_engine/tests/test_simulation.py` was not included in the pass run because collecting it fails with `ModuleNotFoundError: No module named 'yaml'` since `pyyaml` and `jsonschema` are optional simulation dependencies outside the backend lockfile).
- Isolated CLI & migration drill (`0001` through `0005` `alembic upgrade`, `alembic current`, `alembic check`, `seed`, `bootstrap`, `review`, `prune-access`, `backup`, `restore`): observed `0005 (head)`, `No new upgrade operations detected.`, and `HEAD=0005 ready=ready tables=42 paths=32`.

### Intelligence & decision-engine mandatory test mapping

| Scenario | Test and observed evidence |
| --- | --- |
| Valid output from Arpit's actual module & probes | `test_valid_arpit_intelligence_and_probes` |
| Invalid / malformed output, negative counts, out-of-range scores, >4000-char NLP limit | `test_malformed_negative_out_of_range_and_long_text` |
| Missing fields stay unknown & high urgency with low confidence stays surfaced | `test_missing_fields_stay_unknown_and_high_urgency_low_confidence` |
| Engine exception after SOS ingestion, timeout, unavailable engine, unstoppable slot saturation, retry exhaustion -> manual_review | `test_timeout_unstoppable_slot_unavailable_and_exhaustion`, `test_malformed_negative_out_of_range_and_long_text` |
| Worker crash/restart during analysis & stale worker fence | `test_worker_crash_restart_and_stale_worker_fence` |
| Old assessment finishing after newer assessment / stale worker rejected cleanly (`superseded`) | `test_old_assessment_finishing_after_newer_assessment` |
| Conflicting observations, suspicious people estimate (`>= 10000`), grouping proposals | `test_conflicting_reports_suspicious_estimate_and_grouping_proposals` |
| Silent zones: missing connectivity vs confirmed loss, unavailable engine, stale after new telemetry | `test_silent_zones_missing_vs_confirmed_unavailable_and_stale` |
| Human override preserved against obsolete pre-override and newer AI runs + staleness signaling | `test_human_override_preserved_against_obsolete_and_newer_ai` |
| Reversible grouping invalidating proposed allocation plans while preserving dispatched assignments | `test_reversible_grouping_invalidates_plans_and_preserves_dispatched_tasks` |
| Multiple related reports not duplicating demand & end-to-end propose-to-approve compatibility | `test_correlated_reports_and_propose_to_approve_compatibility` |
| Malicious instructions in SOS text not triggering privileged operations | `test_malicious_prompt_injection_no_privileged_effects` |

## Inventory, allocation execution & custody gate on 14 December 2026

Continuing from `3b2280b` with migration `0006` (`backend/persistence/v6.py`) and `tests/test_inventory_execution.py`:

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'ResiliNet\venv-313'
$env:UV_LINK_MODE = 'copy'
uv run --locked --group browser ruff check backend migrations tests browser_tests
uv run --locked --group browser ruff format --check backend migrations tests browser_tests
uv run --locked pytest -q --tb=short
uv run --locked --group browser pytest -q --tb=short browser_tests
uv run --locked python -m pytest -q intelligence/tests decision_engine/tests/test_priority.py decision_engine/tests/test_silent_zones.py decision_engine/tests/test_allocation.py decision_engine/tests/test_routing.py
```

Observed results:
- `ruff check`: `All checks passed!`
- `ruff format --check`: `62 files already formatted`
- Backend suite (`tests/`): **119 passed, 0 failed, 0 skipped in 116.66s**
- Chromium Playwright IndexedDB suite (`browser_tests/`): **6 passed, 0 failed, 0 skipped in 11.82s**
- Arpit intelligence & decision-engine suites (`intelligence/tests` + `test_priority.py`, `test_silent_zones.py`, `test_allocation.py`, `test_routing.py`): **181 passed, 0 failed, 0 skipped in 1.39s** (`decision_engine/tests/test_simulation.py` was not included in the passing run because collecting it fails with `ModuleNotFoundError: No module named 'yaml'` since `pyyaml` and `jsonschema` are optional simulation dependencies outside `uv.lock`).
- Isolated CLI & migration drill (`0001` through `0006` `alembic upgrade`, `alembic current`, `alembic check`, `seed`, `bootstrap`, `review`, `prune-access`, `backup`, `restore`): observed `0006 (head)`, `No new upgrade operations detected.`, and `HEAD=0006 ready=ready tables=50 paths=48`.

### Inventory, allocation execution & custody mandatory test mapping

| Scenario | Test and observed evidence |
| --- | --- |
| Reservation sufficiency, zero/negative/float rejection, indivisible/incompatible units, unit conversion (`L -> mL`), separate warehouse inventories, unauthorized role rejection | `test_reservation_sufficiency_units_binary_floats_and_warehouses` |
| Competing simultaneous reservations (`100` stock vs `80` and `70` under `Barrier(2)`), SQLite `CHECK` custody invariants | `test_concurrent_competing_reservations_100_vs_80_and_70` |
| Concurrent demand overcommitment (`20` need vs dual `20` race), authorized contingency override with reason | `test_concurrent_demand_overcommitment_and_contingency_override` |
| Multi-item atomic `all_or_nothing` rollback vs explicit `partial` policy preserving unmet demand and open incident | `test_multi_item_atomic_rollback_and_explicit_partial_policy` |
| Duplicate execution idempotency replay, conflicting `request_id` payload (`409`), halfway SQLite trigger transaction rollback | `test_idempotent_execution_conflict_and_halfway_tx_rollback` |
| Stale inventory, demand & zone snapshots rejected while unrelated warehouse/incident/zone changes remain valid | `test_stale_inventory_demand_zone_and_unrelated_changes` |
| Expired/damaged lots excluded from snapshots & execution, FEFO valid-lot allocation, pre-pickup expiry flags `reconciliation_required` | `test_expired_and_unsuitable_stock_excluded_and_pre_pickup_expiry` |
| Silent-zone assessments reach Arpit `plan_allocations` & `unmet_escalations`; blocked hazard excludes unreachable incident | `test_silent_zone_reaches_arpit_allocation_and_blocked_hazards` |
| Medical restriction safeguard requires clinical approval reason; arbitrary client status mutations blocked | `test_medical_safeguard_and_no_arbitrary_status` |
| Full custody lifecycle (`100 -> reserve 40 -> partial pickup 15+25 -> dispatch -> partial deliver 10+15 -> reject excess 16 -> return 15 -> repeat return blocked -> final 75 warehouse, 25 delivered, 0 reserved, 0 in transit`) | `test_full_custody_lifecycle_100_reserve_40_pickup_40_deliver_25_return_15` |
| Wrong volunteer rejected (`404`); pre-pickup cancel releases once & reopens demand; post-pickup cancel never fabricates stock & reconciles cleanly | `test_pre_and_post_pickup_cancellation_and_ownership` |
| Audited damage shortfall trims reserves & flags `reconciliation_required`, cross-warehouse transfer, `restock`, `count_adjustment`, duplicate JSON key rejection, and DB restart persistence | `test_physical_reconciliation_transfer_and_db_restart` |

### Hazard Governance & Safe NetworkX Routing (`tests/test_hazards_routing.py`, `tests/test_storage.py`, `tests/test_api.py`, `tests/test_live.py`)

Verified across `125 passed` backend tests (`tests/test_hazards_routing.py`: `6 passed in 13.52s`), `6 passed in 9.18s` browser tests (`browser_tests/`), and `181 passed in 0.76s` Arpit module tests (`intelligence/tests` + `decision_engine/tests`, excluding `decision_engine/tests/test_simulation.py` which raises `ModuleNotFoundError: No module named 'yaml'`).

| Case | Test |
| --- | --- |
| Citizen/volunteer hazard observation, replay idempotency, conflicting report preservation, unauthorized confirm/clear rejection (`403`), precautionary `temporarily_restricted`, coordinator confirmation & clearance | `test_hazard_observation_auth_replay_contradiction_precaution_clearance` |
| Missing location & unmatched `road_id` allowed without `(0, 0)` fabrication, swapped GeoJSON `[lat, lon]` & malformed coordinate `422` rejection, 6h staleness expiring `cleared` -> `stale_unknown` while keeping `confirmed_blocked` active | `test_stale_hazard_unknown_location_and_coordinate_ordering` |
| Two-route graph fixture (`A->B->D` 200m vs `A->C->D` 500m), `e1` closure invalidating route & dynamically recalculating `[e3, e4]`, closing both producing `no_feasible_route` (`KNOWN_ROAD_CLOSURES`) with stock custody preserved | `test_two_route_graph_closure_alternative_and_no_feasible_route` |
| Unsupported travel mode (`422`), disconnected destination node `E` (`DISCONNECTED_GRAPH`), vehicle mass/mode restrictions (`VEHICLE_RESTRICTED`), and rogue `plan_route` outputs rejected for overweight or hazard-blocked edges | `test_disconnected_graph_modes_mass_limits_and_malformed_engine_output` |
| Concurrent late worker route calculation fenced as `superseded` without overwriting newer route, and destination/mode change invalidating active route | `test_stale_late_route_finish_and_destination_mode_invalidation` |
| Atomic dispatch gate (`409` on stale/unverified hazard route or unauthorized volunteer override), alternative recalculation + volunteer offline ack (`map_tiles_status`, `offline_caveat`), in-transit hazard alert, and simulation contamination block (`409 simulation_contamination_blocked`) | `test_atomic_dispatch_gate_after_hazard_change_and_offline_volunteer` |
| Stage 7 index query plan checks (`ix_road_edges_nodes`, `ix_auth_hazards_road`, `ix_hazard_reports_target`, `ix_route_states_status`, `ix_route_records_assign`), OpenAPI path count (`60`), and `0007` readiness (`HEAD=0007`, `59` app tables / `60` SQLite tables) | `test_storage.py`, `test_api.py`, `test_live.py` |

### Delivery Lifecycle & Cryptographic Trust (`tests/test_deliveries_trust.py`, `tests/test_storage.py`, `tests/test_api.py`, `tests/test_live.py`)

Verified across `130 passed in 159.95s` backend tests (`tests/test_deliveries_trust.py`: `5 passed in 15.50s`), `6 passed in 12.82s` browser tests (`browser_tests/`), and `181 passed in 1.38s` Arpit module tests (`intelligence/tests` + `decision_engine/tests`, excluding `decision_engine/tests/test_simulation.py` which fails collection with `ModuleNotFoundError: No module named 'yaml'`).

| Case | Test |
| --- | --- |
| Valid confirmation, wrong volunteer (`404`), citizen (`403`), wrong disaster (`404`), unpicked assignment (`409`), excess custody (`409`), partial deliveries (`15` + `10`), concurrent delivery race (`ThreadPoolExecutor`), idempotent replay/lost-ack recovery (`expected_version` retry), conflicting payload (`409`), and zero duplicate warehouse `on_hand` deduction (`delta_on_hand=0`) | `test_delivery_authorization_partials_concurrency_and_idempotency` |
| Offline sync with expired session (`authentication_required`), volunteer reassigned while offline preserving observation in `needs_review` without mutating stock, direct volunteer confirm blocked (`409`), coordinator evidence review + assignment-change reconciliation confirmation | `test_offline_expired_auth_reassignment_and_observation_confirmation` |
| Signing outage after delivery commit (`retryable_failure` without rolling back delivery), simulated post-sign crash recovery before DB persist, expired lease handover & stale worker fencing (`complete_receipt_job` returns `False`), concurrent duplicate signing-worker race (`[False, True]`) | `test_signing_worker_failures_concurrency_crash_and_stale_fence` |
| Production missing key dir fail-closed, private keys omitted from public endpoints/logs, sensitive PII excluded from RFC 8785 receipts, evidence vs signature separation (`physical_delivery_confirmed` `False` until `verified_evidence`), zero side effects across repeated `/api/receipts/verify`, tampered quantity/assignment/disaster/unit/key/issuer, attacker Ed25519 key & extra `public_key_b64` rejection (`422`), malformed sig (`422`), backend restart retaining active trust, key rotation preserving `valid_retired`, revoked/compromised key trust rejection & warning | `test_receipt_verification_tampering_attackers_pii_rotation_revocation_and_restart` |
| Incident partial-needs resolution blocked (`409`), coordinator delivery correction reversing erroneous quantities back into `in_transit_qty` via `count_adjustment`, replacement linked receipt (`supersedes_delivery_id`, `supersedes_receipt_id`), original receipt marked `superseded`, immutable rows retained | `test_delivery_correction_preserves_originals_and_partial_incident_honesty` |
| Stage 8 index query plan checks (`ix_deliv_obs_records_assign`, `ix_deliv_obs_state`, `ix_delivery_records_assign`, `ix_delivery_states_sig`, `ix_signing_keys_status`, `ix_receipt_jobs_due`, `ix_receipt_records_assign`, `ix_delivery_corr_orig`), OpenAPI path count (`70`), and `0008` readiness (`HEAD=0008`, `68` app tables / `69` SQLite tables) | `test_storage.py`, `test_api.py`, `test_live.py` |

### Citizen GPS, Responder Missions, Foreground Telemetry, Live AI, Simulation Sandbox & Geo Polylines (`0009`, `tests/test_gps_telemetry_missions.py`, `tests/test_live_simulation_geo.py`)

Verified on branch `feat/backend-final` across **154 passed in `tests/` (`0` failed, `0` skipped)**, **7 passed in `browser_tests/`**, **32 passed in `frontend/` Playwright**, and **191 passed in `intelligence/tests` + `decision_engine/tests`** (`decision_engine/tests/test_simulation.py` requires optional `yaml`/`jsonschema` outside `uv.lock`). See [`../BACKEND_FINAL_VERIFICATION.md`](../BACKEND_FINAL_VERIFICATION.md).

| Case | Test |
| --- | --- |
| Structured citizen GPS (`latitude`, `longitude`, `accuracy_m`, `source`, `captured_at`, `landmark`, `zone_id`), duplicate idempotent replay (`200`), conflicting GPS rejection (`409`), and restart persistence across new ASGI app instance | `test_citizen_gps_persistence_idempotency_conflict_and_restart` |
| Missing GPS preserved (`location_status: "unavailable"`), out-of-range/unpaired coords & unknown `zone_id` (`422`), stale timestamp flagging (`clock_suspect: true`), guest `/status` PII omission, cross-citizen/volunteer/cross-disaster isolation (`404` / `401`) | `test_citizen_gps_missing_invalid_stale_and_authorization` |
| Scoped responder mission retrieval (`401`/`403`/`404`), `assigned -> acknowledged -> en_route -> arrived` state enforcement (`409` out-of-order & duplicate ack), custody separation (no auto-pickup/auto-delivery), mid-mission reassignment locking prior volunteer (`409 assignment_reassigned`), cancel blocking, and `0` reconciliation findings | `test_responder_mission_lifecycle_access_and_safety_guards` |
| Route closure hazard invalidating calculated route and blocking mission transition to `en_route` (`409 route_stale` / `route_blocked_by_hazard`) | `test_en_route_blocked_by_invalidated_route` |
| Explicit `/location-sharing/start` consent gate (`409 sharing_inactive` prior), availability transitions, coordinator-only `/positions` (`403` otherwise), `user_id` spoofing & future clock rejection (`422`), out-of-order delayed sample (`ignored_stale`), log coordinate redaction, monotonic stop barrier across `/api/sync` (`sharing_stopped`), `<= 50` rolling event retention window, and `fresh`/`stale` classification | `test_responder_telemetry_consent_out_of_order_stop_barrier_and_window` |
| Read-only `POST .../intelligence/analyze` delegating to Arpit `intelligence.review_sos` (`advisory_only: true`, `persisted: false`), `403` citizen guard, zero DB writes, and explicit `503 engine_unavailable` on simulated failure/timeout | `test_live_sos_intelligence_analysis_read_only_and_degraded_honesty` |
| Read-only `POST .../simulation/run` delegating to `decision_engine.orchestrator.run_live_simulation` + `review_sos` + `fuse_evidence`, deterministic seed hashing, `403` volunteer/citizen guard, `422` bad references, and zero DB mutations | `test_live_simulation_api_determinism_isolation_and_permissions` |
| Multi-vertex road polyline storage & directional stitching, honest `straight_endpoints` without fabrication, `/roads/nearest` Haversine snapping & NaN/range rejection (`422`), connected E2E SOS -> pickup -> telemetry -> deliver -> Ed25519 verify -> `/api/dashboard` `freshness` & `?since=` incremental polling with `0` reconciliation findings | `test_road_edge_polyline_stitching_snapping_and_connected_dashboard_workflow` |
