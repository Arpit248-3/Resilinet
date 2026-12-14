# ResiliNet Presentation Walkthrough (3-Minute & 7-Minute Scripts)

## Ground Rules During Live Demo
- Always state clearly that the exercise uses fictional flood drill data (`Synthetic flood drill · cd5601cb`).
- Never click irreversible actions casually on real evidence (`fb7247b3` physical phone report stays preserved).

---

## Quick 3-Minute Flow (Core Thesis + Live Prototype)

1. **Problem & Offline Citizen PWA (`http://127.0.0.1:4180/#citizen` or Android Phone)**:
   - Show an existing offline-saved report (`fb7247b3` on phone or open `#operations` -> `Incidents` -> `Report evidence`), explaining client UUIDv4 preservation and IndexedDB survival across Airplane Mode + reload.
2. **Command Center Overview (`http://127.0.0.1:4180/#operations`)**:
   - Point out the top bar `Connected`, **`AI: ready · Queue: idle · Signer: ready`**, compact 6-metric strip, WG84 map with Depot/Ford/Ridge/Willow, **Silent-zone alert (`Reed Crossing`)**, and sanitized **`fb7247b3` report preview** (explaining why private prose & GPS coordinates remain withheld until coordinator detail inspection).
3. **Live AI Intelligence (`#intelligence`)**:
   - Use **Live SOS intelligence tester**: check **Attach test device GPS**, keep sample message (*"Six people trapped upstairs after flooding near Canal Bridge, two elderly need medical help, drinking water exhausted."*), click **`Analyze text (with device GPS)`**. Highlight **`sos-en-v2`**, `People: 6` (not confused with `2 elderly` or `1 medical`), explicit shortage (`water`), and honest warning `Verified location: No`.
4. **Fairness Comparison Under Scarcity (`#simulation` -> `Simulation lab`)**:
   - Switch to **`Simulation lab`** (`#simulation`). In **Interactive Disaster Lab** (12 Python-verified presets) select `inventory_scarcity`, then open **`Live Python Engine`** tab and click **`Run live Python simulation`** (`persisted: false`) showing real Python `FCFS` vs `Priority` trade-offs in ~120ms.

---

## Detailed 7-Minute Walkthrough

1. **Offline Resilience & Phone Evidence**: Walk through offline capture on `#citizen`, IndexedDB queueing, backoff, and replay/conflict protection without duplicate records.
2. **Privacy-Safe Incident Triage (`#incidents`)**: Show `fb7247b3` sanitized preview (`Urgency 90%`, `Confidence 50%`), explain why **Urgency** (emergency cues), **Confidence** (corroboration), and **Priority** (decision score) are intentionally separated; click **`Load operational detail`** to show explicit provenance.
3. **Silent-Zone Detection (`#silent-zones`)**: Point to **`Reed Crossing · High-risk silent zone`** (`0` reports, high hazard `0.95`, `0.01` connectivity). Explain: *Missing reports establish neither safety nor confirmed casualties.*
4. **Logistics, Route Hazards & Verification (`#logistics`, `#map`, `#verification`)**:
   - Show supply conservation (`Available`, `Reserved`, `In transit`, `Delivered`), explain recommendation vs approved reservation, and show `Verification` 3-pillar statement (**signed statement** -> **Ed25519 signature** -> **independent physical proof caveat**).
   - Fallback option: if internet/live DB should not be mutated during presentation logistics steps, expand **`Willow Bend exercise`** (`ExerciseDrill`) on `#overview` to step through the isolated 11-stage flood replay safely!

---

## Pre-Presentation Optional Physical Handset Check (When USB Plugged In)

1. Connect Motorola Edge 60 Pro -> accept USB debugging prompt -> run `.\scripts\start_integrated_demo.ps1`.
2. Open Chrome / installed PWA on `http://127.0.0.1:4180/#citizen`.
3. Confirm existing synced report (`fb7247b3`) remains listed in **My requests**; toggle offline + submit one new fictional drill message with GPS -> restore network -> confirm new report syncs cleanly and appears on `#incidents` as `sos-en-v2`.
