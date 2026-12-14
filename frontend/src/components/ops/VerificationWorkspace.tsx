import { FileCheck, ShieldAlert, ShieldCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { exerciseMode } from '@/api/operational'
import { ReceiptQrTools } from '@/components/ops/ReceiptQrTools'
import type { SignedReceiptBundle } from '@/lib/cryptoReceipt'
import { readable, short, type Board, type Receipt } from '@/types/operations'

export function VerificationWorkspace({
  data,
  receipt,
  verification,
  disabled,
  online = true,
  token,
  onRun,
  requestApi,
  onSelectReceipt,
  onClearVerification,
  onCheck,
  onNotify,
}: {
  data: Board
  receipt?: Receipt
  verification: string
  disabled: boolean
  online?: boolean
  token?: string
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onSelectReceipt: (r: Receipt) => void
  onClearVerification: () => void
  onCheck: (r: Receipt) => Promise<void>
  onNotify: (msg: string) => void
}) {
  const metric = data.counts
  return (
    <section className="panel pad stack">
      <div className="between flex-wrap gap-2">
        <h2>
          <ShieldCheck /> Delivery records &amp; receipt verification
        </h2>
        <Button
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={() =>
            onRun(async () => {
              const result = await requestApi<{
                total: number
                checked_receipts: number
                discrepancies: { code: string }[]
              }>('/reconciliation')
              onNotify(
                result.total +
                  ' discrepancies · ' +
                  result.checked_receipts +
                  ' receipts checked ' +
                  result.discrepancies.map((x) => x.code).join(', '),
              )
            })
          }
        >
          Check consistency
        </Button>
      </div>

      <div className="ops-three-col">
        <div className="ops-ai-box stack-tight">
          <small className="muted">1. Signed delivery statement</small>
          <b>{metric.deliveries} validated delivery record(s)</b>
          <small className="muted">Records stock custody transition and receipt linkage in SQLite.</small>
        </div>
        <div className="ops-ai-box stack-tight">
          <small className="muted">2. Cryptographic signature</small>
          <b className="teal">
            {data.signatures.signing_failed ? (
              <span className="red">{data.signatures.signing_failed} signing failed</span>
            ) : (
              `Ed25519 · ${data.signatures.signature_pending ?? 0} awaiting signature`
            )}
          </b>
          <small className="muted">Verifies server signature and trusted public key bytes only.</small>
        </div>
        <div className="ops-ai-box stack-tight">
          <small className="muted">3. Independent physical proof</small>
          <b className="amber">Unconfirmed unless separately audited</b>
          <small className="muted">
            Cryptographic verification never proves that physical supplies reached recipients.
          </small>
        </div>
      </div>

      <p className="muted">
        {metric.deliveries} current · {data.signatures.signature_pending ?? 0} awaiting signature ·{' '}
        {data.signatures.signing_failed ?? 0} failed · {metric.reconcile_deliveries} need review
      </p>

      {data.deliveries.length === 0 ? (
        <p className="muted">No delivery records committed yet for this operation.</p>
      ) : (
        data.deliveries.map((d) => (
          <div key={d.delivery_id} className="ops-row between flex-wrap gap-2">
            <span>
              {short(d.delivery_id)} · {d.record_status} · {readable(d.signature_status)} · Evidence{' '}
              {readable(d.evidence_status)}
            </span>
            {d.receipt_id && (
              <Button
                variant="outline"
                disabled={disabled}
                onClick={() =>
                  onRun(async () => {
                    const r = await requestApi<Receipt>('/receipts/' + d.receipt_id)
                    onSelectReceipt(r)
                    onClearVerification()
                    await onCheck(r)
                  })
                }
              >
                <FileCheck /> Verify receipt
              </Button>
            )}
          </div>
        ))
      )}

      {verification && (
        <p role="status" className={`notice ${verification.startsWith('Signature verified') ? 'teal' : 'amber'}`}>
          <ShieldAlert /> {verification}
        </p>
      )}

      {receipt && (
        <div className="ops-ai-box stack-tight">
          <strong className="teal">Inspected statement payload</strong>
          <div className="ops-fact-row">
            {receipt.receipt.receipt_id && <span>Receipt: {short(receipt.receipt.receipt_id)}</span>}
            {receipt.receipt.assignment_id && (
              <span>Assignment: {short(receipt.receipt.assignment_id)}</span>
            )}
            {receipt.receipt.issuer_id && <span>Issuer: {short(receipt.receipt.issuer_id)}</span>}
            {receipt.receipt.issued_at && <span>Issued: {receipt.receipt.issued_at}</span>}
            <span>
              Items: {receipt.receipt.items.map((x) => `${x.quantity} ${x.unit ?? 'unit'}`).join(', ')}
            </span>
          </div>
          {exerciseMode && (
            <div className="ops-actions">
              <Button
                variant="outline"
                disabled={disabled}
                onClick={() =>
                  onRun(async () => {
                    const copy = structuredClone(receipt)
                    copy.receipt.items[0].quantity += 1
                    await onCheck(copy)
                  })
                }
              >
                Test altered quantity
              </Button>
            </div>
          )}
        </div>
      )}

      <ReceiptQrTools
        inspectedBundle={
          receipt?.receipt?.receipt_id && receipt.receipt.disaster_id
            ? (receipt as unknown as SignedReceiptBundle)
            : null
        }
        online={online}
        token={token}
        defaultDisasterId={data.disaster_id}
        onImportedBundle={(bundle) => {
          onSelectReceipt(bundle as unknown as Receipt)
          onClearVerification()
        }}
      />
    </section>
  )
}
