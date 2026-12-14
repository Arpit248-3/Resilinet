import { useState } from 'react'
import { FileCheck, History, KeyRound, ShieldAlert, ShieldCheck } from 'lucide-react'
import type { Operations } from '@/api/client'
import { verifyStatement } from '@/api/signature'
import { Button } from '@/components/ui/button'
import { clock, code, day, words } from '@/lib/utils'

export default function Verification({ ops }: { ops: Operations }) {
  const [audit, record] = useState<{ at: string; result: string; valid: boolean }[]>([])
  const [busy, setBusy] = useState(false)
  const [tamperMsg, setTamperMsg] = useState('')
  if (!ops.proof)
    return (
      <p className="state">
        No authorized delivery records loaded. The incident snapshot excludes receipts.
      </p>
    )
  const { statement: d, key, reservation: r } = ops.proof
  const canonicalPayload =
    'ResiliNet.delivery.v1\n' +
    JSON.stringify({
      event_id: d.id,
      issuer_id: d.issuer_id,
      kind: 'delivery.recorded',
      observed_at: d.observed_at,
      payload: { key_id: d.key_id, reservation_id: d.reservation_id },
      schema_version: 1,
    })

  async function verify() {
    setBusy(true)
    let valid = false
    let result = 'Check unavailable. Use a secure browser with Ed25519 support.'
    try {
      valid = await verifyStatement(d, key)
      result = valid ? 'Signature matches the exercise key' : 'Signature or key check failed'
    } catch {
      /* Keep unsupported browsers distinct from failed signatures. */
    }
    record((rows) => [{ at: new Date().toISOString(), valid, result }, ...rows])
    setBusy(false)
  }

  async function testTamper() {
    setBusy(true)
    try {
      const altered = { ...d, observed_at: d.observed_at.replace('30:00', '31:00') }
      const ok = await verifyStatement(altered, key)
      setTamperMsg(
        ok
          ? 'Unexpected acceptance of modified bytes'
          : 'Tamper check passed: modified timestamp (+1m) rejected by Web Crypto Ed25519.',
      )
    } catch {
      setTamperMsg('Tamper diagnostic unavailable in this browser.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack">
      <p className="notice amber">
        Separate OpenAPI receipt example, recorded after the flood snapshot. A signature authenticates a
        statement. Independent confirmation of physical delivery is still missing.
      </p>
      <div className="pillars">
        <div className="panel pad stack-tight">
          <small className="muted">1. Statement signature</small>
          <strong className={audit[0]?.valid ? 'teal' : ''}>
            {audit[0]?.valid ? 'Verified locally (Ed25519)' : 'Ready for local Web Crypto check'}
          </strong>
          <small>Binds event ID, issuer, timestamp, and reservation ID.</small>
        </div>
        <div className="panel pad stack-tight">
          <small className="muted">2. Key trust &amp; revocation</small>
          <strong className="amber">Exercise fixture key only</strong>
          <small>Live server key registry &amp; revocation lookup pending backend integration.</small>
        </div>
        <div className="panel pad stack-tight">
          <small className="muted">3. Physical handover</small>
          <strong className="amber">Missing physical confirmation</strong>
          <small>Cryptographic receipt alone never confirms community delivery.</small>
        </div>
      </div>
      <div className="two">
        <section className="panel">
          <div className="panel-head">
            <h2>
              <FileCheck />
              Delivery record
            </h2>
            <span className="count">DEL-{code(d.id)}</span>
          </div>
          <div className="pad stack">
            <h3>
              {ops.name(r.depot_id)} → {ops.name(r.village_id)}
            </h3>
            <dl className="facts">
              <dt>Reservation reference</dt>
              <dd>RES-{code(d.reservation_id)}</dd>
              <dt>Reserved quantity</dt>
              <dd>
                {r.quantity} × {words(r.sku)}
              </dd>
              <dt>Issuer</dt>
              <dd>Responder {code(d.issuer_id)}</dd>
              <dt>Statement observed</dt>
              <dd>
                {day(d.observed_at)} · {clock(d.observed_at)} UTC
              </dd>
              <dt>Receipt signature status</dt>
              <dd>{words(d.verification_status)} in fixture</dd>
              <dt>Physical delivery</dt>
              <dd className="amber">Unconfirmed</dd>
            </dl>
            <details>
              <summary>Receipt information &amp; canonical bytes</summary>
              <pre>{JSON.stringify(d, null, 2)}</pre>
              <pre>{canonicalPayload}</pre>
            </details>
          </div>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>
              <KeyRound />
              Signature verification
            </h2>
          </div>
          <div className="pad stack">
            <p>
              {key.algorithm} · Exercise key {code(key.id)}
            </p>
            <code>{key.public_key}</code>
            <p className="muted">
              Check the receipt bytes locally against the example public key. Live key trust and
              revocation checks are unavailable.
            </p>
            <div className="flex gap-3 flex-wrap">
              <Button onClick={verify} disabled={busy}>
                <ShieldCheck />
                {busy ? 'Checking…' : 'Verify signature locally'}
              </Button>
              <Button variant="outline" onClick={testTamper} disabled={busy}>
                <ShieldAlert />
                Test tampered statement
              </Button>
            </div>
            <p role="status" className={audit[0]?.valid ? 'teal' : 'amber'}>
              {audit[0]?.result ?? 'No local check yet'}
            </p>
            {tamperMsg && <p className="notice teal">{tamperMsg}</p>}
          </div>
        </section>
      </div>
      <section className="panel">
        <div className="panel-head">
          <h2>
            <History />
            Audit history
          </h2>
          <small>This view only</small>
        </div>
        <div className="pad stack">
          {audit.length ? (
            audit.map((a, i) => (
              <p key={i}>
                {a.at} · {a.result}
              </p>
            ))
          ) : (
            <p className="muted">No local verification attempts. Server audit history is unavailable.</p>
          )}
        </div>
      </section>
    </div>
  )
}
