import { useCallback, useEffect, useRef, useState } from 'react'
import jsQR from 'jsqr'
import QRCode from 'qrcode'
import {
  Camera,
  CameraOff,
  CheckCircle2,
  Download,
  FileJson,
  ImageUp,
  KeyRound,
  QrCode,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  WifiOff,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { disaster } from '@/api/operational'
import {
  encodeReferenceReceiptQr,
  encodeSelfContainedReceiptQr,
  listCachedTrustedKeys,
  parseScannedReceiptInput,
  syncTrustedPublicKeysFromServer,
  verifyReceiptOfflineWithTrustedKeys,
  type OfflineVerificationOutcome,
  type SignedReceiptBundle,
  type TrustedPublicKey,
} from '@/lib/cryptoReceipt'

type VerifyBanner = {
  valid: boolean
  headline: string
  details: string[]
  source: 'online_server' | 'offline_webcrypto'
  tamperedTest?: boolean
  physicalConfirmed?: boolean
}

export function ReceiptQrTools({
  inspectedBundle,
  online,
  token,
  defaultDisasterId,
  compact = false,
  onImportedBundle,
}: {
  inspectedBundle?: SignedReceiptBundle | null
  online: boolean
  token?: string
  defaultDisasterId?: string | null
  compact?: boolean
  onImportedBundle?: (bundle: SignedReceiptBundle) => void
}) {
  const scopeId =
    inspectedBundle?.receipt?.disaster_id ||
    defaultDisasterId ||
    disaster ||
    'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'

  const [qrMode, setQrMode] = useState<'self_contained' | 'reference'>('self_contained')
  const [qrImageUrl, setQrImageUrl] = useState('')
  const [qrOverDensity, setQrOverDensity] = useState(false)
  const [qrError, setQrError] = useState('')

  const [cachedKeys, setCachedKeys] = useState<TrustedPublicKey[]>([])
  const [keySyncStatus, setKeySyncStatus] = useState('')
  const [pasteInput, setPasteInput] = useState('')
  const [banner, setBanner] = useState<VerifyBanner | null>(null)
  const [activePayload, setActivePayload] = useState<SignedReceiptBundle | null>(
    inspectedBundle ?? null,
  )
  const [busy, setBusy] = useState(false)

  // Camera scanning state & full MediaStream cleanup
  const [cameraActive, setCameraActive] = useState(false)
  const [cameraMsg, setCameraMsg] = useState('')
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const rafRef = useRef<number | null>(null)
  const imgFileRef = useRef<HTMLInputElement | null>(null)
  const jsonFileRef = useRef<HTMLInputElement | null>(null)

  const refreshCachedKeys = useCallback(async () => {
    const keys = await listCachedTrustedKeys()
    setCachedKeys(keys)
  }, [])

  useEffect(() => {
    void refreshCachedKeys()
  }, [refreshCachedKeys])

  // Auto-sync public keys opportunistically when online so offline verification is ready
  useEffect(() => {
    if (!online || !scopeId) return
    let active = true
    syncTrustedPublicKeysFromServer(scopeId)
      .then((keys) => {
        if (active) setCachedKeys(keys)
      })
      .catch(() => undefined)
    return () => {
      active = false
    }
  }, [online, scopeId])

  useEffect(() => {
    if (inspectedBundle) setActivePayload(inspectedBundle)
  }, [inspectedBundle])

  useEffect(() => {
    let active = true
    if (!inspectedBundle?.receipt?.receipt_id || !inspectedBundle?.signature_b64) {
      setQrImageUrl('')
      setQrOverDensity(false)
      setQrError('')
      return
    }
    try {
      const encoded =
        qrMode === 'self_contained'
          ? encodeSelfContainedReceiptQr(
              inspectedBundle.receipt,
              inspectedBundle.signature_b64,
            )
          : {
              payloadText: encodeReferenceReceiptQr(
                inspectedBundle.receipt.disaster_id,
                inspectedBundle.receipt.receipt_id,
              ),
              exceedsSafeQrDensity: false,
            }
      const qrInput = encoded.exceedsSafeQrDensity
        ? encodeReferenceReceiptQr(
            inspectedBundle.receipt.disaster_id,
            inspectedBundle.receipt.receipt_id,
          )
        : encoded.payloadText
      setQrOverDensity(encoded.exceedsSafeQrDensity)
      setQrError('')
      void QRCode.toDataURL(qrInput, {
        errorCorrectionLevel: encoded.exceedsSafeQrDensity ? 'M' : 'L',
        margin: 4,
        scale: 5,
        color: { dark: '#000000', light: '#ffffff' },
      }).then((url) => {
        if (active) setQrImageUrl(url)
      })
    } catch (err) {
      if (active) {
        setQrImageUrl('')
        setQrError(err instanceof Error ? err.message : 'Unable to encode receipt QR')
      }
    }
    return () => {
      active = false
    }
  }, [inspectedBundle, qrMode])

  const stopCamera = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop()
      }
      streamRef.current = null
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null
    }
    setCameraActive(false)
  }, [])

  useEffect(() => () => stopCamera(), [stopCamera])

  async function verifyBundleOffline(
    bundle: SignedReceiptBundle,
    tamperedTest = false,
  ): Promise<OfflineVerificationOutcome> {
    const out = await verifyReceiptOfflineWithTrustedKeys(bundle.receipt, bundle.signature_b64)
    setBanner({
      valid: out.ok,
      source: 'offline_webcrypto',
      tamperedTest,
      physicalConfirmed: false,
      headline: out.ok
        ? `Offline Ed25519 signature VALID (${out.trust_status.replaceAll('_', ' ')})`
        : `Offline verification REJECTED (${out.trust_status.replaceAll('_', ' ')})`,
      details: [
        `Receipt ${out.receipt_id.slice(0, 8)} · Key ${out.key_id.slice(0, 8)} (${out.key_status})`,
        ...(out.payload_sha256 ? [`Payload SHA-256: ${out.payload_sha256.slice(0, 16)}…`] : []),
        ...out.warnings,
      ],
    })
    return out
  }

  async function verifyBundleAuto(bundle: SignedReceiptBundle, forceOffline = false) {
    setBusy(true)
    try {
      setActivePayload(bundle)
      if (!forceOffline && online) {
        try {
          const res = await fetch('/api/receipts/verify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              schema_version: 1,
              receipt: bundle.receipt,
              signature_b64: bundle.signature_b64,
            }),
          })
          if (res.ok) {
            const data = (await res.json()) as {
              cryptographic_valid: boolean
              trusted_issuer: boolean
              trust_status: string
              record_status: string
              physical_delivery_confirmed: boolean
              warnings: string[]
            }
            const ok = data.cryptographic_valid && data.trusted_issuer
            setBanner({
              valid: ok,
              source: 'online_server',
              physicalConfirmed: data.physical_delivery_confirmed,
              headline: ok
                ? `Verified online (${data.trust_status.replaceAll('_', ' ')} · ${data.record_status})`
                : `Server rejected (${data.trust_status.replaceAll('_', ' ')})`,
              details: [
                data.physical_delivery_confirmed
                  ? 'Physical delivery confirmed with independent evidence.'
                  : 'Cryptographic integrity confirmed; physical handoff UNCONFIRMED unless audited.',
                ...data.warnings,
              ],
            })
            return
          }
        } catch {
          // Network failure drops cleanly to offline trusted-key verification below
        }
      }
      await verifyBundleOffline(bundle)
    } finally {
      setBusy(false)
    }
  }

  async function handleDecodedText(raw: string) {
    setPasteInput(raw)
    try {
      const parsed = parseScannedReceiptInput(raw)
      if (parsed.kind === 'reference') {
        if (!online) {
          setBanner({
            valid: false,
            source: 'offline_webcrypto',
            headline: 'Reference URI QR requires network connectivity',
            details: [
              `URI points to receipt ${parsed.receipt_id.slice(0, 8)} under disaster ${parsed.disaster_id.slice(0, 8)}.`,
              'Scan a self-contained Format A QR or import a downloaded .resilinet-receipt.json file while offline.',
            ],
          })
          return
        }
        if (!token) {
          setBanner({
            valid: false,
            source: 'online_server',
            headline: 'Reference URI detected — sign in as responder/coordinator to fetch receipt',
            details: [
              `GET /api/disasters/${parsed.disaster_id}/receipts/${parsed.receipt_id} requires an authenticated session. Citizens can scan full self-contained QR receipts directly.`,
            ],
          })
          return
        }
        setBusy(true)
        try {
          const r = await fetch(
            `/api/disasters/${parsed.disaster_id}/receipts/${parsed.receipt_id}`,
            { headers: { Authorization: `Bearer ${token}` } },
          )
          if (!r.ok) throw new Error(`HTTP ${r.status}`)
          const bundle = (await r.json()) as SignedReceiptBundle
          onImportedBundle?.(bundle)
          await verifyBundleAuto(bundle)
        } catch (err) {
          setBanner({
            valid: false,
            source: 'online_server',
            headline: 'Failed to retrieve referenced receipt',
            details: [err instanceof Error ? err.message : 'Request failed'],
          })
        } finally {
          setBusy(false)
        }
        return
      }

      const bundle: SignedReceiptBundle = {
        receipt: parsed.receipt,
        signature_b64: parsed.signature_b64,
      }
      onImportedBundle?.(bundle)
      await verifyBundleAuto(bundle)
    } catch (err) {
      setBanner({
        valid: false,
        source: 'offline_webcrypto',
        headline: 'Invalid QR / receipt payload',
        details: [err instanceof Error ? err.message : 'Could not parse receipt payload'],
      })
    }
  }

  async function startCameraScan() {
    setCameraMsg('')
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraMsg('Camera scanning is unavailable on this browser; upload a QR PNG or paste JSON below.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' } },
        audio: false,
      })
      streamRef.current = stream
      setCameraActive(true)
      const video = videoRef.current
      if (!video) return
      video.srcObject = stream
      await video.play()

      const canvas = document.createElement('canvas')
      const ctx = canvas.getContext('2d', { willReadFrequently: true })
      const scanFrame = () => {
        if (!streamRef.current || !videoRef.current || videoRef.current.readyState < 2 || !ctx) {
          if (streamRef.current) rafRef.current = requestAnimationFrame(scanFrame)
          return
        }
        const w = videoRef.current.videoWidth
        const h = videoRef.current.videoHeight
        if (w > 0 && h > 0) {
          canvas.width = w
          canvas.height = h
          ctx.drawImage(videoRef.current, 0, 0, w, h)
          const img = ctx.getImageData(0, 0, w, h)
          const code = jsQR(img.data, w, h, { inversionAttempts: 'dontInvert' })
          if (code?.data) {
            stopCamera()
            setCameraMsg('QR code captured from camera.')
            void handleDecodedText(code.data)
            return
          }
        }
        if (streamRef.current) {
          rafRef.current = requestAnimationFrame(scanFrame)
        }
      }
      rafRef.current = requestAnimationFrame(scanFrame)
    } catch {
      stopCamera()
      setCameraMsg('Camera permission declined or unavailable; upload a QR image or import JSON.')
    }
  }

  async function handleImageUpload(file: File | undefined) {
    if (!file) return
    const bitmap = await createImageBitmap(file)
    try {
      const canvas = document.createElement('canvas')
      canvas.width = bitmap.width
      canvas.height = bitmap.height
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('Canvas 2D context unavailable')
      ctx.drawImage(bitmap, 0, 0)
      const img = ctx.getImageData(0, 0, bitmap.width, bitmap.height)
      const code = jsQR(img.data, bitmap.width, bitmap.height, {
        inversionAttempts: 'attemptBoth',
      })
      if (!code?.data) {
        setBanner({
          valid: false,
          source: 'offline_webcrypto',
          headline: 'No QR code detected in uploaded image',
          details: ['Ensure the PNG/JPEG depicts a clear square QR code without severe blur.'],
        })
        return
      }
      await handleDecodedText(code.data)
    } finally {
      bitmap.close()
    }
  }

  async function handleJsonFileImport(file: File | undefined) {
    if (!file) return
    const text = await file.text()
    await handleDecodedText(text)
  }

  function downloadReceiptFile(bundle: SignedReceiptBundle) {
    const encoded = encodeSelfContainedReceiptQr(bundle.receipt, bundle.signature_b64)
    const blob = new Blob([encoded.payloadText + '\n'], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `receipt-${bundle.receipt.receipt_id.slice(0, 8)}.resilinet-receipt.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  async function runTamperTest(bundle: SignedReceiptBundle) {
    const tampered: SignedReceiptBundle = {
      ...bundle,
      receipt: {
        ...bundle.receipt,
        items: bundle.receipt.items.map((item, idx) =>
          idx === 0 ? { ...item, quantity: item.quantity + 1 } : item,
        ),
      },
    }
    await verifyBundleOffline(tampered, true)
  }

  return (
    <div className="stack">
      {inspectedBundle && (
        <div className="ops-ai-box stack-tight">
          <div className="between flex-wrap gap-2">
            <strong>
              <QrCode className="inline w-4 h-4 mr-1" /> Signed receipt QR &amp; portable bundle
            </strong>
            <div className="flex gap-2 flex-wrap">
              <Button
                type="button"
                size="sm"
                variant={qrMode === 'self_contained' ? 'default' : 'outline'}
                onClick={() => setQrMode('self_contained')}
              >
                Self-contained QR (Offline)
              </Button>
              <Button
                type="button"
                size="sm"
                variant={qrMode === 'reference' ? 'default' : 'outline'}
                onClick={() => setQrMode('reference')}
              >
                Compact Reference URI
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => downloadReceiptFile(inspectedBundle)}
              >
                <Download /> Download .resilinet-receipt.json
              </Button>
            </div>
          </div>

          {qrOverDensity && (
            <p className="notice amber">
              Receipt exceeds safe single-QR byte density; QR switched to Reference URI automatically.
              Use the downloadable <code>.resilinet-receipt.json</code> for full offline verification.
            </p>
          )}
          {qrError && <p className="red">{qrError}</p>}

          {qrImageUrl && (
            <div className="flex gap-4 flex-wrap items-center">
              <img
                src={qrImageUrl}
                alt="Ed25519 signed delivery receipt QR code"
                width={compact ? 176 : 216}
                height={compact ? 176 : 216}
                className="rounded border border-slate-700 bg-slate-50 p-1"
              />
              <div className="stack-tight">
                <small>
                  <b>Format:</b>{' '}
                  {qrMode === 'self_contained' && !qrOverDensity
                    ? 'Format A · Self-contained Ed25519 signed RFC 8785 JSON'
                    : 'Format B · Reference URI (requires server lookup + auth)'}
                </small>
                <small className="muted">
                  Receipt: <code>{inspectedBundle.receipt.receipt_id}</code> · Key:{' '}
                  <code>{inspectedBundle.receipt.key_id.slice(0, 8)}</code>
                </small>
                <small className="muted">
                  Public keys are never embedded as trust roots inside the QR. Verifiers use locally cached{' '}
                  <code>/keys</code> registry.
                </small>
              </div>
            </div>
          )}
        </div>
      )}

      <div className="ops-ai-box stack">
        <div className="between flex-wrap gap-2">
          <div>
            <strong>
              <KeyRound className="inline w-4 h-4 mr-1" /> Receipt QR Scanner &amp; Cryptographic Verifier
            </strong>
            <div>
              <small className="muted">
                Cached trusted Ed25519 keys for this operation: <b>{cachedKeys.length}</b>{' '}
                {online ? '· Online & offline WebCrypto ready' : '· Offline mode active'}
              </small>
            </div>
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!online || busy}
            onClick={() => {
              setKeySyncStatus('Syncing trusted public keys…')
              void syncTrustedPublicKeysFromServer(scopeId)
                .then((keys) => {
                  setCachedKeys(keys)
                  setKeySyncStatus(`Synced ${keys.length} trusted key(s) into offline cache.`)
                })
                .catch((err) =>
                  setKeySyncStatus(
                    err instanceof Error ? err.message : 'Unable to reach /keys endpoint.',
                  ),
                )
            }}
          >
            <RefreshCw /> Sync trusted keys
          </Button>
        </div>

        {keySyncStatus && <small className="teal">{keySyncStatus}</small>}

        <div className="flex gap-2 flex-wrap">
          {!cameraActive ? (
            <Button type="button" size="sm" variant="outline" onClick={() => void startCameraScan()}>
              <Camera /> Scan QR with camera
            </Button>
          ) : (
            <Button type="button" size="sm" variant="destructive" onClick={stopCamera}>
              <CameraOff /> Stop camera
            </Button>
          )}

          <input
            ref={imgFileRef}
            type="file"
            accept="image/*"
            style={{ display: 'none' }}
            onChange={(e) => {
              void handleImageUpload(e.target.files?.[0])
              e.currentTarget.value = ''
            }}
          />
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => imgFileRef.current?.click()}
          >
            <ImageUp /> Upload QR image
          </Button>

          <input
            ref={jsonFileRef}
            type="file"
            accept=".json,application/json"
            style={{ display: 'none' }}
            onChange={(e) => {
              void handleJsonFileImport(e.target.files?.[0])
              e.currentTarget.value = ''
            }}
          />
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => jsonFileRef.current?.click()}
          >
            <FileJson /> Import receipt JSON
          </Button>
        </div>

        {cameraMsg && <small className="muted">{cameraMsg}</small>}

        {cameraActive && (
          <video
            ref={videoRef}
            muted
            playsInline
            className="rounded border border-slate-700 max-w-xs"
            aria-label="Live QR scanner camera feed"
          />
        )}

        <div className="stack-tight min-w-0">
          <label htmlFor="qr-payload-input" className="muted">
            <small>Or paste signed receipt JSON / QR payload / URI:</small>
          </label>
          <textarea
            id="qr-payload-input"
            rows={3}
            style={{ maxWidth: '100%' }}
            value={pasteInput}
            onChange={(e) => setPasteInput(e.target.value)}
            placeholder='{"v":1,"fmt":"resilinet-receipt-v1",...}'
          />
        </div>

        <div className="flex gap-2 flex-wrap">
          <Button
            type="button"
            size="sm"
            disabled={!pasteInput.trim() || busy}
            onClick={() => void handleDecodedText(pasteInput)}
          >
            <ShieldCheck /> {online ? 'Verify payload (Online / Local fallback)' : 'Verify offline with cached key'}
          </Button>
          {activePayload && (
            <>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void verifyBundleOffline(activePayload)}
              >
                <WifiOff /> Force offline WebCrypto check
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void runTamperTest(activePayload)}
              >
                <ShieldAlert /> Test tampered quantity (+1)
              </Button>
            </>
          )}
        </div>

        {banner && (
          <div
            role="status"
            className={`notice ${banner.valid ? 'teal' : banner.tamperedTest ? 'amber' : 'red'}`}
          >
            {banner.valid ? <CheckCircle2 /> : <ShieldAlert />}
            <div className="stack-tight">
              <strong>{banner.headline}</strong>
              {banner.details.map((line, i) => (
                <small key={i}>{line}</small>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
