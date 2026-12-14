# ResiliNet · AI & Decision Engine Runtime Integration Guide

All intelligence and decision modules run locally with Python 3.11 and zero external LLM APIs. Per [ARCHITECTURE.md](ARCHITECTURE.md), `intelligence` and `decision_engine` never import each other or database/HTTP modules — FastAPI route handlers act as thin composition adapters at a single UTC cutoff `as_of`.

---

## Live Executed Python Examples (Verified Output, Dec 14, 2026)

Executed directly against current workspace code (`decision_engine/orchestrator.py`, `intelligence/`, `decision_engine/`) using previously **unseen fictional inputs**:

### 1. Arbitrary SOS Analysis (`intelligence.LocalIntelligence.analyze_sos` & `intelligence.review_sos`)
- **Arguments:** `SosInput(text: str, locale: str)` (`1..4000` chars; rejects empty/overlong).
- **Return Type:** `SosAnalysis(needs, urgency_signal, people_estimate, reasons)` (contract) or `Review(extraction, prediction, review_reasons)` (detailed spans + TF-IDF second opinion).
- **Observed Unseen Run:** Input `"Overflowing drain inundated twelve huts near temple square. Elderly resident needs insulin and drinking water; no rescue boat needed now. Mobile network intermittent."`
  - **Result:** `needs=('medical', 'water')`, `urgency_signal=0.7`, `people_estimate=None` (`"twelve huts"` never fabricates resident count), `unknown_fields` includes `people_estimate`, TF-IDF classifier abstains (`"Context, denial or ambiguity requires rule review"`), `requires_review=True`.
- **Adapter Rule:** Persist only validated extracted summaries outside write transactions; map missing counts to `null` (`None`).

### 2. Evidence Fusion (`intelligence.LocalIntelligence.assess_evidence` & `intelligence.fuse_evidence`)
- **Arguments:** `signals: tuple[EvidenceSignal, ...], *, as_of: datetime` (requires timezone-aware UTC `datetime`s; raises `ValueError` otherwise).
- **Observed Unseen Run:** 4 signals (two citizen observations sharing `"sector-east"`, one opposing field team `"unit-4"`, one 10h hazard gauge `"sensor-7"`):
  - **Result:** `confidence=0.3946`, `contradictory=True`, `fresh_supporting_sources=2`, `stale_ids=()`.
- **Adapter Rule:** Never collapse opposing signals into one boolean; pass grouped `independent_source_key`s accurately.

### 3. Priority Assessment (`decision_engine.Phase2Engine.calculate_priority` & `assess_priority`)
- **Arguments:** `PriorityInput` (frozen contract) or `PriorityCase(context, urgency_signal, people_at_risk, waiting_minutes, connectivity_estimate, hazard_severity)` (`_validation.ratio` validates `[0, 1]`).
- **Observed Unseen Run:** Missing `people_at_risk=None`, `vulnerable_people=None`, `urgency_signal=0.88`, `waiting_minutes=20`, Willow Bend hazard `0.80` / connectivity `0.72`:
  - **Result:** `score=None` (does **not** manufacture zero), `score_range=(53.6694..., 78.6694...)`, `emergency_review=True`, `missing_inputs=('people_at_risk', 'vulnerable_people')`.
- **Adapter Rule:** Catch incomplete cases cleanly; retain `emergency_review` screening tasks regardless of numeric rank.

### 4. Silent-Zone Detection (`decision_engine.Phase2Engine.detect_silent_zones` & `assess_zone`)
- **Arguments:** `villages: tuple[VillageSnapshot, ...], *, as_of: datetime` (must include zero-report communities!).
- **Observed Unseen Run:** All 5 `flood-v1` villages with `Reed Crossing` and `Silt Hollow` at `0` reports:
  - **Result:** Flags `Reed Crossing` (`hazard=0.95, connectivity=0.05`) and `Silt Hollow` (`hazard=0.88, connectivity=0.12`) as `high_risk_disconnected_silent_zone` (`outreach_candidate=True`) with explicit caveat *"Silence establishes neither safety nor casualties."*

### 5 & 6. Resource Allocation & Hazard-Aware Routing (`decision_engine.Phase3Engine`)
- **Arguments:**
  - `Phase3Engine(constraints=Constraints(...), method='priority').recommend_allocations(demands, stock)`
  - `Phase3Engine(route_options=RouteOptions(...)).calculate_route(RouteRequest)`
- **Validation & Error Handling:** Rejects negative stock, duplicate keys, mismatched SKUs (`ValueError`); raises `decision_engine.routing.UnknownEndpoint` for unknown node UUIDs (FastAPI maps to **HTTP `404`**). Disconnected nodes return `Route(status='unreachable', road_ids=(), distance_m=None, reasons=...)`.

### 7 & 8. Custom Live Simulation & Deterministic Briefing (`decision_engine.orchestrator`)
- **Function:** `run_live_simulation(spec: LiveScenarioSpec, *, sos_analyzer=None, evidence_assessor=None) -> LiveSimulationResult` & `build_operational_briefing(...) -> OperationalBriefing`.
- **Observed Live Run:** Combined seed `2026`, `capacity=12`, `water_pack=8`, High Meadow `hazard=0.91` / `connectivity=0.09`, Road `201` opened & `203` closed, Willow Bend conflicting evidence, and unseen SOS injected into Reed Crossing:
  - **Result:** `elapsed_ms: 15.774`, `sha256: 1871e5b5ec8f6711`, Willow Bend route `600 m`, Reed route `'found'` via detour (`201 -> 204`), FCFS critical `0/17` (`11/52` overall) vs Priority critical `6/17` (`6/52` overall), `Stock conserved: Yes`, and grounded `briefing.headline`: *"Advisory snapshot at 2026-12-14T09:07:00Z: 3 critical screening alerts, 1 silent-zone outreach tasks, 0 unreachable destinations."*
