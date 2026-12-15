# Collective Intelligence: Mass SOS Clustering & Community Corroboration

## Explainable Advisory Candidate Clustering (`candidate-cluster-v1`)

Implemented in `intelligence/clustering.py` (tested in `intelligence/tests/test_clustering.py`) and projected provisionally for coordinator review in `frontend/src/lib/candidateClusters.ts` + `frontend/src/components/ops/IncidentWorkspace.tsx`:

### Multi-Factor Similarity & Guardrails

- **Spatial Factor:** Haversine distance weighted against GPS `accuracy_m` uncertainty (`acc_slack <= 450 m`, hard cutoff above `2500 m + acc_slack`). When device GPS is absent, reports in different zones are separated and cluster confidence is capped (`<= 0.78`) while disclosing `"missing coordinates"` explicitly.
- **Temporal Factor:** Window capped strictly at `12 hours` (`HARD_MAX_TIME_GAP_S`) so historical dispatches never merge into new disasters.
- **Category & Lexical Semantics:** Jaccard overlap over extracted/supplied emergency categories + TF-IDF IDF-weighted cosine similarity (`intelligence/models/synthetic-en-tfidf-v1.json`) + local landmark token overlap.
- **Anti-Chaining Protection:** Instead of unconstrained single-linkage graph merging (`A~B~C~D`), each new candidate is validated pairwise against **every existing member** including the anchor, enforcing `max_cluster_diameter_m` (default `1800 m`) and time span limits.
- **Provenance & Population Safety:**
  - Tracks unique `source_key` values separately from raw report count (`independent_source_count`), disclosing shared accounts so single-sender spam does not appear as multi-witness corroboration.
  - Never sums affected-people counts across witnesses (`12` + `14` reports produce a conservative envelope `min=12, max=14, estimate=14` rather than `26`).
- **Performance:** Spatial grid indexing groups 160 synthetic SOS reports across 8 hotspots cleanly well below `1.0 s`.

### Coordinator Confirm-First Workflow (`#incidents`)

1. Unassigned reports remain individually preserved and visible in the queue.
2. When >=2 unassigned reports align within safe proximity/category bounds, **Advisory candidate cluster review** presents a single card with factor explanations, shared area hints, and human-confirmed actions:
   - **Confirm cluster -> Create incident** (calls existing `PUT /reports/{id}/incident` sequentially, keeping every original UUID linked rather than deleted).
   - **Link cluster to `<incident>`** (links members to an existing active incident).
   - **Dismiss suggestion** (declines provisional grouping locally).

## Community Corroboration Workflow & Planned v0.2 Contract

- **Citizen PWA (`#citizen` → `Corroboration` tab):** Rejects local unverified upvote counters by design. Allows witnesses offline or online to submit a separate timestamped witness confirmation or status-correction SOS report with its own UUID into the persistent outbox (`POST /api/sync/events`).
- **Coordinated Backend v0.2 Proposal (Pending Joint Review with Himanshu):**
  - Proposed endpoint: `POST /api/disasters/{disaster_id}/reports/{event_id}/corroborate`
  - Purpose: Explicit authenticated/session-scoped witness corroboration or counter-observation record with server deduplication before `source-decay-v1` fusion.
