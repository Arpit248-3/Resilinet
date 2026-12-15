# Wireless Mobile HTTPS Deployment & Origin Isolation Guide

ResiliNet supports wireless phone access over a local private Wi-Fi network or mobile hotspot through a single trusted HTTPS origin powered by **Caddy v2.11.9** (`https://<LAPTOP-LAN-IP>:8443`), without requiring USB cables or ADB forwarding during normal operation.

## 1. Deployment Modes (Clearly Distinguished)

| Mode | Origin Example | Use Case | Scope & Constraints |
| --- | --- | --- | --- |
| **Mode A — USB Development Fallback** | `http://127.0.0.1:4180/#operations` | Offline cable tether via `adb reverse tcp:4180 tcp:4180` | Preserved intact; isolated IndexedDB origin (`http://127.0.0.1:4180`); never needs LAN connectivity |
| **Mode B — Wireless Local Network HTTPS (Mandatory Demo Mode)** | `https://<ACTIVE-LAN-IP>:8443/#portal` | Multi-device phone + laptop presentation on private hotspot / local router | Valid TLS Secure Context for PWA install, Geolocation, Camera QR scan, Service Worker, WebCrypto; LAN-only, not public internet |
| **Mode C — Hosted Internet Deployment** | None configured | Nationwide remote hosting | Intentionally deferred (`P2`); SQLite live demo DB is never exposed on an unauthenticated public tunnel |

## 2. Single-Origin Reverse Proxy Architecture

- **Private Loopback Backend:** `uvicorn backend.exercise:build` runs exclusively on `127.0.0.1:8000` alongside `backend.worker` (`sos-en-v2`) and `backend.receipt_worker`, reading `%LOCALAPPDATA%\ResiliNet\live-phase7\phase7.sqlite3`.
- **Caddy HTTPS Reverse Proxy (`:8443`):**
  - Serves production `frontend/dist` (`manifest.webmanifest`, `sw.js`, icons, static assets) under `/`.
  - Proxies `/api/*` directly to `127.0.0.1:8000` on the same HTTPS origin (no mixed-content requests, no client calls to phone localhost `127.0.0.1:8000`).
  - Serves public Root CA certificate ONLY at `/resilinet-ca.crt` (never exposes `resilinet-ca.key` or leaf `server.key`).
  - Serves dynamic safe discovery JSON at `/wireless-info.json` (`#portal` connection links & URL QR).
- **Fallback Demo (`:4173`):** Standalone fixture exercise remains preserved separately on `http://127.0.0.1:4173/#command`.

## 3. Persistent Local Demo CA & Android Certificate Trust

`scripts/tls_ca.py` stores cryptographic certificates outside Git under `%LOCALAPPDATA%\ResiliNet\live-phase7\tls\`:
1. **`resilinet-ca.crt` / `resilinet-ca.key`:** Persistent ECDSA P-256 Root CA (`ResiliNet Local Demo CA`). Created once and retained across IP changes so trusted phones keep trusting renewed server certificates when moving between Wi-Fi routers or hotspots.
2. **`server.crt` / `server.key`:** Automatically re-issued whenever the laptop's active LAN IPv4 address changes, embedding `127.0.0.1`, `localhost`, computer hostname, and active LAN IPv4 addresses into X.509 SANs.

**Android CA Installation (Once Per Device):**
1. Connect phone and laptop to a private Wi-Fi network or mobile hotspot (note: shared/campus Wi-Fi networks such as `ARUBA-SBH-Wi-Fi` commonly block peer-to-peer client communication via AP client isolation — use a phone hotspot or private router if unreachable).
2. Download `https://<ACTIVE-LAN-IP>:8443/resilinet-ca.crt` on the phone.
3. Open **Settings → Security (or Biometrics & Security) → Encryption & credentials → Install a certificate → CA certificate**, confirm prompt, and select `resilinet-ca.crt`.
4. Open `https://<ACTIVE-LAN-IP>:8443/#citizen` in Chrome and tap **Install app / Add to Home screen**.

## 4. Browser Storage Origin Separation (USB vs. Wireless)

Because Chrome partitions Service Worker caches and IndexedDB strictly by origin:
- `http://127.0.0.1:4180` retains original Phase 7 phone records (`fb7247b3`) and local PWA caches untouched.
- `https://<ACTIVE-LAN-IP>:8443` maintains an independent Service Worker and IndexedDB outbox for wireless testing. Syncing a new wireless SOS creates a fresh record with its own client-generated UUIDv4 in SQLite.

## 5. One-Command Launch & Safe Shutdown

- **Start full stack + wireless HTTPS:** `.\scripts\start_wireless_https.ps1`
- **Verify config/CA without launching:** `.\scripts\start_wireless_https.ps1 -CheckOnly`
- **Safe stop (preserves `:4173` fallback & DB):** `.\scripts\stop_resilinet.ps1`
