# ResiliNet · Real Geographic Map Integration Architecture

## 1. Dual-Mode Map Architecture (`RegionMap.tsx`)
ResiliNet intentionally separates experimental network diagrams from real WGS84 spatial views:
1. **`Schematic` Mode (Default for Synthetic `flood-v1` Exercises):** Uses `L.CRS.Simple` + deterministic local SVG cartography ([terrain.ts](../frontend/src/components/terrain.ts)) so collinear fixture coordinates (`12.90°N–12.96°N`, `77.51°E–77.57°E`) remain visually legible with zero confusion with street navigation.
2. **`Geographic` Mode (`L.CRS.EPSG3857`):** Uses real WGS84 `[latitude, longitude]` coordinates (`12.90°N–12.96°N, 77.51°E–77.57°E` — South Bengaluru corridor) with real metric ground scale (`L.control.scale({ imperial: false })`), calibrated lat/lng graticule (`0.01°` spacing), GeoJSON street corridor overlays, GPS accuracy circles (`L.circle`), and `Fit bounds`.

---

## 2. Street-Map Licensing, Data Sources & Offline Strategy
- **Permitted Map & Vector Licensing:**
  - Street geometry & POIs derived from **OpenStreetMap** data are licensed under the **Open Database License (ODbL 1.0)** (`© OpenStreetMap contributors`).
  - Public raster tile servers (e.g., `tile.openstreetmap.org`) enforce strict tile usage policies and **must never be bulk-downloaded or scraped into `sw.js` caches for offline disaster kits**.
- **Recommended Offline Geographic Strategy (Small Demonstration Corridor):**
  1. Extract a lightweight, bounded **GeoJSON vector street/arterial overlay** (< 150 KB) for the selected `~8 km × 8 km` demonstration bbox (`12.89°N–12.97°N, 77.50°E–77.58°E`) via Geofabrik / Overpass CLI offline at build time, bundling it locally as a hashed static asset (`geojson`) alongside proper attribution (`© OpenStreetMap contributors, ODbL`).
  2. When explicitly **online** and user-enabled, allow an optional opt-in OSM tile toggle (`attribution: "© OpenStreetMap contributors"`) that automatically disables offline and falls back cleanly to the calibrated local GeoJSON corridor + WGS84 graticule (`0` failed tile requests offline).
  3. **Safety Boundary:** Every map overlay in `Geographic` mode must display a persistent warning distinguishing real street centerlines from **fictional exercise road closures and hazard severity**.

---

## 3. Road Network & Routing Engine Integration Plan
To replace synthetic straight-edge links (`roads 201..208`) with genuine street routing for a real-world exercise:
- **Offline OSM Graph Builder (Python Build Step):** Convert a bounded `.osm` / GeoJSON arterial graph (vertices = intersections, directed weighted edges = street segments with real geodesic `distance_m` + street `way_id` provenance) into the exact `Road(id, source_node_id, destination_node_id, distance_m, hazard_severity, blocked)` inputs expected by `decision_engine/routing.py::plan_route`.
- **Route Geometry Projection:** Preserve node-to-node polylines from the road segment's real vertex sequence in `RouteReview` so `RegionMap` highlights actual road curves instead of straight dashed lines (never inventing street geometry between unconnected points).
- **Citizen GPS & Responder Telemetry Integration:**
  - Citizen GPS captures plot with translucent accuracy rings (`L.circle` radius in metres) and UTC timestamp tooltips, sourced from IndexedDB locally or `Report.gps` (v0.2).
  - Responder markers appear **only** when backed by authenticated `GET /api/v1/responders/positions` updates (never fake moving markers); markers encode age (`fresh <= 2 min`, `stale > 5 min` amber warning) without claiming continuous background lock-screen tracking.
