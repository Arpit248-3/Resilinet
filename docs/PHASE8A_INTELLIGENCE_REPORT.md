# ResiliNet · Phase 8A Intelligence Reliability & Unassigned Preview Report

**Workspace:** `C:\Users\arpit\projects\Resilinet-integration` (`integration/phase-7`)  
**Phase 7 Evidence Commit:** `33f40970e06e86827d5922f65778593a0a3a693e` (`origin/integration/phase-7`)  
**Historical Evidence Preservation:** Physical Motorola Edge 60 Pro report `fb7247b3-14ab-424c-9be0-427a2f71f0a2`, its SQLite record in `%LOCALAPPDATA%\ResiliNet\live-phase7\phase7.sqlite3`, and its historical `report_intelligence` row remain untouched.

## 1. Root Causes of Observed NLP Extraction Defects

1. **Subset Medical/Population Mentions Triggered False Contradictions (`intelligence/sos.py`):**
   - Every plural/singular population noun (`people`, `person`, `residents`) generated a competing overall `people` count unless literally preceded by `elderly|senior|older|per|each`.
   - Clauses such as *"One person requires medical assistance"* alongside *"Six people are trapped upstairs, including two elderly people"* produced two competing `people` quantities (`6` and `1`), setting `contradictions = ("people",)` and clearing `people_estimate = None`.
2. **Pre-Noun Sufficiency & Temporary Adequacy Missed (`intelligence/sos.py`):**
   - `_status` only checked `enough|surplus|plenty of|have|received|got` immediately adjacent to the resource noun (`"we have food"`) and only recognized post-noun `"sufficient"`. Phrases like *"We have sufficient food for now"* failed to match because `"sufficient "` stood between `"have "` and `"food"`, causing `_status` to emit `"uncertain"` (`Check uncertain food`).
3. **Exhaustion & Scarcity Predicates Incomplete (`intelligence/sos.py`):**
   - `_REQUEST` and the supply `shortage` detector omitted `"exhausted"`, `"finished"`, `"used up"`, `"empty"`, `"emptied"`, `"scarce"`, `"scarcity"`, `"critically low"`, `"running low"`, `"short on"`, `"short of"`, and `"not sufficient"`. Sentences such as *"Our drinking water is exhausted"* were flagged uncertain unless another checkbox line supplied an explicit `"Needs: Water"` cue.
4. **Structured Location & GPS Separation Absent from `SosInput` (`intelligence/interfaces.py`, `intelligence/sos.py`):**
   - `SosInput(text, locale)` accepted only free text and locale. When citizen telemetry attached consent-shared device GPS (`accuracy_m=12.0`, `source="gps"`) and `landmark="Willow Bend"` without repeating a preposition-led place phrase inside prose, `_LOCATION` left `"location"` in `unknown_fields` and emitted `"Confirm location with the reporting channel"`.

## 2. Implemented Arpit-Owned Intelligence Improvements

- **`intelligence/interfaces.py`:** Added `StructuredLocation` (`has_coordinates`, `accuracy_m`, `source`, `landmark`, `captured_at`, `verified`, `coordinates` with finite/range validation) and optional `SosInput.structured_location: StructuredLocation | None = None`, plus `LocationStatus` (`"unknown"`, `"text_reported"`, `"device_gps_only"`, `"structured_landmark"`, `"reported_and_device_location"`). All existing `SosInput(text, locale)` call sites remain unchanged.
- **`intelligence/quantities.py`:** Added `subset_people_quantity()` so clauses like `<N> people/person(s) require(s)/need(s) <medical/medicine>` attach `Quantity(N, "people")` to `medical`/`medicine` findings while respecting ambiguity modifiers.
- **`intelligence/sos.py`:**
  - Extended `_PATTERNS["medical"]` with `oxygen(?:\s+cylinders?)?|dialysis` and `_BREAK` with contrasting supply clause splitting (`though`, `food/water/medicine/shelter is|are|has|have`).
  - Separated overall population claims from clinical/vulnerability subsets (`_SUBSET_MEDICAL_RIGHT`) and explicit partitive clauses (`_PARTITIVE`: `"including"`, `"of whom"`, `"among them"`), never summing subset counts into the total, catching impossible subsets (`subset > total`) as genuine contradictions, and abstaining when multiple subsets appear without a total.
  - Added shortage/exhaustion handling (`_SHORTAGE_LEFT`, `_SHORTAGE_TAIL`) and pre/post-noun temporary adequacy recognition (`_SUFFICIENT_LEFT`, `_SUFFICIENT_TAIL`) guarded by `_LOW_QUAL`, `shortage`, `_UNCERTAIN`, and `?`, plus explicit negation guards for `"no shortage/scarcity/lack of"`. Exact supply quantities are never fabricated.
  - Added `_assess_location_context()` and location provenance attributes on `SosDetails` (`device_location_present`, `reported_incident_location_present`, `verified_location`, `location_status`). Device GPS never marks `verified_location=True` or proves the emergency happened at the handset position; `"device_gps_only"` keeps `"reported_incident_location"` in `unknown_fields`, and narrative reasons never leak raw latitude/longitude digits.
  - **Provenance Versioning (`sos-en-v2`):** Updated `intelligence.sos.RULE_VERSION` from `"sos-en-v1"` to `"sos-en-v2"` because extraction behavior materially changed. `backend/engine_adapter.py` reads `sos_mod.RULE_VERSION` dynamically, while historical SQLite assessments (including `fb7247b3`) retain their original `"sos-en-v1"` provenance untouched. Note: Himanshu's integration assertion in `tests/test_intelligence_integration.py:108` (`assert intel.nlp_version == "sos-en-v1"`) requires coordination to match `sos-en-v2` / `RULE_VERSION`.

## 3. Coordinated Backend Adapter Requirement (For Himanshu — Zero `backend/` Files Modified)

`backend/engine_adapter.py` (`ArpitIntelligenceAdapter.analyze_snapshot`, lines 296–300) currently constructs:
```python
sos_input = if_mod.SosInput(event.text, snap.locale)
```
Without editing Himanshu-owned `backend/`, coordination requires passing existing `item.event.location` metadata cleanly into `SosInput`:
```python
structured_loc = (
    if_mod.StructuredLocation(
        has_coordinates=item.event.location.latitude is not None,
        accuracy_m=item.event.location.accuracy_m,
        source=item.event.location.source or "unknown",
        landmark=item.event.location.landmark,
        captured_at=item.event.location.captured_at,
        verified=False,
    )
    if item.event.location
    else None
)
sos_input = if_mod.SosInput(event.text, snap.locale, structured_location=structured_loc)
```
*(Passes `has_coordinates=True` rather than raw lat/lng into NLP narrative output so coordinates stay in SQLite/snapshot comparison without entering narrative strings.)*

## 4. Unassigned Report Preview Improvements & Missing Backend Projection

- **Frontend (`frontend/src/screens/Operations.tsx`):** Updated the Zod `snapshot.reports` schema to parse `received_at` (already sent by `/api/dashboard` but previously discarded) plus forward-compatible nullable sanitized projection fields (`summary`, `needs`, `categories`, `requires_review`, `emergency_review`, `review_reasons`, `zone_name`, `landmark`, `location_status`). In **Report evidence**, unassigned reports are sorted first and render processing status badges, delayed arrival notice, formatted receipt timestamp, urgency/corroboration review cues, any authorized summary/categories/area tags supplied by backend, and honest disclosure when details stay withheld until linking.
- **Exact Missing Backend Projection Requirement (For Himanshu):** Neither `GET /api/disasters/{disaster_id}/dashboard` (`backend/dashboard.py::Report`) nor an authenticated coordinator report-assessment route exposes `needs`, `categories`, redacted `summary`, `review_reasons`, `unknown_fields`, or coarse `zone_name`/`landmark` for unlinked reports (`incident_id == null`). Required addition (authorized to coordinators via `authorize()`): either a `GET /api/disasters/{disaster_id}/reports/{event_id}/assessment` endpoint or sanitized coordinator-only preview fields on `Report`, strictly excluding private raw citizen text (`original_json.text`) and unredacted GPS coordinates from unauthorized or public callers.
