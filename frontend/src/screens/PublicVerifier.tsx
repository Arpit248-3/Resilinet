import { useEffect, useState } from 'react'
import { KeyRound, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react'
import { disaster, exerciseMode } from '@/api/operational'
import { ReceiptQrTools } from '@/components/ops/ReceiptQrTools'
import { Button } from '@/components/ui/button'
import { syncTrustedPublicKeysFromServer, type TrustedPublicKey } from '@/lib/cryptoReceipt'

export function PublicVerifier({
  online,
  token,
  onNavigate,
}: {
  online: boolean
  token?: string
  onNavigate: (hash: string) => void
}) {
  const scopeId = disaster || 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'
  const [keys, setKeys] = useState<TrustedPublicKey[]>([])
  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState('')

  async function refreshKeys() {
    if (!online) return
    setLoading(true)
    setStatusMsg('')
    try {
      const loaded = await syncTrustedPublicKeysFromServer(scopeId)
      setKeys(loaded)
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'Unable to fetch trusted public keys.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void refreshKeys()
  }, [online, scopeId])

  return (
    <div className="ops stack">
      <div className="between flex-wrap gap-2">
        <div>
          <h1>Independent Receipt Verification Portal</h1>
          <small className="muted">
            Read-only cryptographic audit workspace ·{' '}
            {exerciseMode ? 'Fictional flood drill scope' : 'Configured operation'} · Scope{' '}
            <code>{scopeId.slice(0, 8)}</code>
          </small>
        </div>
        <div className="flex gap-2 flex-wrap">
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#portal')}>
            Stakeholder portal
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!online || loading}
            onClick={() => void refreshKeys()}
          >
            <RefreshCw /> {loading ? 'Refreshing…' : 'Sync public keys'}
          </Button>
        </div>
      </div>

      <p className="notice amber">
        <ShieldAlert /> A valid Ed25519 signature verifies only that the official ResiliNet issuer signed
        this canonical RFC 8785 statement without modification. It does{' '}
        <strong>not</strong> prove physical supply handoff occurred unless independent delivery evidence is
        confirmed. This public verifier exposes zero private citizen SOS records.
      </p>

      <section className="panel pad stack">
        <ReceiptQrTools online={online} token={token} defaultDisasterId={scopeId} />
      </section>

      <section className="panel pad stack-tight">
        <div className="between flex-wrap gap-2">
          <h2>
            <KeyRound /> Trusted Ed25519 Public Key Registry ({keys.length})
          </h2>
          <span className="ops-tag teal">Public key registry · No private keys exposed</span>
        </div>
        {statusMsg && <small className="amber">{statusMsg}</small>}
        {keys.length === 0 ? (
          <small className="muted">
            {online
              ? 'No public keys fetched yet for this disaster scope.'
              : 'Offline mode: cached public keys inside IndexedDB remain active for verification.'}
          </small>
        ) : (
          <div className="stack-tight">
            {keys.map((k) => (
              <div key={k.key_id} className="ops-row stack-tight">
                <div className="between flex-wrap gap-2">
                  <b>
                    <ShieldCheck className="inline w-4 h-4 mr-1" /> Key {k.key_id.slice(0, 8)} ·{' '}
                    {k.algorithm} ({k.issuer_id})
                  </b>
                  <span
                    className={`ops-tag ${
                      k.status === 'active'
                        ? 'teal'
                        : k.status === 'retired'
                          ? 'amber'
                          : 'red'
                    }`}
                  >
                    {k.status}
                    {k.compromised ? ' (compromised)' : ''}
                  </span>
                </div>
                <small className="muted">
                  Public key: <code>{k.public_key_b64}</code> · Activated {k.activated_at.slice(0, 19)} UTC
                </small>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
