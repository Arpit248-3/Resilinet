import { useEffect, useState } from 'react'
import QRCode from 'qrcode'
import {
  Activity,
  Award,
  Boxes,
  Building2,
  ClipboardCheck,
  HeartPulse,
  Home,
  Lock,
  QrCode,
  Radio,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Truck,
  Users,
  Wifi,
} from 'lucide-react'
import { disaster, exerciseMode } from '@/api/operational'
import { Button } from '@/components/ui/button'
import type { OpsSession } from '@/types/operations'

type WirelessInfo = {
  https_origin?: string
  lan_ip?: string | null
  port?: number
  wifi_ssid?: string | null
  network_category?: string | null
  client_isolation_risk?: boolean
  ca_cert_path?: string
  git_commit?: string
  build_time_utc?: string
}

type StakeholderRoleCard = {
  id: string
  title: string
  hash: string
  backendRole: string
  scopeNote: string
  summary: string
  icon: typeof Users
  accent: 'teal' | 'amber' | 'purple' | 'blue'
}

const STAKEHOLDER_CARDS: StakeholderRoleCard[] = [
  {
    id: 'citizen',
    title: 'Citizen',
    hash: '#citizen',
    backendRole: 'Guest / Local Reporter',
    scopeNote: 'Own reports · Capabilities only',
    summary:
      'Create SOS reports offline (IndexedDB + UUIDv4), capture device GPS, verify relief QRs offline, and check private status.',
    icon: Smartphone,
    accent: 'teal',
  },
  {
    id: 'volunteer',
    title: 'Community Volunteer',
    hash: '#volunteer',
    backendRole: 'volunteer (field account)',
    scopeNote: 'Community / road observations · Own tasks',
    summary:
      'Submit persisted corridor condition and welfare observations (`POST /hazards/observations`) and inspect authorized field tasks without reading private citizen SOS text.',
    icon: Radio,
    accent: 'purple',
  },
  {
    id: 'coordinator',
    title: 'Emergency Coordinator',
    hash: '#operations',
    backendRole: 'coordinator (demo account)',
    scopeNote: 'Incident review · Priority · Allocation',
    summary:
      'Inspect sanitized previews, confirm candidate clusters, override priority, manage silent-zone outreach, approve allocations, and monitor telemetry.',
    icon: ShieldAlert,
    accent: 'teal',
  },
  {
    id: 'responder',
    title: 'Field Responder & Rescue Team',
    hash: '#missions',
    backendRole: 'volunteer / coordinator',
    scopeNote: 'Assigned missions · GPS · Delivery custody',
    summary:
      'View assigned relief missions, compute routes around road hazards, stream foreground GPS telemetry, confirm handover custody, and view signed receipts.',
    icon: Truck,
    accent: 'teal',
  },
  {
    id: 'ngo',
    title: 'NGO & Relief Partner',
    hash: '#ngo',
    backendRole: 'Shared Coordinator RBAC view',
    scopeNote: 'Single-tenant stock (multi-org pending v0.2)',
    summary:
      'Track unmet humanitarian demand, depot availability, shortfalls, and assigned relief dispatches across shared operation stock.',
    icon: Building2,
    accent: 'blue',
  },
  {
    id: 'logistics',
    title: 'Logistics & Warehouse',
    hash: '#logistics',
    backendRole: 'coordinator (inventory write)',
    scopeNote: 'Stock lots · FEFO · Reservations',
    summary:
      'Manage depot on-hand/reserved/in-transit/delivered/returned counts, inspect FEFO lot expiration, propose & approve allocations.',
    icon: Boxes,
    accent: 'teal',
  },
  {
    id: 'medical',
    title: 'Medical Response Personnel',
    hash: '#medical',
    backendRole: 'Shared Coordinator RBAC view',
    scopeNote: 'Medical SOS filter (heuristic only)',
    summary:
      'Focus on incidents and reports requesting medical aid, injuries, or rescue; live hospital/ambulance capacity intentionally omitted as unavailable.',
    icon: HeartPulse,
    accent: 'amber',
  },
  {
    id: 'shelter',
    title: 'Shelter & Relief Camp',
    hash: '#shelter',
    backendRole: 'Shared Coordinator RBAC view',
    scopeNote: 'Zone needs · Water/food (no fake occupancy)',
    summary:
      'Review monitored zones and drinking-water/food stock levels supporting sheltered communities without fabricated occupancy counters.',
    icon: Home,
    accent: 'amber',
  },
  {
    id: 'verifier',
    title: 'Auditor & Independent Verifier',
    hash: '#verify',
    backendRole: 'Public / Unauthenticated Read-Only',
    scopeNote: 'Public Ed25519 keys · Offline QR verification',
    summary:
      'Verify Ed25519 delivery statements online or offline without accessing private SOS data or signing keys; test tampering detection.',
    icon: ShieldCheck,
    accent: 'teal',
  },
  {
    id: 'admin',
    title: 'Disaster Administrator',
    hash: '#admin',
    backendRole: 'coordinator / administrator',
    scopeNote: 'Readiness · Utilization · Trust registry',
    summary:
      'Oversight summary of system dependencies, workers, key registry lifecycle, unmet resource gaps, and operational coverage.',
    icon: Award,
    accent: 'blue',
  },
]

export function StakeholderPortal({
  online,
  session,
  onNavigate,
}: {
  online: boolean
  session?: OpsSession
  onNavigate: (hash: string) => void
}) {
  const [wirelessInfo, setWirelessInfo] = useState<WirelessInfo | null>(null)
  const [mobileTarget, setMobileTarget] = useState<'#citizen' | '#portal' | '#verify' | '#missions'>(
    '#citizen',
  )
  const [accessQrUrl, setAccessQrUrl] = useState('')

  useEffect(() => {
    fetch('/wireless-info.json', { cache: 'no-store' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: WirelessInfo | null) => {
        if (data) setWirelessInfo(data)
      })
      .catch(() => undefined)
  }, [online])

  const activeOrigin = wirelessInfo?.https_origin || window.location.origin
  const fullTargetUrl = `${activeOrigin.replace(/\/$/, '')}/${mobileTarget}`

  useEffect(() => {
    void QRCode.toDataURL(fullTargetUrl, {
      errorCorrectionLevel: 'M',
      margin: 2,
      scale: 5,
      color: { dark: '#000000', light: '#ffffff' },
    })
      .then(setAccessQrUrl)
      .catch(() => setAccessQrUrl(''))
  }, [fullTargetUrl])

  return (
    <div className="ops stack">
      <div className="between flex-wrap gap-2">
        <div>
          <h1>ResiliNet Multi-Stakeholder Ecosystem</h1>
          <small className="muted">
            Offline-First AI for Fair and Verifiable Disaster Relief ·{' '}
            {exerciseMode ? 'Fictional South Bengaluru / Exercise Scope' : 'Live Scope'}{' '}
            {disaster ? `(${disaster.slice(0, 8)})` : '(Standalone fixture)'}
          </small>
        </div>
        <div className="flex gap-2 flex-wrap">
          <span className={`source ${window.isSecureContext ? '' : 'amber'}`}>
            <Lock /> {window.isSecureContext ? 'Secure Context Active' : 'Insecure Origin (GPS/Camera limited)'}
          </span>
          <span className="source">
            <Users /> Active session: {session ? `${session.role}` : 'Guest / Unauthenticated'}
          </span>
        </div>
      </div>

      <p className="notice teal">
        <strong>Backend-Enforced RBAC:</strong> Selecting a stakeholder workspace below routes to that
        role&apos;s interface — FastAPI authentication (<code>/api/auth/login</code>) and database grants
        strictly control all read/write permissions. Citizens and public receipt verifiers need zero staff
        credentials.
      </p>

      <section className="panel pad stack">
        <div className="between flex-wrap gap-2">
          <h2>
            <Wifi /> Wireless Mobile Access &amp; PWA Connection Hub
          </h2>
          <span className="badge teal">
            {wirelessInfo?.https_origin ? 'Wireless HTTPS Ready' : 'Local Preview Origin'}
          </span>
        </div>

        <div className="ops-two-col">
          <div className="stack-tight">
            <small>
              <strong>Primary Origin:</strong> <code>{activeOrigin}</code>
            </small>
            {wirelessInfo?.lan_ip && (
              <small className="muted">
                Host LAN IP: <code>{wirelessInfo.lan_ip}</code> · Port <code>{wirelessInfo.port ?? 8443}</code>
                {wirelessInfo.wifi_ssid ? ` · Wi-Fi: ${wirelessInfo.wifi_ssid}` : ''}
                {wirelessInfo.git_commit ? ` · Build ${wirelessInfo.git_commit}` : ''}
              </small>
            )}
            {wirelessInfo?.client_isolation_risk && (
              <p className="notice amber">
                Active Wi-Fi appears to be a shared/public network ({wirelessInfo.wifi_ssid || 'Public'}). If
                the phone cannot reach <code>{activeOrigin}</code>, connect both devices to a private mobile
                hotspot or private Wi-Fi router cleanly without client isolation.
              </p>
            )}
            <div className="stack-tight">
              {wirelessInfo?.https_origin ? (
                <>
                  <small>
                    <strong>1. Download Root CA (once per phone):</strong> Open{' '}
                    <code>{activeOrigin}/resilinet-ca.crt</code> on Android →{' '}
                    <em>
                      Settings → Security → Encryption &amp; credentials → Install a certificate → CA
                      certificate
                    </em>
                    .
                  </small>
                  <small>
                    <strong>2. Install PWA:</strong> Open <code>{activeOrigin}/#citizen</code> in Chrome →
                    tap <em>Install app / Add to Home screen</em> (standalone manifest, IndexedDB + GPS +
                    camera QR).
                  </small>
                </>
              ) : (
                <small>
                  Viewing via localhost proxy (<code>{activeOrigin}</code>). Run{' '}
                  <code>.\scripts\start_wireless_https.ps1</code> to launch trusted wireless HTTPS on
                  port <code>8443</code> with one-tap Android CA download.
                </small>
              )}
              <small className="muted">
                Note: <code>http://127.0.0.1:4180</code> (USB ADB) and HTTPS LAN use separate browser
                origins — existing phone IndexedDB history on <code>127.0.0.1:4180</code> remains preserved
                untouched.
              </small>
            </div>
            <div className="flex gap-2 flex-wrap">
              {(
                [
                  ['#citizen', 'Citizen PWA'],
                  ['#verify', 'Public Verifier'],
                  ['#missions', 'Responder Missions'],
                  ['#portal', 'Stakeholder Portal'],
                ] as const
              ).map(([target, label]) => (
                <Button
                  key={target}
                  type="button"
                  size="sm"
                  variant={mobileTarget === target ? 'default' : 'outline'}
                  onClick={() => setMobileTarget(target)}
                >
                  {label}
                </Button>
              ))}
            </div>
          </div>

          <div className="ops-ai-box stack-tight">
            <div className="between flex-wrap gap-2">
              <strong>
                <QrCode className="inline w-4 h-4 mr-1" /> Mobile Access Link QR
              </strong>
              <span className="ops-tag amber">Connection URL only · Not a delivery receipt</span>
            </div>
            {accessQrUrl && (
              <div className="flex gap-3 items-center flex-wrap">
                <img
                  src={accessQrUrl}
                  alt={`QR link to open ${fullTargetUrl}`}
                  width={168}
                  height={168}
                  className="rounded border border-slate-700 bg-white p-1"
                />
                <div className="stack-tight">
                  <code>{fullTargetUrl}</code>
                  <small className="muted">
                    Contains URL only (zero passwords, zero JWT tokens, zero secrets).
                  </small>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      location.hash = mobileTarget
                      onNavigate(mobileTarget)
                    }}
                  >
                    Open target screen
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>

      <div className="ops-two-col">
        {STAKEHOLDER_CARDS.map((card) => {
          const Icon = card.icon
          return (
            <section key={card.id} className="panel pad stack-tight">
              <div className="between flex-wrap gap-2">
                <h2>
                  <Icon /> {card.title}
                </h2>
                <span className={`ops-tag ${card.accent === 'blue' ? '' : card.accent}`}>
                  {card.backendRole}
                </span>
              </div>
              <small className="teal">{card.scopeNote}</small>
              <small className="muted">{card.summary}</small>
              <div className="ops-actions">
                <Button
                  type="button"
                  size="sm"
                  onClick={() => {
                    location.hash = card.hash
                    onNavigate(card.hash)
                  }}
                >
                  <ClipboardCheck /> Open {card.title}
                </Button>
              </div>
            </section>
          )
        })}
      </div>

      <section className="panel pad stack-tight">
        <div className="between flex-wrap gap-2">
          <h2>
            <Activity /> Backend RBAC Permission Summary
          </h2>
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#operations')}>
            Staff sign-in / switch account
          </Button>
        </div>
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Role permission matrix">
          <table>
            <thead>
              <tr>
                <th>Backend Role</th>
                <th>Permitted Operations</th>
                <th>Restricted Data &amp; Controls</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <strong>Guest / Citizen</strong>
                </td>
                <td>Save offline SOS (IndexedDB), sync via capability header, verify QRs, check own status</td>
                <td>Cannot view dashboard, other citizen SOS prose, inventory, or responder locations</td>
              </tr>
              <tr>
                <td>
                  <strong>Public Verifier</strong>
                </td>
                <td>Read disaster public keys, scan QR, verify online &amp; offline Ed25519 signatures</td>
                <td>Zero access to citizen SOS reports, incidents, inventory, or private signing keys</td>
              </tr>
              <tr>
                <td>
                  <strong>Volunteer (`field`)</strong>
                </td>
                <td>Assigned missions, road graph, submit corridor hazard/condition observations, GPS share, delivery confirm</td>
                <td>HTTP 403 on `/dashboard`, cluster linking, incident overrides, inventory write, and live simulation</td>
              </tr>
              <tr>
                <td>
                  <strong>Coordinator (`demo`) / Admin</strong>
                </td>
                <td>Full operations desk, priority overrides, silent zones, allocation, inventory, simulations, key audit</td>
                <td>Cannot alter citizen SOS history or forge physical delivery confirmation flags</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
