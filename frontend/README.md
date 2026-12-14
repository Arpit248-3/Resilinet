# ResiliNet frontend · Phase 4

This is an exercise console built from the synthetic flood-v1 incident. It cannot request real assistance or dispatch supplies. Use fictional reports only. The repository had no frontend dependency manifest. The selected versions are pinned in package.json and package-lock.json. Development and verification used Node 26.13.0 and npm 11.20.0 on Windows.

## Run locally

From the repository root in PowerShell, use the following commands. Omit npm ci when the locked dependencies are already installed. Leave VITE_API_BASE_URL unset for the fixture demonstration.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [Command center](http://127.0.0.1:5173/#command) or [Citizen SOS](http://127.0.0.1:5173/#citizen). The Vite server serves all assets locally. The app uses no public map tiles, remote fonts, inference calls or other external services. The visible cutoff is the UTC snapshot time, independent of the device clock.

## Verify

Run from frontend in a second shell. The browser installation is needed only once if the Playwright Chromium revision is missing. The test script runs the TypeScript check and builds the production app first. It starts and closes local servers on 4173 and 4174. Keep those ports free.

```powershell
npm.cmd exec -- playwright install chromium
npm.cmd test
```

For individual checks, use `npm.cmd run check`, `npm.cmd run build` and `npm.cmd run preview -- --host 127.0.0.1`. Tests in tests/operations.spec.ts exercise the closed schemas, offline storage, allocation, route checks, map navigation, receipt bytes, exported draft and HTTP error handling. tests/visual.spec.ts checks layout and JavaScript errors at 1440, 1280 and 390 pixels. It also runs selected axe WCAG 2.0/2.1 A and AA rules at 1440 and 390. Manual screen-reader and field testing are still needed.

## Demonstration

1. Inspect Willow Bend on the Leaflet map with a click or Enter. The seven test locations are collinear, so flood-v1 uses a labelled schematic. Terrain, settlement patterns and outlines are illustrative. Original coordinates appear in the details drawer. The directed connections, distances and blocked statuses come from the snapshot. Never use this drawing for navigation.
2. Open Intelligence to compare the original text with extraction snippets and weighted factors. Phase 3 supplies synthetic priority inputs. Only Willow Bend has scoped evidence for a complete wire assessment. Review the stale dissenting observation and then select Reed Crossing for an outreach task.
3. In Logistics, inspect the 2.50 km detour through Mill Bank. Review, approve and release a local hold. Unmet units mean requested units without a hold. Delivery remains unknown. Holds clear on reload or on switching to Citizen SOS.
4. In Verification, check the separate 09:30 UTC test receipt using Web Crypto Ed25519. The signed bytes follow contracts/events.py. The public key and reservation are test examples. The temporary history records local attempts for this view only. Neither trust in a live key registry nor physical delivery can be established here.
5. Simulation accepts draft inputs and exports the closed FloodScenario JSON. Reset restores the baseline. Expected silent-zone IDs are baseline labels. Phase 6 will run scenarios and recompute outputs.
6. Open Citizen SOS, disconnect after loading, enter a village and a short message, and save. Inspect My requests and reconnect before reloading. Pending status survives reload on the same origin. The local server must remain reachable to load the shell or previously unopened screens. No service worker, server sync or status polling runs in Phase 4.

## Data and integration

- src/main.tsx and src/Console.tsx own navigation, scope and loading states. The six views are in src/screens/. src/components/ui/ contains the adapted shadcn/ui button and Radix sheet. src/components/RegionMap.tsx and terrain.ts draw the offline map. src/styles.css, map.css and screens.css define the operating theme and responsive layouts.
- src/api/contracts.ts validates wire shapes with Zod. src/api/client.ts joins advisory data for display and checks identities, stock, route continuity, distance and cutoff. src/api/signature.ts verifies statement bytes without private keys.
- src/outbox.ts uses Dexie and IndexedDB with the synthetic actor and incident as partition keys. Only the nested v1 event belongs in a future SyncBatch. The optional categories and headcount are included as text to preserve the closed ReportInput. Locally queued reports contain plain text, persist until browser data is cleared and never receive a fabricated acknowledgement. The field entry point loads a minimal directory. Switching between demo roles is a presentation convenience and provides no authorization.
- The default local data is generated in src/fixtures/. From the repository root, refresh it with `.\.venv\Scripts\python.exe -B frontend/scripts/fixtures.py` using the existing project environment. The script reads the shared scenario and OpenAPI examples, calls the existing intelligence and decision modules and validates the projected payloads. It uses the Phase 3 experiment profiles as build-time inputs. No Python process is needed to run the resulting app.
- For Himanshu, the optional read-only HTTP adapter targets GET /api/v1/incident/snapshot. Set `$env:VITE_API_BASE_URL='http://127.0.0.1:8000'` before starting Vite for an API test. Configure a trusted origin with appropriate CORS or a same-origin proxy. An authorization failure permits a session-only bearer token retry. Never put secrets in VITE variables. Remove the setting with `Remove-Item Env:VITE_API_BASE_URL` and restart Vite to return to demo mode. The current backend only serves health. A failed or malformed snapshot shows an error. No fixture fallback runs.
- The wire snapshot alone lacks detailed SOS findings, factor rows, demand, route results and proof history. The HTTP view leaves unavailable fields empty. Authentication, sync receipts, reservations, signing-key trust, delivery records and server audit integration remain separate work. Any shared contract changes require agreement from both developers.
