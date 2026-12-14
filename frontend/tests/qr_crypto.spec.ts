import { webcrypto } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import QRCode from 'qrcode'
import { expect, test } from '@playwright/test'
import {
  cacheTrustedPublicKeys,
  canonicalReceiptSigningBytes,
  encodeReferenceReceiptQr,
  encodeSelfContainedReceiptQr,
  parseScannedReceiptInput,
  verifyReceiptOfflineWithTrustedKeys,
  type CanonicalReceiptPayload,
  type TrustedPublicKey,
} from '../src/lib/cryptoReceipt'

function b64uEncode(bytes: Uint8Array): string {
  return Buffer.from(bytes)
    .toString('base64')
    .replaceAll('+', '-')
    .replaceAll('/', '_')
    .replace(/=+$/, '')
}

test('cross-language Python Ed25519 signature verifies identically in offline browser WebCrypto', async ({
  page,
}) => {
  // Generate a real Python ReceiptPayload with IST offset + fractional microseconds, sign via Python Ed25519
  const pyExe = path.join(
    process.env.LOCALAPPDATA || '',
    'ResiliNet',
    'venv-integration',
    'Scripts',
    'python.exe',
  )
  const pyOut = execFileSync(
    pyExe,
    [
      '-c',
      `
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from backend.trust_ops import ReceiptLine, ReceiptPayload, _b64u_encode, sign_receipt_payload

priv = Ed25519PrivateKey.generate()
pub_b64 = _b64u_encode(priv.public_key().public_bytes_raw())
did = uuid4()
kid = uuid4()
u1, u2 = str(uuid4()), str(uuid4())
ist = timezone(timedelta(hours=5, minutes=30))
payload = ReceiptPayload(
    receipt_id=uuid4(),
    delivery_id=uuid4(),
    event_id=uuid4(),
    assignment_id=uuid4(),
    disaster_id=did,
    warehouse_ids=(u1, u2),
    custody_refs=(u1, u2),
    volunteer_id=uuid4(),
    issuer_id="resilinet-server",
    key_id=kid,
    items=(
        ReceiptLine(resource_id=u1, resource_name="Drinking Water — 5L", stock_id=u1, quantity=24, unit="piece"),
        ReceiptLine(resource_id=u2, resource_name="ORS Sachets", stock_id=u2, quantity=500, unit="g"),
    ),
    reported_at=datetime(2026, 12, 14, 15, 30, 0, tzinfo=ist),
    recorded_at=datetime(2026, 12, 14, 15, 30, 1, 123456, tzinfo=ist),
    issued_at=datetime(2026, 12, 14, 15, 30, 2, 500, tzinfo=ist),
)
_j, _b, _sha, sig = sign_receipt_payload(priv, payload, pub_b64)
print(json.dumps({
    "receipt": payload.model_dump(mode="json"),
    "signature_b64": sig,
    "public_key_b64": pub_b64,
    "disaster_id": str(did),
    "key_id": str(kid),
}))
`,
    ],
    { cwd: path.resolve(process.cwd(), '..'), encoding: 'utf-8' },
  )
  const vector = JSON.parse(pyOut) as {
    receipt: CanonicalReceiptPayload
    signature_b64: string
    public_key_b64: string
    disaster_id: string
    key_id: string
  }

  const trustedKey: TrustedPublicKey = {
    key_id: vector.key_id,
    disaster_id: vector.disaster_id,
    issuer_id: 'resilinet-server',
    issuer_type: 'server',
    algorithm: 'Ed25519',
    public_key_b64: vector.public_key_b64,
    status: 'active',
    activated_at: '2026-12-14T10:00:00Z',
    compromised: false,
  }

  // 1. Valid Python-signed receipt passes offline JS WebCrypto verification byte-for-byte
  const ok = await verifyReceiptOfflineWithTrustedKeys(
    vector.receipt,
    vector.signature_b64,
    trustedKey,
  )
  expect(ok.ok).toBe(true)
  expect(ok.cryptographic_valid).toBe(true)
  expect(ok.trusted_issuer).toBe(true)
  expect(ok.trust_status).toBe('valid_active')

  // 2. +1 Quantity tampering rejects cryptographically
  const tamperedQty = structuredClone(vector.receipt)
  tamperedQty.items[0].quantity += 1
  const badQty = await verifyReceiptOfflineWithTrustedKeys(
    tamperedQty,
    vector.signature_b64,
    trustedKey,
  )
  expect(badQty.ok).toBe(false)
  expect(badQty.cryptographic_valid).toBe(false)
  expect(badQty.trust_status).toBe('invalid_signature')

  // 3. Timestamp alteration (+1 microsecond / second) rejects
  const tamperedTs = structuredClone(vector.receipt)
  tamperedTs.issued_at = tamperedTs.issued_at.replace('15:30:02', '15:31:02')
  const badTs = await verifyReceiptOfflineWithTrustedKeys(
    tamperedTs,
    vector.signature_b64,
    trustedKey,
  )
  expect(badTs.ok).toBe(false)
  expect(badTs.trust_status).toBe('invalid_signature')

  // 4. Revoked key rejects even when Ed25519 math holds
  const revokedOutcome = await verifyReceiptOfflineWithTrustedKeys(
    vector.receipt,
    vector.signature_b64,
    { ...trustedKey, status: 'revoked', compromised: true },
  )
  expect(revokedOutcome.ok).toBe(false)
  expect(revokedOutcome.cryptographic_valid).toBe(true)
  expect(revokedOutcome.trusted_issuer).toBe(false)
  expect(revokedOutcome.trust_status).toBe('revoked_untrusted')

  // 5. Unknown key (not in trusted store) fails closed cleanly
  const unknownOutcome = await verifyReceiptOfflineWithTrustedKeys(
    vector.receipt,
    vector.signature_b64,
    null,
  )
  expect(unknownOutcome.ok).toBe(false)
  expect(unknownOutcome.trust_status).toBe('unknown_issuer')

  // 6. Real QR encoding -> PNG buffer -> Browser canvas + jsQR scan roundtrip in Citizen PWA offline tab!
  const encoded = encodeSelfContainedReceiptQr(vector.receipt, vector.signature_b64)
  expect(encoded.exceedsSafeQrDensity).toBe(false)
  const parsedA = parseScannedReceiptInput(encoded.payloadText)
  expect(parsedA.kind).toBe('self_contained')

  const refUri = encodeReferenceReceiptQr(vector.disaster_id, vector.receipt.receipt_id)
  const parsedB = parseScannedReceiptInput(refUri)
  expect(parsedB.kind).toBe('reference')

  const qrPng = await QRCode.toBuffer(encoded.payloadText, {
    errorCorrectionLevel: 'L',
    scale: 5,
    margin: 4,
    color: { dark: '#000000', light: '#ffffff' },
  })

  // Pre-seed browser IndexedDB trusted key registry inside Citizen PWA context, go offline, upload PNG QR, verify!
  await page.goto('/#citizen')
  await page.evaluate(async (k) => {
    await new Promise<void>((resolve, reject) => {
      const req = indexedDB.open('resilinet-trusted-keys', 1)
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains('keys')) {
          req.result.createObjectStore('keys', { keyPath: 'composite_id' })
        }
      }
      req.onsuccess = () => {
        const db = req.result
        const tx = db.transaction('keys', 'readwrite')
        tx.objectStore('keys').put({
          ...k,
          composite_id: `${k.disaster_id.toLowerCase()}::${k.key_id.toLowerCase()}`,
          cached_at: new Date().toISOString(),
        })
        tx.oncomplete = () => {
          db.close()
          resolve()
        }
        tx.onerror = () => reject(tx.error)
      }
      req.onerror = () => reject(req.error)
    })
  }, trustedKey)

  await page.context().setOffline(true)
  await page.getByRole('tab', { name: /Verify QR receipt/i }).click()
  await page.locator('input[type="file"][accept="image/*"]').setInputFiles({
    name: 'signed-receipt-qr.png',
    mimeType: 'image/png',
    buffer: qrPng,
  })
  await expect(page.getByText(/Offline Ed25519 signature VALID/)).toBeVisible()

  await page.getByRole('button', { name: 'Test tampered quantity (+1)' }).click()
  await expect(page.getByText(/Offline verification REJECTED.*invalid signature/i)).toBeVisible()
})

test('WebCrypto generated Ed25519 key also verifies via canonicalReceiptSigningBytes helper', async () => {
  const pair = (await webcrypto.subtle.generateKey('Ed25519', true, [
    'sign',
    'verify',
  ])) as CryptoKeyPair
  const pubRaw = new Uint8Array(await webcrypto.subtle.exportKey('raw', pair.publicKey))
  const disasterId = 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'
  const keyId = '11111111-2222-4333-8444-555555555555'
  const receipt: CanonicalReceiptPayload = {
    receipt_schema_version: 1,
    receipt_id: 'aaaaaaaa-1111-4222-8333-444444444444',
    delivery_id: 'bbbbbbbb-1111-4222-8333-444444444444',
    event_id: 'cccccccc-1111-4222-8333-444444444444',
    assignment_id: 'dddddddd-1111-4222-8333-444444444444',
    disaster_id: disasterId,
    warehouse_ids: ['eeeeeeee-1111-4222-8333-444444444444'],
    custody_refs: ['ffffffff-1111-4222-8333-444444444444'],
    volunteer_id: '12121212-1111-4222-8333-444444444444',
    attestation_type: 'server_attested',
    issuer_id: 'resilinet-server',
    key_id: keyId,
    items: [
      {
        resource_id: '34343434-1111-4222-8333-444444444444',
        resource_name: 'Water Jerrycan',
        stock_id: '56565656-1111-4222-8333-444444444444',
        quantity: 12,
        unit: 'piece',
      },
    ],
    reported_at: '2026-12-14T10:00:00Z',
    recorded_at: '2026-12-14T10:00:01Z',
    issued_at: '2026-12-14T10:00:02Z',
  }
  const msg = canonicalReceiptSigningBytes(receipt)
  const sig = new Uint8Array(await webcrypto.subtle.sign('Ed25519', pair.privateKey, msg))
  await cacheTrustedPublicKeys([
    {
      key_id: keyId,
      disaster_id: disasterId,
      issuer_id: 'resilinet-server',
      issuer_type: 'server',
      algorithm: 'Ed25519',
      public_key_b64: b64uEncode(pubRaw),
      status: 'active',
      activated_at: '2026-12-14T09:00:00Z',
      compromised: false,
    },
  ])
  const res = await verifyReceiptOfflineWithTrustedKeys(receipt, b64uEncode(sig))
  expect(res.ok).toBe(true)
})
