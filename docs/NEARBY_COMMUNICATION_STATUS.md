# Physical Peer-to-Peer Nearby Communication & Media Attachments Status (Honest Scope)

## Inspected Machine & Toolchain State (December 14, 2026)

| Check | Observed Tool Output | Status |
| --- | --- | --- |
| Java / JDK (`java`, `javac`) | Not installed in `PATH` or common Android Studio locations | Absent |
| Gradle (`gradle`, `gradlew`) | Not installed | Absent |
| Android SDK Components (`%LOCALAPPDATA%\Android\Sdk`) | Contains `platform-tools` (`adb.exe`) only — zero `platforms/` or `build-tools/` | Absent |
| Physical Handsets (`adb devices -l`) | Empty (`error: no devices/emulators found`) | Zero phones connected |

Because compiling or physically running a native Kotlin Nearby Connections APK requires Android SDK build tools, JDK, Gradle, and **two physical Android phones** (`Motorola Edge 60 Pro` + a second handset), ResiliNet **does not ship uncompiled fake Kotlin scaffolding** and does not claim device-to-device radio mesh synchronization in this prototype.

## Current PWA Offline Behavior (Genuine & Verified)

- Browser PWAs (including Chrome on Android) cannot access raw Bluetooth Low Energy GATT server advertising, Wi-Fi Direct Nearby Connections, or OS-level radio mesh sockets.
- ResiliNet's Citizen PWA **honestly discloses this limitation** in `#citizen`:
  - *"Saving on this device does not contact emergency services or use device-to-device mesh radio."*
  - *"Voice notes and photo attachments are planned for a future release after server media contracts are agreed."*

## Planned P2 Companion Architecture (`mobile/nearby-relay` Spec)

To add genuine local peer-to-peer relay when native toolchains and two phones are available without breaking offline citizen guarantees:

1. **Envelope Relay Compatibility:** Any native Android Nearby helper must relay immutable `SOS` JSON envelopes (`event_id`, `text`, `locale`, `captured_at`, optional `location` metadata) signed/bound by client UUID without mutating fields so server idempotency (`fingerprint` + `conflict` detection) treats BLE/Wi-Fi-Direct hops identically to direct HTTP sync.
2. **Media / OCR Boundaries:** Future voice or image evidence uploads will use a distinct content-addressed media upload endpoint (`SHA-256` digest linked to `event_id`) rather than bloating IndexedDB/SQLite event rows or hallucinating OCR transcriptions.
3. **Preconditions Before Enabling:** Requires `JDK 17+`, Android SDK Platform `34+`, Android `Nearby Connections API` permissions (`BLUETOOTH_ADVERTISE`, `BLUETOOTH_SCAN`, `NEARBY_WIFI_DEVICES`), and two-device transfer verification tests.
