# Arpit Pre-Integration Adversarial Engineering Audit

**Audit scope:** Arpit-owned modules (`frontend/`, `intelligence/`, `decision_engine/`, PWA storage & sync client, simulation fixtures) prior to Phase 7 backend integration.
**Branch:** `feat/arpit-development`
**Baseline commit:** `645ae1c`
**Audit date:** 2026-12-14

## Executive Summary
An adversarial code, runtime, offline, accessibility, security, and presentation-integrity audit identified **5 confirmed Arpit-owned defects** (1 P1 functional race defect, 2 P1/P2 runtime/accessibility defects, 2 P2 defensive/mobile polish defects). All 5 Arpit-owned defects were reproduced, corrected, and regression-tested. Backend-owned endpoints beyond `GET /api/v1/health` remain unimplemented on this branch and are recorded as integration blockers for Himanshu.

## Confirmed Defects & Resolutions

### DEF-01 · P1 · `useCitizenSync.ts` 401 Re-Authentication Race Condition
- **Affected component / file:** `frontend/src/useCitizenSync.ts` (`login`, `useEffect` sync triggers)
- **Reproduction:** Authenticate in live API mode (`VITE_API_BASE_URL`), enqueue a report, simulate HTTP 401 on `POST /api/v1/sync/events`, then re-authenticate with a renewed token under the original `actor_id` / `incident_id`.
- **Expected behavior:** Queued report retries immediately with the renewed bearer token.
- **Actual behavior (before fix):** Deterministic failure in `tests/recovery.spec.ts:90` (`Pending synchronization` indefinitely).
- **Root cause:** `login()` called `setSession(next)` and `setRenew(true)` in the same render. The primary `useEffect([scope, online, session, enabled, attempt])` ran first and started `attempt('recover')`, synchronously setting `inFlight.current = true`. In the same commit, the secondary `renew` effect saw stale `running === false`, cleared `setRenew(false)`, and called `attempt('retry')`, which exited early because `inFlight.current` was already `true`.
- **Correction:** Added `renewRef` tracking so the primary effect invokes `attempt('retry')` directly upon token renewal and the secondary `renew` effect guards `!inFlight.current` before consuming `renew`.
- **Regression test:** `frontend/tests/recovery.spec.ts:90` (`authenticated API mode pauses on 401 and only resumes for the original scope`) — **PASSING**.
- **Final status:** **Fixed and verified**.

### DEF-02 · P1 · Leaflet `_leaflet_pos` Unmount/Resize Exception
- **Affected component / file:** `frontend/src/components/RegionMap.tsx`
- **Reproduction:** Navigate across map-bearing screens and resize viewport or toggle map overlays while Leaflet zoom transitions are pending.
- **Expected behavior:** Clean map teardown and zero console/page errors.
- **Actual behavior (before fix):** Browser console logged `TypeError: Cannot read properties of undefined (reading '_leaflet_pos')` inside `_onZoomTransitionEnd`.
- **Root cause:** Animated Leaflet zoom transitions could fire after React `useEffect` cleanup invoked `map.remove()`, or `ResizeObserver` triggered `reset()` on a disconnected node.
- **Correction:** Disabled async Leaflet zoom/fade animations (`zoomAnimation: false`, `fadeAnimation: false`, `markerZoomAnimation: false`) and added `active` / `container.isConnected` lifecycle guards.
- **Regression test:** Playwright browser error listeners across 1440px, 1366px, 1280px, 768px, 390px, 375px (`tests/visual.spec.ts`, `tests/operations.spec.ts`) — **0 console errors**.
- **Final status:** **Fixed and verified**.

### DEF-03 · P2 · WCAG 2.1 `scrollable-region-focusable` Violation on Mobile Tables
- **Affected component / files:** `frontend/src/screens/Simulation.tsx`, `frontend/src/components/EvidenceCenter.tsx`, `frontend/src/screens/Intelligence.tsx`
- **Reproduction:** Run `@axe-core/playwright` (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`) on `#simulation` at 390px width.
- **Expected behavior:** Horizontally scrollable tables without internal interactive controls must be keyboard focusable.
- **Actual behavior (before fix):** `visual.spec.ts` at 390px reported axe violation `scrollable-region-focusable` on `.table-wrap`.
- **Correction:** Added `tabIndex={0}`, `role="region"`, and descriptive `aria-label` attributes to scrollable `.table-wrap` containers.
- **Regression test:** `frontend/tests/visual.spec.ts` at 1440px and 390px — **0 axe violations**.
- **Final status:** **Fixed and verified**.

### DEF-04 · P2 · 390px Mobile Map Header Overlap on `Coords` Toggle
- **Affected component / files:** `frontend/src/components/RegionMap.tsx`, `frontend/src/map.css`, `frontend/src/styles.css`
- **Reproduction:** Render `#command` at `390x844` and inspect the `.map-panel .panel-head` toolbar.
- **Expected behavior:** Header caption and action buttons wrap/space cleanly without touching or clipping.
- **Actual behavior (before fix):** `.map-panel .panel-head .btn` fixed width `29px` at `<=700px`, causing the text button `Coords` to overflow its button border and touch adjacent text.
- **Correction:** Used `<Compass />` icon + `<span>Coords</span>` inside the button (matching `.map-panel .btn span` mobile hiding rule) and adjusted mobile metric sub-caption spacing.
- **Regression test:** Verified visually at `390x844` (`scrollWidth === 390`).
- **Final status:** **Fixed and verified**.

### DEF-05 · P2 · Incomplete Priority & Empty Depot Defensive Guards
- **Affected component / files:** `frontend/src/screens/Intelligence.tsx`, `frontend/src/screens/Logistics.tsx`, `frontend/src/screens/Simulation.tsx`, `frontend/src/screens/Citizen.tsx`, `frontend/src/pwa.ts`
- **Reproduction:** Supply an incomplete `PriorityReview` (`score === null`, factor `value === null`), an empty `depots: []` snapshot, or call `ready.active` when unavailable.
- **Expected behavior:** Graceful fallback showing `[lower, upper]` score range / `'Missing'` without throwing `TypeError` or manufacturing `0`.
- **Correction:** Added explicit null checks on `f.value`, `f.contribution`, `priority.score_range`, `depots[0]?.name`, `ready.active`, and explicit missing-village check in `Citizen.tsx`.
- **Final status:** **Fixed and verified**.

## Intelligence, Allocation, Routing & Simulation Audit Findings
- **Intelligence (`intelligence/`)**: Adversarial probes confirmed proper handling of negation (`"Nobody is injured."`, `"We do not require food."`), partial negation (`"No rescue needed, but send drinking water."` -> `needs=('water',)`), uncertainty (`"Approximately 50 people may be trapped."` -> abstains), and stale/contradictory evidence separation.
- **Priority & Silent Zones (`decision_engine/`)**: Incomplete assessments preserve `score=None` and exact `[lower, upper]` bounds alongside `emergency_review=True`. Stale observations (`>= 12h`) suppress `outreach_candidate` while retaining refresh tasks (`classification='stale_observations'`).
- **Allocation & Routing (`decision_engine/`)**: Stock conservation holds across all scenarios; unreachable destinations produce `status='unreachable'`, `distance_m=None`, `road_ids=()`, and critical escalations without allocating stock to blocked paths.
- **Security & Privacy (`frontend/src/`, `frontend/scripts/`)**: Zero `dangerouslySetInnerHTML`, `innerHTML`, `eval`, or external CDN/tile/font calls. No credentials, passwords, bearer tokens, or private signing keys exist in `frontend/`. IndexedDB storage is explicitly disclosed as unencrypted and profile-local.
- **Presentation Integrity**: Zero claims of live dispatch, guaranteed safety, guaranteed delivery, Bluetooth/LoRa mesh networking, or real humanitarian field validation.

## Backend-Owned Blockers (Assigned to Himanshu)
All live server operations beyond `GET /api/v1/health` are currently unimplemented in `backend/main.py` and belong to Himanshu:
1. `POST /api/v1/auth/token` (JWT issuance, disabled-account enforcement)
2. `POST /api/v1/sync/events` (idempotent batch receipts, `event_digest`, Ed25519 proof verification)
3. `GET /api/v1/reports/{id}` & `PATCH /api/v1/reports/{id}/triage`
4. `GET /api/v1/incident/snapshot` (assembling live snapshot with `Phase2Engine` / `LocalIntelligence` adapters)
5. `GET /api/v1/allocations/recommendations`, `POST /api/v1/routes/calculate` (`Phase3Engine` adapters)
6. `GET/POST /api/v1/inventory/reservations`, `POST .../release`, `GET /api/v1/deliveries/{id}`, `GET /api/v1/signing-keys/{id}`
7. Agreed simulation/advisory endpoints if arbitrary live user-authored parameter recomputation is needed in API mode.
