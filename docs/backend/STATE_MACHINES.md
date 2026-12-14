# State machines

## Phase 8B on `feat/backend-final`

Use the [current verification record](PHASE_8B_STATUS.md), [API guide](PHASE_8B_ENDPOINTS.md), [field index](PHASE_8B_FIELDS.md) and [Windows launcher](../WINDOWS_INTEGRATION_STARTUP.md). Revision `0010` has 80 application tables and 129 FastAPI paths. The sections below retain earlier integration history. Where startup, schema or endpoints differ, use these Phase 8B references.

Accepting or taking custody acquires the disaster and responder lock before stock movement. A hold retains it. Decline before pickup preserves the reservation and history. Reassignment during transit preserves custody for reconciliation. Mission, assignment, incident and receipt states progress separately. The migration backfills accepted locks and refuses conflicting legacy owners. Inspect each conflict before migration. Restore a verified backup to a separate directory if necessary.

A sharing epoch and sequence fence delayed fixes. The coordinator receives historical freshness even after a restart. A worker heartbeat is independent of queue depth. The isolated exercise stores only scoped run state and command history in the live database. Reset never removes operational rows.

## Integration rules

- The connected citizen flow persists the submission and capability before sending. A short IndexedDB transaction claims the batch. Matching operation, batch, index, event and receipt time are required for acknowledgment. Invalid and conflicting events require review. Transient failures leave pending retries. Legacy exercise stores are separate.
- Coordinators group reports by expected link version. The backend supersedes prior work and increments affected incident versions. A confirmed need and a human priority override are distinct audited commands. Reopening returns a closed incident to assessment with new information.
- An approved plan still has no stock effect. Execution binds the volunteer and reserves supplies. Pickup records custody. Dispatch checks the same global graph and hazard revisions as route invalidation. Clearance can restore a previously impossible route.
- A volunteer can capture an observation while offline in an authenticated view. Sync submits evidence before a separate idempotent confirmation. Stale or reassigned observations can require review. A local item stays queued until confirmed or marked for review. Signing occurs independently after commit. See [authorized corrections](RECONCILIATION.md).

## Ingestion and grouping

| From | Event and guard | Committed effect |
| --- | --- | --- |
| Unseen | Valid v1 SOS, active operation, guest or scoped account | Original, `sos_events` (`ready` or `pending_dependency`), pending job and audit in one commit, 202 (or `"accepted"`/`"pending_dependency"` in `/api/sync`) |
| Accepted (`ready` or `pending_dependency`) | Same author or unexpired guest capability and identical canonical fingerprint | Original acknowledgement identifiers and receipt time, 200 `duplicate` (or `pending_dependency` if parent still missing) |
| Accepted (`review` or `rejected`) | Identical replay of a conflicted/stale/rejected correction branch | 409 (`conflict`) with stored reason; original report and review state remain preserved |
| Accepted | Different author, missing/expired capability or changed canonical fingerprint | 409 `conflict`, no changes |
| Correction (`corrects_event_id`) | Self-reference, dependency cycle, cross-user parent or invalid schema | 422 `dependency_cycle`/`invalid_request` or 409 `conflict`, no writes |
| `pending_dependency` | Parent SOS ingested cleanly by same author/capability; matching `event_version = parent.event_version + 1`; no sibling branch | Resolves `parent_id`, `root_id`, `status = "ready"` (`drain` up to 32 per tx; worker polling drains remaining) |
| `pending_dependency` or `ready` parent | Competing branch (`sibling` exists on same parent), mismatched `expected_version`, or rejected/cross-user parent | Affected derived branches move to `review` (`competing_corrections`/`stale_version`) or `rejected` (`conflict`), non-completed jobs move to `manual_review`, original root stays eligible |
| Any | Validation, authorization or commit fails | No success. Roll back failed transaction. Retry uncertain outcomes under the same ID |
| Ungrouped root SOS, link version 0 | Operator submits expected_version 0 and an explicit incident UUID (corrections refused with `group_original_only`) | Create an open group only when create_incident is true, otherwise require an existing open group |
| Linked or previously unlinked | Operator supplies current expected_version and a changed target | Append link at version +1. Null unlinks. Advance affected incident versions and queue a new input |
| Any link | Identical change_id, author and input | Return prior result without reapplying it. Conflicting reuse or stale expected_version returns 409 |

New SOS events do not create incidents. Multiple reports may share one incident. Superseding a link preserves every original and prior assessment. Delivery observations also preserve the submitted evidence.

## Offline client outbox (`contracts/sync-client.mjs`)

| Current | Condition | Next and effects |
| --- | --- | --- |
| `saved_locally` / `awaiting_sync` / `pending_dependency` | Due (`retryAt <= now`) or manual retry; acquires Web Lock (or lease check) | Persist `sync_in_progress` with `claim` UUID and `leaseUntil` in IndexedDB before `fetch` |
| `sync_in_progress` | Crash/reload or expired lease (`leaseUntil <= now`) | Reclaim to `awaiting_sync`, clear `claim` and `retryAt`, eligible for retry |
| `sync_in_progress` | Matching `claim` receives `accepted` or `duplicate` with `server_ref`, `received_at`, `job_id` | Store durable receipt (`received_by_server`) and remove from pending outbox; lookup server status via `GET .../status?details=true` |
| `sync_in_progress` | `invalid`, `conflict`, or `authentication_required` | Move to terminal/paused state (`invalid`, `conflict`, or `authentication_required`); never retry permanently invalid/conflicting payloads automatically |
| `sync_in_progress` | `retryable_error`, `pending_dependency`, 429/5xx, or network/timeout error | Exponential backoff with jitter (capped at 300s, honoring `Retry-After`) up to `MAX_ATTEMPTS = 6`; move to `retry_paused` when exhausted until manual retry |

## Incident lifecycle transitions (`backend/incidents.py`)

| From | Allowed targets | Guards and effects |
| --- | --- | --- |
| `reported` | `assessing_needs`, `response_pending`, `manual_review`, `cancelled` | Coordinator only, matching `expected_version`; `response_pending` requires non-empty valid `needs` |
| `assessing_needs` | `response_pending`, `response_in_progress`, `partially_fulfilled`, `resolved`, `manual_review`, `cancelled` | `response_in_progress` requires a dispatched assignment; `partially_fulfilled`/`resolved` require `reason = "field_review"`, non-empty `needs` and verified owner delivery evidence |
| `response_pending` | `assessing_needs`, `response_in_progress`, `partially_fulfilled`, `resolved`, `manual_review`, `cancelled` | Same dispatch and verified evidence guards; water delivery never satisfies an outstanding medical need |
| `response_in_progress` | `assessing_needs`, `partially_fulfilled`, `resolved`, `manual_review`, `cancelled` | Same verified coverage check; `partially_fulfilled` requires partial (>0, not complete) coverage |
| `partially_fulfilled` | `assessing_needs`, `response_in_progress`, `partially_fulfilled`, `resolved`, `manual_review`, `cancelled` | Monotonic need quantities; `resolved` closes incident only when all needs are covered |
| `manual_review` | `assessing_needs`, `response_pending`, `cancelled` | Coordinator review recovery |
| `resolved` / `cancelled` | `assessing_needs` | Reopening requires `reason = "new_information"`, reopens `incidents.status = "open"`, resets prior `evidence_event_ids` and ignores deliveries received before reopening |

Exact `request_id` replay by the same coordinator on the same incident with matching payload returns the recorded historical `Phase` snapshot without reapplying state changes. Changed actor, incident or payload returns `409 conflict`.

## Versioned intelligence, override and silent-zone lifecycles (0005)

### Report assessment history (`report_intelligence.status`)

```
claim(job) + AnalysisSnapshot(input_version, incident_version, evidence_revision, snapshot_fingerprint)
   ├── [malformed/out-of-range AI output / >4000 char NLP limit] ──► job: manual_review (no report_intelligence row; SOS preserved)
   ├── [engine unavailable / timeout / busy slot] ─────────────────► job: retryable_failure (exponential backoff -> manual_review after max_attempts)
   └── [valid output] ──► check incidents.version > snapshot.incident_version OR cur_state.evidence_revision > snapshot.evidence_revision OR status != 'open'
            ├── true  ──► insert report_intelligence(status='superseded'), audit job.superseded; current state untouched
            └── false ──► mark prior active row 'superseded', insert report_intelligence(status='active'), audit job.completed
```

SQLite trigger `protect_report_intel_state` forbids reverting `superseded -> active`.

### Human override & staleness (`incident_intelligence_state`)

- Initial state has `override_id = NULL`, `stale = 0`, `override_stale = 0`.
- Authorized coordinator `POST /incidents/{incident_id}/override` with matching `expected_version == incidents.version` increments `incidents.version`, appends an immutable `human_overrides` row, sets `override_id`, and clears `stale = 0`, `override_stale = 0`, `requires_review = 0`.
- Regrouping (`PUT .../incidents`) or correction resolution calls `mark_incident_stale(...)`: sets `stale = 1`, `requires_review = 1`, increments `evidence_revision`, and sets `override_stale = 1` whenever `override_id IS NOT NULL` (leaving human numbers intact).
- Non-obsolete AI completion when `override_id IS NOT NULL` sets `override_stale = 1` and `requires_review = 1` without replacing the human override's `urgency_score`, `confidence_score`, `priority_score`, or `people_estimate`; an obsolete pre-override AI job is archived as `superseded` without flipping `override_stale`.

### Silent-zone & allocation plan staleness

- `zone_assessments.stale`: `0` on creation -> `1` (one-way trigger `protect_zone_assessment_stale`) when new telemetry is uploaded (`PUT /zones/{zone_id}/telemetry`). Calling `POST /zones/assess` writes a new assessment (`stale = 0`) preserving historical rows.
- `allocation_plan_states.stale`: `0` on `POST /allocations/propose` -> `1` with `stale_reason` whenever `mark_incident_stale(...)` marks a referenced incident after regrouping or correction resolution; `operations.approve(...)` rejects stale plans with `409 stale_version`.

## Processing

| Current | Condition | Next and effects |
| --- | --- | --- |
| pending or retryable_failure | next_retry_at reached, attempts remain | processing. Increment attempt_count and claim_version, set worker_id and lease_until |
| processing | Lease expired with attempts left | processing under a fresh fence, even when the same worker ID is reused |
| processing | Lease expired at attempt limit | manual_review with lease_exhausted, cleared lease on next poll |
| processing | Valid result and applicable grouping | completed with completed_at, report analysis, optional incident version and assessment, and audit, all in one commit |
| processing | Temporary adapter error | retryable_failure with engine_failure and jittered next_retry_at, or manual_review if exhausted |
| processing | PermanentFailure or invalid response | manual_review with invalid_analysis |
| pending, processing or retryable_failure | Grouping changes | manual_review with superseded and a new pending job bound to the latest link |
| Any | Stale completion or failure attempt | No writes from the stale worker |
| completed or manual_review | Normal worker poll | Terminal. Preserve the row. Use the local review command to inspect failures |

The worker reads the clock after obtaining the writer lock. The claim commits before analysis. Completion conditionally updates the row matching scope, job ID, event ID, input version, processing state, worker, fence and a strictly live lease. It checks the current link in that same transaction. If any later insert fails, the completion and related updates roll back. Retry delay is sampled uniformly from half to all of min(300, 2^attempt_count) seconds. Defaults are five attempts and a 60-second lease. A stopped worker needs another process to poll. There is no heartbeat. An overlong computation may run twice. Adapters must be side-effect-free.

## Sessions, grants and evidence

- Registration-free guest intake stores a scoped secret digest atomically. Private access expires 30 days later. Losing or expiring the capability leaves the report and its job intact.
- Login verifies Argon2id then rechecks the active identity and credential hash under lock before creating a session. Valid signed sessions expire or move to revoked at logout. A permission or password change revokes the user's outstanding sessions. Inactive members have no operational permissions after login.
- A command with a fresh request_id and current expected_version executes and records its result with the audit event. Same-author exact replay recovers the result. Authorization is rechecked before replay. Changed identity, action, target or content conflicts.
- Active owner evidence enters submitted. Former matched ownership, stale version, changed assignment state and coordinator-assisted recovery enter needs_review. Unauthenticated or unrecognized submissions stay queued on the client. No implicit stock or verification changes occur.
- A separate coordinator records one verified_evidence or rejected decision with a reason code. Neither state represents final physical delivery. Reassignment appends the old owner and previous version. This permits prior-owner evidence review without granting access to current task details.

## Assignment execution, custody and reconciliation lifecycle (`backend/inventory_ops.py`)

No endpoint accepts a client-supplied target `status`; every transition runs through an explicit authenticated command with `request_id` idempotency and optimistic `expected_version`.

```
proposal (plans: proposed/approved)
   ├── POST /plans/{id}/execute ──► reserved (v2: planned) [or direct POST /allocations/reserve]
   │        ├── POST /assignments/{id}/cancel  ──► cancelled (releases warehouse reserves; reopens demand)
   │        ├── POST /assignments/{id}/fail    ──► failed (releases reserves)
   │        ├── POST /assignments/{id}/hold    ──► held (keeps reserves)
   │        └── POST /assignments/{id}/pickup  ──► picked_up (v2: dispatched; deducts on_hand & reserved once)
   │                 ├── [more reserved_qty remains] ──► POST /assignments/{id}/pickup
   │                 ├── POST /assignments/{id}/dispatch ──► in_transit (v2: dispatched)
   │                 ├── POST /assignments/{id}/deliver  ──► partially_delivered / fully_delivered (v2: completed)
   │                 ├── POST /assignments/{id}/return   ──► returned (restores warehouse on_hand)
   │                 └── POST /assignments/{id}/cancel | /fail (with in_transit > 0)
   │                          ──► reconciliation_required (NEVER fabricates returned stock)
   │                                   ├── POST /assignments/{id}/return (physical return)
   │                                   └── POST /assignments/{id}/reconcile (audited transit loss -> partially_delivered/returned/failed)
```

Physical warehouse loss (`POST /inventory/{stock_id}/adjust`) or lot invalidation that reduces eligible `on_hand` below unpicked `reserved` trims `reserved_qty` atomically (`reconcile_release`) and moves affected unpicked assignments into `reconciliation_required`.

## Hazard operational state machine (`0007`, `backend/hazards_ops.py`)

```
unverified / under_review
   │  (life-threatening: bridge_collapse/flooding/landslide >= 0.80 or >= 0.85 severity)
   ├──► temporarily_restricted (precautionary=1; review deadline +2h)
   │  (conflicting severity/modes across preserved reports)
   ├──► under_review (conflict_flag=1)
   │  (coordinator decision: POST /hazards/{hazard_id}/decision)
   ├──► confirmed_blocked / confirmed_restricted
   ├──► cleared ──(staleness >= 6h via expire-stale)──► stale_unknown
```

- Unverified citizen/volunteer reports can tighten precautions or flag `conflict_flag = 1`, but never downgrade `confirmed_blocked`, `confirmed_restricted`, or `temporarily_restricted`, and never clear active restrictions.
- Stale blocked/restricted hazards remain active and flagged `stale=True`; only `cleared` and `unverified` expire to `stale_unknown`.

## Versioned route & dispatch safety state machine (`0007`, `backend/routing_ops.py`, `backend/inventory_ops.py`)

```
pending ──(calculate + validate)──► feasible ◄──(recalculate pending job)── stale
   │                                   │                                        ▲
   └────────(no path / blocked)────────┴──► no_feasible_route (manual review)  │
                                       │                                        │
                          hazard/graph/destination/mode change ─────────────────┘
```

- `POST /assignments/{assignment_id}/route/calculate` computes and stores an immutable `route_records` entry (`status = "feasible"` | `"no_feasible_route"` | `"superseded"`); computing a route never transitions the assignment to `in_transit`.
- `POST /assignments/{assignment_id}/dispatch` atomically verifies inside `BEGIN IMMEDIATE` (when a disaster `road_graphs` or `assignment_route_states` exists or `require_verified_route=True`) that the assignment holds a `feasible` route matching current `graph_version` and `hazard_version`, traverses zero active/confirmed hazard-blocked roads, and carries coordinator `override_reason` if `requires_manual_review=1`.

## Delivery validation, evidence, signing, and correction states (`0008`, `backend/delivery_ops.py`, `backend/receipt_worker.py`, `backend/trust_ops.py`)

```
Delivery Observation:
  reported / pending_review ──(validate custody)──► validated / reconciled

Validated Delivery Record Status:
  current ──(reverse)───────────────────────────► corrected
     └────(correct with replacement delivery)───► superseded (links superseding_delivery_id)

Receipt Signing Status:
  signature_pending ──(worker claim + Ed25519 + self-verify)──► signed
         │
         └──(missing key / error)──► signing_failed (delivery preserved; job retryable_failure / manual_review)

Independent Physical Evidence Status (tracked separately from signature):
  none / submitted / needs_review ──(coordinator review)──► verified_evidence / rejected

Signing Key Lifecycle:
  active ──(controlled rotation)──► retired (still trusted for prior receipts; cannot sign new)
     └────(revoke)────────────────► revoked (compromised flag + warning; untrusted_issuer)
```

- A valid Ed25519 `server_attested` signature verifies record integrity and recognized server key issuance ONLY; `physical_delivery_confirmed` is `True` strictly when independent field `evidence_status == "verified_evidence"`.
- A retired key preserves trust (`valid_retired`) across rotations; a revoked key yields `revoked_untrusted` (`cryptographic_valid` evaluated independently of `trusted_issuer`) and warns that an untrusted timestamp cannot prove signing occurred before compromise.

## Review after a delivery change

Only an explicit confirmation can promote an offline observation. A rejected review cannot be promoted. For assignments with custody records, partial fulfillment and resolution count only current validated quantities tied to independently verified owner events. Distinct partial deliveries can add together. Legacy reports without custody retain the conservative maximum per task and resource.

Corrected or reversed events cannot support new transitions. The checker flags any existing partial or resolved state relying on obsolete evidence. A coordinator must reassess or reopen the incident. The next transition removes stale references and preserves earlier history. A replacement starts in `needs_review`. See the [review procedure](RECONCILIATION.md).

## Responder mission lifecycle & location-sharing state machines (0009, `backend/responders.py`)

```
Responder Mission Status (`assignment_mission_states`, separate from custody):
  assigned ──(POST /acknowledge)──► acknowledged ──(POST /mission-status: en_route + route safety gate)──► en_route ──(POST /mission-status: arrived)──► arrived
     │                                   │                                                                     │                                            │
     └────(cancel / fail / return)───────┴─────────────────────────────────────────────────────────────────────┴────────────────────────────────────────────┴──► cancelled
     └────(coordinator reassign)─────────── resets active non-terminal state back to assigned for new owner_user_id
     └────(fully_delivered custody)──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────► completed
     └────(reconciliation_required custody)──────────────────────────────────────────────────────────────────────────────────────────────────────────────────► reconciliation_required

Foreground Location Sharing (`responder_profiles`):
  unavailable ──(POST /location-sharing/start)──► active ──(POST /location-sharing/stop)──► stopped
                                                     ▲                                         │
                                                     └───────(POST /location-sharing/start)────┘

Position Freshness (`classify_position_status` against min(observed_at, received_at)):
  - No coordinates & stopped ──► sharing_stopped
  - No coordinates otherwise ──► unavailable
  - Coordinates & stopped    ──► sharing_stopped
  - Active & age <= 120s     ──► fresh
  - Active & 120s < age <= 300s ──► stale
  - Active & age > 300s      ──► last_known
```
