# Reconcile a disaster operation

## Run the read-only check

Use a coordinator session for the selected disaster. The exercise desk has a consistency check. The same check is available from PowerShell with an active access token in `$token` and the operation UUID in `$scope`.

```powershell
$headers = @{ Authorization = "Bearer $token" }
$root = "http://127.0.0.1:8000/api/disasters/$scope"
$result = Invoke-RestMethod -Method Get -Uri "$root/reconciliation" -Headers $headers
$result | Select-Object as_of,total,checked_receipts,truncated
$result.discrepancies | Group-Object code | Select-Object Name,Count
```

`backend/reconciliation.py` runs one read transaction. The result contains `schema_version`, `disaster_id`, UTC `as_of`, finding count `total`, `checked_receipts`, up to 200 `{code, entity_id}` entries and `truncated`. A single entity can have multiple findings. Keep IDs in the restricted review record. The API limits scans and may return 429. Use a protected restored copy for large investigations. A scan reads all relevant records and checks signatures individually. SQLite also checks foreign keys across the file, then the service filters the results to the requested scope.

## Triage

| Finding                                                                                                      | Inspect before authorizing any change                                                                                                                                                              |
| ------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `intake`, `missing_report`, `orphan_job`, `missing_link_job`, `duplicate_processing`, `processing_effect`    | Compare the immutable event, intake audit, versioned report links, jobs and results. Different input versions can legitimately generate distinct jobs. Preserve the original request and identity. |
| `expired_lease`                                                                                              | Check worker health, queue age, attempts and clock. Restart the appropriate worker and let a fresh claim fence the previous owner. Investigate manual review separately.                           |
| `incident_link`, `assignment`, `assignment_items`, `foreign_key:*`, `transition_actor`, `illegal_transition` | Check operation, actor membership, incident history, assignment items and audit records. Current membership cannot reconstruct every historical permission.                                        |
| `custody`, `lot_holds`, `lot_balance`, `reservation`, `ledger`, `overcommit`                                 | Compare movement sums, source lots, reserved amounts, pickup, custody, delivered, returned and loss quantities. Inspect explicit contingency approvals before classifying an overcommitment.       |
| `obsolete_route`                                                                                             | Stop dispatch. Recheck the endpoint, mode, road graph, hazards and route versions. Request recalculation against current inputs.                                                                   |
| `signing`, `receipt_link`, `receipt_binding`, `key_registry`, `receipt_trust`, `malformed_receipt`           | Compare delivery, signing job, persisted payload, registration, key history and receipt. Quarantine disputed evidence. A revoked key may still validate mathematically.                            |
| `obsolete_evidence`                                                                                          | A partial or resolved incident relies on a reversed or superseded delivery. Reassess or reopen and gather current independent evidence.                                                            |

## Authorized corrections

Freeze affected execution while investigating. Take a consistent backup and retain the discrepancy report, correlation IDs and independent field records. Use the scoped paths below relative to `$root`. Read the latest versions first. Send `schema_version: 1` and a fresh `request_id` for each new command. Reuse the exact command on an uncertain response. A 409 calls for inspection before any replacement command.

| Command                                          | Required authorization and effect                                                                                                                                                                                         |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /inventory/{stock_id}/adjust`              | Coordinator with inventory write. Supply `expected_version`, `kind`, `reason`, lot and unit-aware delta or suitability. A physical count adjustment records a movement. It cannot repair a corrupt historical ledger.     |
| `POST /assignments/{assignment_id}/reconcile`    | Coordinator with inventory write. Supply `expected_version`, `reason` and item references with `lost_quantity` and unit as applicable. Record actual returns via `/return`. Avoid manufacturing a return to clear a loss. |
| `PUT /delivery-observations/{event_id}/review`   | A different coordinator records a decision and reason. This review uses the event ID and a single immutable decision. A rejected event cannot be promoted.                                                                |
| `POST /delivery-observations/{event_id}/confirm` | Owner or authorized coordinator. Include `expected_assignment_version`. A changed assignment requires coordinator reconciliation with `reconcile_assignment_change` and a reason.                                         |
| `POST /deliveries/{delivery_id}/correct`         | Coordinator, `expected_assignment_version`, `reason`, `action_kind` of `reverse` or `correct`. Only the latter supplies `replacement_items`. The original persists. A replacement needs fresh review and signing.         |
| `PUT /incidents/{incident_id}/state`             | Coordinator, `expected_version`, `state` and a permitted reason. Reopen with `assessing_needs` and `new_information`. A subsequent field review must cite eligible event IDs.                                             |

Re-run the check and compare with the movement history and authorized audit entries. Escalate unexplained gaps, broken immutable history or trust failures to the data custodian. Restore a verified snapshot into a separate database and compare it before any approved cutover. There is no blanket repair command. A zero count verifies the checked invariants at that instant. Physical quantities, travel conditions, identity proofing and compromised administrators require independent controls.

## Backup and recovery

Run the following from the configured shell in the [handoff](HANDOFF.md). Choose new destinations outside synced folders. Use the SQLite online backup API through the CLI so committed WAL contents are included.

```powershell
$backup = Join-Path $dir 'backup.sqlite3'
$restored = Join-Path $dir 'restore.sqlite3'
uv run --locked --group browser python -m backend.maintenance backup $backup
uv run --locked --group browser python -m backend.maintenance restore $backup $restored
```

In an isolated process set `RESILINET_DB_PATH` to the restored file. Confirm the revision, readiness, operation counts, last movement balances, job states and signatures before starting workers. Invalidate restored sessions as appropriate and reconcile writes made after the snapshot. Restrict, encrypt and separately back up signing keys under a recovery policy. Verify public key fingerprints independently. Historical verification needs the registry and public keys. New signing requires the protected private key or authorized rotation. Never provision an unrelated key under an existing ID. The [acceptance test](../../browser_tests/test_acceptance.py) compares records across restore and verifies two receipts without private key material in the restored database.
