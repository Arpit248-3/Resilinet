# State machines

## Ingestion and grouping

| From | Event and guard | Committed effect |
| --- | --- | --- |
| Unseen | Valid v1 SOS, active scoped actor | Original, pending job and audit in one commit, 202 |
| Accepted | Same actor and normalized event | Original acknowledgement identifiers and receipt time, 200 duplicate |
| Accepted | Different author or content | 409 conflict, no changes |
| Any | Validation, authorization or commit fails | No success. Roll back failed transaction. Retry uncertain outcomes under the same ID |
| Ungrouped, link version 0 | Operator submits expected_version 0 and an explicit incident UUID | Create an open group only when create_incident is true, otherwise require an existing open group |
| Linked or previously unlinked | Operator supplies current expected_version and a changed target | Append link at version +1. Null unlinks. Advance affected incident versions and queue a new input |
| Any link | Identical change_id, author and input | Return prior result without reapplying it. Conflicting reuse or stale expected_version returns 409 |

New SOS events do not create incidents. Multiple reports may share one incident. Superseding a link preserves every original and prior assessment. A delivery observation must follow the same preservation principle in a later stage.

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

## Later operational gates

These are proposed transitions only. No route, assignment, inventory or receipt operations are exposed.

- Allocation goes from proposed to approved or rejected, then approved to executed or cancelled. Require authorization and current versions. Recheck availability in the execution transaction.
- Hazard state changes invalidate old route versions. Blocked, stale and unknown routes cannot authorize dispatch. Assignment goes from planned to dispatched to completed, or to cancelled by an authorized action.
- Delivery observations await validation. Record validation or rejection independently. Issue a receipt only for an eligible validated delivery. Key state goes from active to retired or revoked. Verification establishes signature integrity under a trusted key. Physical delivery requires separate evidence.
