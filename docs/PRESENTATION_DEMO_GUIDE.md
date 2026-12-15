# ResiliNet · December 15 Mentorship Presentation Demo Guide

**Scenario:** `flood-v1` (Synthetic flood exercise, cutoff `2026-12-14T09:00:00Z`)
**Honesty Rule:** Present synthetic fixtures, local loopback sync tests, and offline browser captures truthfully; explicitly call out live server steps awaiting Himanshu's Phase 7 backend integration.

## Pre-Presentation Setup (PowerShell)
1. Regenerate verified Python fixtures if needed:
   `.\.venv\Scripts\python.exe -B frontend/scripts/fixtures.py`
2. Build and start the production PWA preview (required for Service Worker offline caching):
   ```powershell
   Set-Location frontend
   npm.cmd run build
   npm.cmd run preview -- --host 127.0.0.1 --port 4173 --strictPort
   ```
3. Open `http://127.0.0.1:4173/#command` in Chromium/Edge.

## 15-Step Presentation Flow

| Step | Topic | Screen / Route | App State / Action | Dependency | Expected Verified Result | Backup Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Disaster communication failure | Verbal intro + `#command` | Explain dropped links and biased first-come allocation | None | Clear problem framing | [README.md](../README.md) |
| 2 | Fictional `flood-v1` scenario | `#command` | Show status strip, 5 villages, depot, shelter, 2 blocked roads | Local fixture ([operations.json](../frontend/src/fixtures/operations.json)) | Clearly labelled `Synthetic demo` + `Synthetic schematic · Not for navigation`; toggle `Coords` to show why collinear fixture coordinates need schematic view | [datasets/README.md](../datasets/README.md) |
| 3 | Command center triage | `#command` | Click `Willow Bend` pin or table row `SOS-101` | Local fixture | Opens `SiteDetail` preserving original coordinates `12.9100° N · 77.5200° E`; search & village/status/critical filters work | [operations.spec.ts](../frontend/tests/operations.spec.ts) |
| 4 | Offline Citizen SOS capture | `#citizen` | Wait for `Ready offline`, enable DevTools **Offline**, pick `Mill Bank`, enter fictional message, click `Save SOS to device` | Service Worker + IndexedDB (Dexie) | Shows `Network offline`, saves UUID locally with `Pending synchronization`, survives full browser reload while offline | [offline.spec.ts](../frontend/tests/offline.spec.ts) |
| 5 | Reconnection & replay sync | `#citizen` | Disable DevTools **Offline** | Loopback test double (`/__exercise/api/v1/sync/events`); **real FastAPI sync pending Himanshu integration** | Automatically replays identical `event_id`, receives `committed` receipt, updates to `Received by server` | [recovery.spec.ts](../frontend/tests/recovery.spec.ts) |
| 6 | SOS NLP & ML second opinion | `#intelligence` | Select `Willow Bend · SOS-101`, expand findings | Python `review_sos` (`sos-en-v1` + `synthetic-en-tfidf-v1`) | Separates verbatim text from extracted spans, displays TF-IDF margins (`1.59` rescue) and review flags | [intelligence tests](../intelligence/tests/) |
| 7 | Explainable priority & evidence | `#intelligence` | Inspect 6-factor chart (`72.98/100`), Emergency Override, Evidence meter (`65.2%`) | Python `assess_priority` + `fuse_evidence` | Shows Urgency override (`>=80`) independent of ranking and `synthetic-household-a` correlation vs stale `synthetic-feed-c` dispute | [decision_engine tests](../decision_engine/tests/) |
| 8 | Silent-zone investigation | `#intelligence` | Click `Silent-zone panel (2)` or inspect `Reed Crossing` | Python `assess_zone` | Shows `95%` hazard, `5%` connectivity, `0.00` reports/1k, urgent outreach task, and 5-village coverage table without inferring casualties | [operations.spec.ts](../frontend/tests/operations.spec.ts) |
| 9 | Resource scarcity & allocation | `#logistics` -> `#simulation` | Show 18 water / 10 food vs 47 demanded; open `#simulation`, click `Inventory Scarcity` | Python `FloodSimulation` + `Phase3Engine` ([simulation.json](../frontend/src/fixtures/simulation.json)) | FCFS delivers `0/21` critical; Priority delivers `6/21` critical; inventory strictly conserved | [simulation.spec.ts](../frontend/tests/simulation.spec.ts) |
| 10 | Vehicle load trade-off | `#simulation` | Click `Tight Load Budget` | Python `prepare(sim, capacity=12)` ([simulation.json](../frontend/src/fixtures/simulation.json)) | Honest trade-off: Priority gives `6/12` critical vs `0/12` FCFS, but allocates `6` total packages vs `11` under FCFS | [phase3-results.json](../decision_engine/phase3-results.json) |
| 11 | Road closure & alternative route | `#simulation` | Click `Reopen Road 201` | Python `sim.set_road(201, blocked=False)` + `plan_route` | `0.60 km` primary path in solid teal + `2.50 km` detour in dashed blue (`Alternative route available`) | [simulation.spec.ts](../frontend/tests/simulation.spec.ts) |
| 12 | Unreachable destination | `#simulation` | Click `Close Road 203` or `Disconnect Willow Bend` | Python `plan_route` + `plan_allocations` | Destination becomes `Unreachable` (`null` distance), excluded road reasons shown, critical unmet demand escalated | [simulation.spec.ts](../frontend/tests/simulation.spec.ts) |
| 13 | Guided 12-step & SOS lab | `#simulation` | Switch to `Guided Presentation (12 steps)` or test SOS inspector | Precomputed Python `review_sos` (custom text clearly marked `Pending backend integration`) | Shows prompt's multi-need sentence extraction and transparent integration boundary | [simulation.spec.ts](../frontend/tests/simulation.spec.ts) |
| 14 | Delivery receipt verification | `#verification` | Click `Verify signature locally`, then `Test tampered statement` | Browser Web Crypto Ed25519 + OpenAPI `DEL-701`; **live key trust registry pending Himanshu integration** | Verifies genuine payload, rejects `+1m` tampered bytes, and keeps Physical delivery `Unconfirmed` | [operations.spec.ts](../frontend/tests/operations.spec.ts) |
| 15 | Experimental Evidence Center | `#simulation` -> `Experimental Evidence Center` | Inspect 6-scenario grouped chart, SKU conservation, and timing scope | [phase3-results.json](../decision_engine/phase3-results.json) via [evidence.json](../frontend/src/fixtures/evidence.json) | Displays exact verified numbers (`3/12` vs `12/12` scarce, `0/21` vs `6/21` shortage, `0/12` vs `6/12` load-limited) as synthetic evidence | [simulation.spec.ts](../frontend/tests/simulation.spec.ts) |
