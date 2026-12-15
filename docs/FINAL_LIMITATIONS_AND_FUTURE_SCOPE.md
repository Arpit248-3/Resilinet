# ResiliNet Known Limitations & Post-Hackathon Roadmap

## Current Prototype Boundaries (Explicitly Disclosed in UI & Docs)

1. **Intelligence & Triage Scope**:
   - Rule extractor (`sos-en-v2`) and local TF-IDF classifier target English (`en-IN` patterns) synthetic disaster descriptions; multilingual regional Indian languages and audio transcription require future model expansion.
   - Urgency cues are keyword/rule heuristics and must not be represented as a clinically validated medical triage system.
   - Confidence is an evidence-support index (`source-decay-v1`), not a calibrated statistical probability of truth.
2. **Geospatial & Navigation Scope**:
   - `OperationsMap` overlays synthetic exercise nodes (`Depot`, `Ford`, `Ridge`, `Willow`) and `SOUTH_CORRIDOR_SEGMENTS` (`ODbL`) with honest disclosure (`straight_endpoints` vs validated `polyline`). Computed routes exclude known blocked segments but never certify actual physical passability or turn-by-turn road navigation ETA.
   - Foreground responder GPS telemetry (`M3`) uses PWA `navigator.geolocation.watchPosition`, which pauses when the browser tab closes or OS suspends background location permissions.
3. **Physical Verification Scope**:
   - Cryptographic Ed25519 delivery receipts confirm issuer identity and payload integrity since signing, **not** independent proof that physical relief supplies reached affected civilians.
4. **Single-Host Prototype Architecture**:
   - Local prototype runs SQLite WAL mode on a single Windows host, whereas production multi-agency deployment would migrate to replicated PostgreSQL/PostGIS, off-host WAL/key backup custody (HSM/KMS), and TLS reverse proxy termination.
5. **Deferred P2 Extensions**:
   - Binary audio/photo multipart evidence uploads (`Phase H14`) and sustained 10-minute external Redis soak clusters remain deferred intentionally for post-mentorship milestones.
