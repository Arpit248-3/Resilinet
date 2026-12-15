// Genuine Ed25519 + RFC 8785 JCS delivery receipt verification and QR envelope codecs.
// Strictly compatible with backend/trust_ops.py (RECEIPT_DOMAIN = "ResiliNet.receipt.v1\n")
// and backend/canonical.py (UTC microseconds + sorted keys/UUID lists).

export const RECEIPT_DOMAIN = 'ResiliNet.receipt.v1\n'

export type ReceiptLinePayload = {
  resource_id: string
  resource_name: string
  stock_id: string
  quantity: number
  unit: 'piece' | 'mL' | 'g'
}

export type CanonicalReceiptPayload = {
  receipt_schema_version: 1
  receipt_id: string
  delivery_id: string
  event_id: string
  assignment_id: string
  disaster_id: string
  warehouse_ids: string[]
  custody_refs: string[]
  volunteer_id: string
  attestation_type: 'server_attested'
  issuer_id: string
  key_id: string
  items: ReceiptLinePayload[]
  reported_at: string
  recorded_at: string
  issued_at: string
  supersedes_delivery_id?: string | null
  supersedes_receipt_id?: string | null
}

export type SignedReceiptBundle = {
  receipt: CanonicalReceiptPayload
  signature_b64: string
  record_status?: string
  physical_delivery_evidence_status?: string
  physical_delivery_confirmed?: boolean
  key_status?: string
  warnings?: string[]
}

export type TrustedPublicKey = {
  key_id: string
  disaster_id: string
  issuer_id: string
  issuer_type: 'server' | 'coordinator' | 'volunteer'
  algorithm: 'Ed25519'
  public_key_b64: string
  status: 'active' | 'retired' | 'revoked'
  activated_at: string
  retired_at?: string | null
  revoked_at?: string | null
  compromised: boolean
  revocation_reason?: string | null
}

export type ScannedQrEnvelope =
  | {
      kind: 'self_contained'
      format: 'resilinet-receipt-v1'
      receipt: CanonicalReceiptPayload
      signature_b64: string
      rawJson: string
    }
  | {
      kind: 'reference'
      format: 'reference-url'
      disaster_id: string
      receipt_id: string
      rawUri: string
    }

export type OfflineVerificationOutcome = {
  ok: boolean
  cryptographic_valid: boolean
  trusted_issuer: boolean
  trust_status:
    | 'valid_active'
    | 'valid_retired'
    | 'revoked_untrusted'
    | 'unknown_issuer'
    | 'invalid_signature'
    | 'key_issuer_mismatch'
    | 'malformed_input'
    | 'unsupported_crypto'
  key_status: 'active' | 'retired' | 'revoked' | 'unknown'
  compromised: boolean
  payload_sha256: string
  key_id: string
  disaster_id: string
  receipt_id: string
  mode: 'offline_cached_key'
  physical_handoff_note: string
  warnings: string[]
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const ISO_DT_RE =
  /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|([+-])(\d{2}):(\d{2}))$/

const KEY_CACHE_DB = 'resilinet-trusted-keys'
const KEY_CACHE_STORE = 'keys'
const memoryKeyStore = new Map<string, TrustedPublicKey>()

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

export function normalizePythonUtcTimestamp(iso: string): string {
  const m = ISO_DT_RE.exec(iso.trim())
  if (!m) throw new Error('Invalid ISO-8601 aware timestamp: ' + iso)
  const [, y, mo, d, hh, mm, ss, frac = '', tz, tzSign, tzH, tzM] = m
  const baseMs = Date.UTC(Number(y), Number(mo) - 1, Number(d), Number(hh), Number(mm), Number(ss), 0)
  if (!Number.isFinite(baseMs)) throw new Error('Invalid calendar date: ' + iso)
  const offsetMinutes =
    tz === 'Z'
      ? 0
      : (tzSign === '+' ? 1 : -1) * (Number(tzH) * 60 + Number(tzM))
  const utc = new Date(baseMs - offsetMinutes * 60_000)
  const micros = (frac + '000000').slice(0, 6)
  return (
    `${utc.getUTCFullYear()}-${pad2(utc.getUTCMonth() + 1)}-${pad2(utc.getUTCDate())}` +
    `T${pad2(utc.getUTCHours())}:${pad2(utc.getUTCMinutes())}:${pad2(utc.getUTCSeconds())}` +
    `.${micros}+00:00`
  )
}

function cmpCodeUnit(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0
}

export function rfc8785CanonicalJson(value: unknown): string {
  if (value === null) return 'null'
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('Non-finite numeric value in canonical JSON')
    return Object.is(value, -0) ? '0' : JSON.stringify(value)
  }
  if (typeof value === 'string') return JSON.stringify(value)
  if (Array.isArray(value)) {
    return '[' + value.map((item) => rfc8785CanonicalJson(item)).join(',') + ']'
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>
    const keys = Object.keys(obj)
      .filter((k) => obj[k] !== undefined)
      .sort(cmpCodeUnit)
    return (
      '{' +
      keys.map((k) => JSON.stringify(k) + ':' + rfc8785CanonicalJson(obj[k])).join(',') +
      '}'
    )
  }
  throw new Error('Unsupported type in RFC 8785 serializer')
}

export function validateReceiptPayload(raw: unknown): CanonicalReceiptPayload {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('Receipt payload must be a JSON object')
  }
  const r = raw as Record<string, unknown>
  if (r.receipt_schema_version !== 1) throw new Error('Unsupported receipt schema version')
  if (r.attestation_type !== 'server_attested') throw new Error('Unsupported attestation_type')

  for (const field of [
    'receipt_id',
    'delivery_id',
    'event_id',
    'assignment_id',
    'disaster_id',
    'volunteer_id',
    'key_id',
  ]) {
    if (typeof r[field] !== 'string' || !UUID_RE.test(r[field] as string)) {
      throw new Error(`Invalid UUID in receipt.${field}`)
    }
  }
  for (const optUuid of ['supersedes_delivery_id', 'supersedes_receipt_id']) {
    const v = r[optUuid]
    if (v !== undefined && v !== null && (typeof v !== 'string' || !UUID_RE.test(v))) {
      throw new Error(`Invalid UUID in receipt.${optUuid}`)
    }
  }
  if (typeof r.issuer_id !== 'string' || r.issuer_id.length < 1 || r.issuer_id.length > 120) {
    throw new Error('Invalid receipt.issuer_id')
  }

  for (const listField of ['warehouse_ids', 'custody_refs']) {
    const arr = r[listField]
    if (!Array.isArray(arr) || arr.length === 0) {
      throw new Error(`receipt.${listField} must be a non-empty UUID list`)
    }
    for (const u of arr) {
      if (typeof u !== 'string' || !UUID_RE.test(u)) {
        throw new Error(`Invalid UUID inside receipt.${listField}`)
      }
    }
  }

  if (!Array.isArray(r.items) || r.items.length === 0) {
    throw new Error('receipt.items must contain at least one item')
  }
  const items: ReceiptLinePayload[] = r.items.map((item) => {
    if (!item || typeof item !== 'object') throw new Error('Invalid receipt item')
    const line = item as Record<string, unknown>
    if (typeof line.resource_id !== 'string' || !UUID_RE.test(line.resource_id)) {
      throw new Error('Invalid item.resource_id')
    }
    if (typeof line.stock_id !== 'string' || !UUID_RE.test(line.stock_id)) {
      throw new Error('Invalid item.stock_id')
    }
    if (typeof line.resource_name !== 'string' || !line.resource_name) {
      throw new Error('Invalid item.resource_name')
    }
    if (
      typeof line.quantity !== 'number' ||
      !Number.isInteger(line.quantity) ||
      line.quantity <= 0 ||
      line.quantity > 1_000_000_000
    ) {
      throw new Error('Invalid item.quantity (must be positive integer)')
    }
    if (line.unit !== 'piece' && line.unit !== 'mL' && line.unit !== 'g') {
      throw new Error('Invalid item.unit')
    }
    return {
      resource_id: line.resource_id.toLowerCase(),
      resource_name: line.resource_name,
      stock_id: line.stock_id.toLowerCase(),
      quantity: line.quantity,
      unit: line.unit,
    }
  })

  return {
    receipt_schema_version: 1,
    receipt_id: (r.receipt_id as string).toLowerCase(),
    delivery_id: (r.delivery_id as string).toLowerCase(),
    event_id: (r.event_id as string).toLowerCase(),
    assignment_id: (r.assignment_id as string).toLowerCase(),
    disaster_id: (r.disaster_id as string).toLowerCase(),
    warehouse_ids: Array.from(
      new Set((r.warehouse_ids as string[]).map((u) => u.toLowerCase())),
    ).sort(cmpCodeUnit),
    custody_refs: Array.from(
      new Set((r.custody_refs as string[]).map((u) => u.toLowerCase())),
    ).sort(cmpCodeUnit),
    volunteer_id: (r.volunteer_id as string).toLowerCase(),
    attestation_type: 'server_attested',
    issuer_id: r.issuer_id,
    key_id: (r.key_id as string).toLowerCase(),
    items: items.sort(
      (a, b) =>
        cmpCodeUnit(a.resource_id, b.resource_id) ||
        cmpCodeUnit(a.stock_id, b.stock_id) ||
        cmpCodeUnit(a.unit, b.unit),
    ),
    reported_at: normalizePythonUtcTimestamp(String(r.reported_at)),
    recorded_at: normalizePythonUtcTimestamp(String(r.recorded_at)),
    issued_at: normalizePythonUtcTimestamp(String(r.issued_at)),
    supersedes_delivery_id: r.supersedes_delivery_id
      ? String(r.supersedes_delivery_id).toLowerCase()
      : null,
    supersedes_receipt_id: r.supersedes_receipt_id
      ? String(r.supersedes_receipt_id).toLowerCase()
      : null,
  }
}

export function canonicalReceiptJcsBytes(receipt: CanonicalReceiptPayload): Uint8Array {
  const normalized = validateReceiptPayload(receipt)
  return new TextEncoder().encode(rfc8785CanonicalJson(normalized))
}

export function canonicalReceiptSigningBytes(receipt: CanonicalReceiptPayload): Uint8Array {
  const normalized = validateReceiptPayload(receipt)
  return new TextEncoder().encode(RECEIPT_DOMAIN + rfc8785CanonicalJson(normalized))
}

export function decodeBase64UrlStrict(value: string, expectedLength?: number): Uint8Array {
  const trimmed = value.trim()
  if (!/^[A-Za-z0-9_-]+={0,2}$/.test(trimmed)) {
    throw new Error('Invalid base64url characters')
  }
  const normalizedNoPad = trimmed.replace(/=+$/, '')
  const padded = normalizedNoPad.replaceAll('-', '+').replaceAll('_', '/')
  const rem = padded.length % 4
  const b64 = rem === 0 ? padded : padded + '='.repeat(4 - rem)
  const binary = atob(b64)
  const bytes = Uint8Array.from(binary, (ch) => ch.charCodeAt(0))
  let check = btoa(String.fromCharCode(...bytes))
    .replaceAll('+', '-')
    .replaceAll('/', '_')
    .replace(/=+$/, '')
  if (check !== normalizedNoPad) {
    throw new Error('Non-canonical base64url encoding')
  }
  if (expectedLength !== undefined && bytes.length !== expectedLength) {
    throw new Error(`Expected ${expectedLength} bytes, got ${bytes.length}`)
  }
  return bytes
}

export async function sha256Hex(bytes: Uint8Array): Promise<string> {
  const digestInput = new Uint8Array(bytes.byteLength)
  digestInput.set(bytes)
  const digest = await crypto.subtle.digest('SHA-256', digestInput)
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

function keyCompositeId(disasterId: string, keyId: string): string {
  return `${disasterId.toLowerCase()}::${keyId.toLowerCase()}`
}

function openKeyDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(KEY_CACHE_DB, 1)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(KEY_CACHE_STORE)) {
        db.createObjectStore(KEY_CACHE_STORE, { keyPath: 'composite_id' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function cacheTrustedPublicKeys(keys: TrustedPublicKey[]): Promise<void> {
  for (const k of keys) {
    if (k.algorithm !== 'Ed25519') continue
    const normalized: TrustedPublicKey = {
      ...k,
      disaster_id: k.disaster_id.toLowerCase(),
      key_id: k.key_id.toLowerCase(),
    }
    memoryKeyStore.set(keyCompositeId(normalized.disaster_id, normalized.key_id), normalized)
  }
  if (typeof indexedDB === 'undefined') return
  try {
    const db = await openKeyDb()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(KEY_CACHE_STORE, 'readwrite')
      const store = tx.objectStore(KEY_CACHE_STORE)
      for (const k of keys) {
        if (k.algorithm !== 'Ed25519') continue
        const composite_id = keyCompositeId(k.disaster_id, k.key_id)
        store.put({
          ...k,
          disaster_id: k.disaster_id.toLowerCase(),
          key_id: k.key_id.toLowerCase(),
          composite_id,
          cached_at: new Date().toISOString(),
        })
      }
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // Memory cache remains populated if IndexedDB is restricted.
  }
}

export async function getCachedTrustedPublicKey(
  disasterId: string,
  keyId: string,
): Promise<TrustedPublicKey | null> {
  const comp = keyCompositeId(disasterId, keyId)
  const mem = memoryKeyStore.get(comp)
  if (mem) return mem
  if (typeof indexedDB === 'undefined') return null
  try {
    const db = await openKeyDb()
    const row = await new Promise<TrustedPublicKey | undefined>((resolve, reject) => {
      const tx = db.transaction(KEY_CACHE_STORE, 'readonly')
      const req = tx.objectStore(KEY_CACHE_STORE).get(comp)
      req.onsuccess = () => resolve(req.result as TrustedPublicKey | undefined)
      req.onerror = () => reject(req.error)
    })
    db.close()
    if (row) memoryKeyStore.set(comp, row)
    return row ?? null
  } catch {
    return null
  }
}

export async function listCachedTrustedKeys(disasterId?: string): Promise<TrustedPublicKey[]> {
  if (typeof indexedDB === 'undefined') {
    const all = Array.from(memoryKeyStore.values())
    return disasterId ? all.filter((k) => k.disaster_id === disasterId.toLowerCase()) : all
  }
  try {
    const db = await openKeyDb()
    const rows = await new Promise<TrustedPublicKey[]>((resolve, reject) => {
      const tx = db.transaction(KEY_CACHE_STORE, 'readonly')
      const req = tx.objectStore(KEY_CACHE_STORE).getAll()
      req.onsuccess = () => resolve((req.result as TrustedPublicKey[]) || [])
      req.onerror = () => reject(req.error)
    })
    db.close()
    for (const k of rows) memoryKeyStore.set(keyCompositeId(k.disaster_id, k.key_id), k)
    return disasterId ? rows.filter((k) => k.disaster_id === disasterId.toLowerCase()) : rows
  } catch {
    const all = Array.from(memoryKeyStore.values())
    return disasterId ? all.filter((k) => k.disaster_id === disasterId.toLowerCase()) : all
  }
}

export async function syncTrustedPublicKeysFromServer(
  disasterId: string,
): Promise<TrustedPublicKey[]> {
  const res = await fetch(`/api/disasters/${encodeURIComponent(disasterId)}/keys`)
  if (!res.ok) throw new Error(`Failed to fetch trusted keys (HTTP ${res.status})`)
  const keys = (await res.json()) as TrustedPublicKey[]
  await cacheTrustedPublicKeys(keys)
  return keys
}

export function encodeSelfContainedReceiptQr(
  receipt: CanonicalReceiptPayload,
  signature_b64: string,
): { payloadText: string; exceedsSafeQrDensity: boolean } {
  const normalized = validateReceiptPayload(receipt)
  decodeBase64UrlStrict(signature_b64, 64)
  const payloadText = JSON.stringify({
    v: 1,
    fmt: 'resilinet-receipt-v1',
    receipt: normalized,
    signature_b64: signature_b64.replace(/=+$/, ''),
  })
  return {
    payloadText,
    exceedsSafeQrDensity: new TextEncoder().encode(payloadText).length > 2200,
  }
}

export function encodeReferenceReceiptQr(disasterId: string, receiptId: string): string {
  if (!UUID_RE.test(disasterId) || !UUID_RE.test(receiptId)) {
    throw new Error('Invalid UUID for reference QR')
  }
  return `resilinet://receipt/${disasterId.toLowerCase()}/${receiptId.toLowerCase()}`
}

export function parseScannedReceiptInput(rawText: string): ScannedQrEnvelope {
  const text = rawText.trim()
  if (!text) throw new Error('Empty receipt / QR input')

  const refMatch =
    /^resilinet:\/\/receipt\/([0-9a-f-]{36})\/([0-9a-f-]{36})$/i.exec(text) ||
    /\/api\/disasters\/([0-9a-f-]{36})\/receipts\/([0-9a-f-]{36})$/i.exec(text)
  if (refMatch) {
    return {
      kind: 'reference',
      format: 'reference-url',
      disaster_id: refMatch[1].toLowerCase(),
      receipt_id: refMatch[2].toLowerCase(),
      rawUri: text,
    }
  }

  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    throw new Error('Scanned input is neither a ResiliNet receipt URI nor valid signed JSON')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Receipt JSON must be an object')
  }
  const obj = parsed as Record<string, unknown>
  if (obj.fmt !== undefined && obj.fmt !== 'resilinet-receipt-v1') {
    throw new Error('Unsupported ResiliNet QR format: ' + String(obj.fmt))
  }
  if (!obj.receipt || typeof obj.signature_b64 !== 'string') {
    throw new Error('Missing receipt object or Ed25519 signature_b64')
  }
  decodeBase64UrlStrict(obj.signature_b64, 64)
  const receipt = validateReceiptPayload(obj.receipt)
  return {
    kind: 'self_contained',
    format: 'resilinet-receipt-v1',
    receipt,
    signature_b64: obj.signature_b64.trim().replace(/=+$/, ''),
    rawJson: text,
  }
}

export async function verifyReceiptOfflineWithTrustedKeys(
  receiptInput: CanonicalReceiptPayload,
  signatureB64: string,
  overrideKeyLookup?: TrustedPublicKey | null,
): Promise<OfflineVerificationOutcome> {
  const physicalNote =
    'Cryptographic Ed25519 verification proves server receipt integrity only; physical handoff requires independent delivery evidence.'
  let receipt: CanonicalReceiptPayload
  let sigBytes: Uint8Array
  let jcsBytes: Uint8Array
  let signingBytes: Uint8Array
  let payloadSha256 = ''

  try {
    receipt = validateReceiptPayload(receiptInput)
    sigBytes = decodeBase64UrlStrict(signatureB64, 64)
    jcsBytes = canonicalReceiptJcsBytes(receipt)
    signingBytes = canonicalReceiptSigningBytes(receipt)
    payloadSha256 = await sha256Hex(jcsBytes)
  } catch (err) {
    return {
      ok: false,
      cryptographic_valid: false,
      trusted_issuer: false,
      trust_status: 'malformed_input',
      key_status: 'unknown',
      compromised: false,
      payload_sha256: '',
      key_id: String((receiptInput as { key_id?: string })?.key_id ?? ''),
      disaster_id: String((receiptInput as { disaster_id?: string })?.disaster_id ?? ''),
      receipt_id: String((receiptInput as { receipt_id?: string })?.receipt_id ?? ''),
      mode: 'offline_cached_key',
      physical_handoff_note: physicalNote,
      warnings: [err instanceof Error ? err.message : 'Malformed receipt payload', physicalNote],
    }
  }

  // Never trust an embedded public key in a scanned payload — resolve exclusively from trusted store.
  const trusted =
    overrideKeyLookup !== undefined
      ? overrideKeyLookup
      : await getCachedTrustedPublicKey(receipt.disaster_id, receipt.key_id)

  if (!trusted) {
    return {
      ok: false,
      cryptographic_valid: false,
      trusted_issuer: false,
      trust_status: 'unknown_issuer',
      key_status: 'unknown',
      compromised: false,
      payload_sha256: payloadSha256,
      key_id: receipt.key_id,
      disaster_id: receipt.disaster_id,
      receipt_id: receipt.receipt_id,
      mode: 'offline_cached_key',
      physical_handoff_note: physicalNote,
      warnings: [
        'Issuer key is not cached on this device. Connect to sync trusted disaster public keys.',
        physicalNote,
      ],
    }
  }

  if (trusted.algorithm !== 'Ed25519') {
    return {
      ok: false,
      cryptographic_valid: false,
      trusted_issuer: false,
      trust_status: 'malformed_input',
      key_status: trusted.status,
      compromised: trusted.compromised,
      payload_sha256: payloadSha256,
      key_id: receipt.key_id,
      disaster_id: receipt.disaster_id,
      receipt_id: receipt.receipt_id,
      mode: 'offline_cached_key',
      physical_handoff_note: physicalNote,
      warnings: ['Unsupported trusted key algorithm: ' + String(trusted.algorithm), physicalNote],
    }
  }

  let cryptoValid = false
  try {
    const pubRaw = decodeBase64UrlStrict(trusted.public_key_b64, 32)
    const pubCopy = new Uint8Array(pubRaw.byteLength)
    pubCopy.set(pubRaw)
    const sigCopy = new Uint8Array(sigBytes.byteLength)
    sigCopy.set(sigBytes)
    const msgCopy = new Uint8Array(signingBytes.byteLength)
    msgCopy.set(signingBytes)
    const key = await crypto.subtle.importKey('raw', pubCopy, 'Ed25519', false, ['verify'])
    cryptoValid = await crypto.subtle.verify('Ed25519', key, sigCopy, msgCopy)
  } catch {
    return {
      ok: false,
      cryptographic_valid: false,
      trusted_issuer: false,
      trust_status: 'unsupported_crypto',
      key_status: trusted.status,
      compromised: trusted.compromised,
      payload_sha256: payloadSha256,
      key_id: receipt.key_id,
      disaster_id: receipt.disaster_id,
      receipt_id: receipt.receipt_id,
      mode: 'offline_cached_key',
      physical_handoff_note: physicalNote,
      warnings: ['Browser Web Crypto Ed25519 verification is unavailable.', physicalNote],
    }
  }

  const warnings: string[] = []
  let trustStatus: OfflineVerificationOutcome['trust_status'] = 'valid_active'
  let trustedIssuer = true

  if (!cryptoValid) {
    trustStatus = 'invalid_signature'
    trustedIssuer = false
    warnings.push('Ed25519 signature verification FAILED — receipt payload may be altered.')
  } else if (trusted.issuer_id !== receipt.issuer_id) {
    trustStatus = 'key_issuer_mismatch'
    trustedIssuer = false
    warnings.push('Receipt issuer_id does not match the cached trusted key owner.')
  } else if (trusted.status === 'revoked' || trusted.compromised) {
    trustStatus = 'revoked_untrusted'
    trustedIssuer = false
    warnings.push(
      'Signing key is REVOKED' +
        (trusted.compromised ? ' (compromised)' : '') +
        ' in cached trust store; signature is untrusted.',
    )
  } else if (trusted.status === 'retired') {
    trustStatus = 'valid_retired'
    trustedIssuer = true
    warnings.push('Valid signature under retired historical key (still trusted for prior receipts).')
  }
  warnings.push(physicalNote)

  return {
    ok: cryptoValid && trustedIssuer,
    cryptographic_valid: cryptoValid,
    trusted_issuer: trustedIssuer,
    trust_status: trustStatus,
    key_status: trusted.status,
    compromised: Boolean(trusted.compromised),
    payload_sha256: payloadSha256,
    key_id: receipt.key_id,
    disaster_id: receipt.disaster_id,
    receipt_id: receipt.receipt_id,
    mode: 'offline_cached_key',
    physical_handoff_note: physicalNote,
    warnings,
  }
}
