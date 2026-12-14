# ResiliNet Final Demonstration Startup & Recovery Guide

## 1. Quick Verified Launch (Live Integrated Stack)

From `C:\Users\arpit\projects\Resilinet-integration` in Windows PowerShell:

```powershell
# 1. Verify configuration, live SQLite database, Ed25519 keys, and Alembic 0010 head
powershell -ExecutionPolicy Bypass -File .\scripts\start_integrated_demo.ps1 -CheckOnly

# 2. Reuse running listeners or start FastAPI (:8000), AI & Receipt workers, and UI (:4180)
powershell -ExecutionPolicy Bypass -File .\scripts\start_integrated_demo.ps1
```

- The launcher preserves any existing processes on ports `8000`, `4180`, and the standalone fallback on `4173`. It never deletes, re-seeds, or resets `%LOCALAPPDATA%\ResiliNet\live-phase7\phase7.sqlite3`.
- Also preserved alongside: Himanshu's clean sandbox stack launcher (`scripts/start_dev_stack.ps1`, documented in `docs/WINDOWS_INTEGRATION_STARTUP.md`).

## 2. Coordinator & Responder Login Helper (Zero Printed Secrets)

```powershell
# Copy the demo coordinator password directly to Windows Clipboard (never prints):
powershell -ExecutionPolicy Bypass -File .\scripts\copy_demo_password.ps1 -Account demo

# Or copy the field volunteer password:
powershell -ExecutionPolicy Bypass -File .\scripts\copy_demo_password.ps1 -Account field
```

1. Open **`http://127.0.0.1:4180/#operations`** in Chrome/Brave.
2. Enter Username **`demo`** (for coordinator) or **`field`** (for responder).
3. Paste (`Ctrl+V`) into **Password** and click **Sign in**.
4. When your browser prompts **Save password**, click **Save** so credentials are stored in your local browser password manager, then clear the clipboard (`Set-Clipboard -Value ""` in PowerShell).

## 3. Application URLs

| Workspace | URL | Notes |
| --- | --- | --- |
| Integrated Command Center | `http://127.0.0.1:4180/#operations` (`#overview`) | Collapsible sidebar (`#incidents`, `#intelligence`, `#silent-zones`, `#map`, `#logistics`, `#missions`, `#verification`) |
| Integrated Citizen Offline PWA | `http://127.0.0.1:4180/#citizen` | IndexedDB + Service Worker + Real GPS + FastAPI sync |
| Simulation Laboratory | `http://127.0.0.1:4180/#simulation` | 12 Python presets + Guided Demo + Evidence Center + **Live Python Engine (`POST /simulation/run`)** |
| Backend Dependency Health | `http://127.0.0.1:8000/api/health/dependencies` | Database, `sos-en-v2` worker, `receipt_worker`, and routing status |
| Standalone Fallback Demo | `http://127.0.0.1:4173/#command` | Unconnected exercise UI (`!disaster` mode), preserved for safety fallback |

## 4. Demonstration Recovery Playbook (Non-Destructive)

- **Browser still shows old interface**: If signed out, the updated SW auto-activates cleanly; if signed in or on `#citizen`, click **`Reload updated UI`** in the top bar (never clear IndexedDB / site data).
- **Expired session / 401**: Run `copy_demo_password.ps1 -Account demo` and sign in again (`OpsSession` is stored in memory only).
- **Android USB disconnected / forwarding lost**: Connect Motorola Edge 60 Pro, confirm USB debugging authorization, and run:
  `& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" reverse tcp:4180 tcp:4180`
- **Offline tiles unavailable offline**: Uncheck **OSM street tiles**; the offline WGS84 corridor vectors and Leaflet schematic fallback work 100% without external network access.
- **SQLite compatibility note**: Live Windows runs use Python `3.13.17` (`SQLite 3.53.4`) in `%LOCALAPPDATA%\ResiliNet\venv-integration` without custom DLL injection.
