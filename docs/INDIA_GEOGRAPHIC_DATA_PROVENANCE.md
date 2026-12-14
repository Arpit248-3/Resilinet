# Real Indian Geographic Data Provenance & Corridor Routing

**Region:** South Bengaluru (Uttarahalli / Subramanyapura / Banashankari West / Rajarajeshwari West Corridor), Karnataka, India  
**Bounding Box (WGS84 `lon_min, lat_min, lon_max, lat_max`):** `[77.500, 12.900, 77.520, 12.920]`  
**Source:** OpenStreetMap API 0.6 / Overpass Highway Extract (`https://api.openstreetmap.org/api/0.6/map`)  
**License & Attribution:** Open Database License (ODbL) 1.0 — `© OpenStreetMap contributors (ODbL)`  
**Extracted Timestamp:** `2026-12-14T19:04:48.673012+00:00`

## Bundled Artifacts (100% Offline Available)

| Artifact | Purpose | Scale |
| --- | --- | --- |
| `scripts/fetch_bengaluru_osm.py` | Reproducible OSM XML parser, Haversine segment builder, intersection splitter, `oneway` flag handler (`-1` reversal supported) | CLI + unit-tested XML parser |
| `datasets/bengaluru_osm_corridor.json` | Canonical full road-network dataset & NetworkX graph | `180` OSM ways, `345` intersection nodes, `445` directed street segments |
| `frontend/src/data/bengaluruCorridor.json` | Leaflet vector orientation overlay imported by `frontend/src/components/corridor.ts` | `180` real street polylines + ODbL metadata |
| `frontend/src/data/bengaluruGraph.json` | Lazy-loaded offline browser routing graph for `#simulation` Bengaluru OSM tab | Same validated `345` nodes / `445` edges |

## Routing & Validation Implementation

- **Python Engine (`decision_engine/india_routing.py`)**:
  - Builds `networkx.MultiDiGraph` preserving real `oneway` constraints (`reverse` edge omitted when `oneway=True`).
  - Validates WGS84 bounds (`[-90, 90]`, `[-180, 180]`) and Indian regional sanity (`6.0 <= lat <= 37.6`, `68.0 <= lon <= 97.5`) in `validate_wgs84(..., india_bounds=True)` to reject swapped `(lon, lat)` inputs.
  - Excludes blocked `osm_way_id` corridors, calculates Haversine edge lengths (`EARTH_RADIUS_M = 6,371,000`), computes shortest weighted route + distinct detour alternative (`calculate_osm_route`), and returns `unreachable` cleanly when all valid connecting paths are blocked.
- **Browser Offline Engine & UI (`frontend/src/lib/osmRouting.ts`, `frontend/src/components/ops/BengaluruOsmPanel.tsx`, `frontend/src/components/OperationsMap.tsx`)**:
  - `OperationsMap.tsx` displays `REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE` / `REAL GEOGRAPHY — BENGALURU OSM (ODbL)` badges, selectable operational map layers (`Bengaluru OSM roads`, `Operational road edges & routes`, `Blocked & restricted hazards`, `Responder GPS & accuracy rings`, `Zones & silent-zone beacons`, online-only `OSM street tiles`), and Responder `accuracy_m` uncertainty circles (`L.circle`).
  - Verified detour example in connected component (`node 1835530405` → `3125533428`): baseline `1208.8 m` via `80 Feet Road` (`osm_way_id 172671171`), `Janankshi Layout`, and `Kenchenahalli Main Road`; blocking `80 Feet Road` (`172671171`) recalculates a `1330.6 m` detour via `2nd Cross Road` and `Pattanagere`.

## Epistemic & Safety Separation

- Street centerline geometry is genuine OpenStreetMap ODbL data usable offline without internet access.
- Simulated disaster blockages, hazard scores, and flood zones applied in exercises remain synthetic and are explicitly labelled `REAL GEOGRAPHY — SIMULATED DISASTER EXERCISE`. ResiliNet road graphs are decision-support aids and must not be represented as official emergency navigation telemetry without local authority clearance.
