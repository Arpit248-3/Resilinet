import type { Delivery, SigningKey } from './contracts'

function decode(value: string) {
  const bytes = Uint8Array.from(atob(value.replaceAll('-', '+').replaceAll('_', '/')), (c) =>
    c.charCodeAt(0),
  )
  if (
    btoa(String.fromCharCode(...bytes))
      .replaceAll('+', '-')
      .replaceAll('/', '_')
      .replace(/=+$/, '') !== value
  )
    throw Error('Noncanonical signature')
  return bytes
}
export async function verifyStatement(d: Delivery, key: SigningKey) {
  if (key.id !== d.key_id || key.issuer_id !== d.issuer_id || key.revoked_at !== null) return false
  // Fixed lexicographic order at both levels, matching contracts/events.py.
  const data = {
    event_id: d.id,
    issuer_id: d.issuer_id,
    kind: 'delivery.recorded',
    observed_at: d.observed_at,
    payload: { key_id: d.key_id, reservation_id: d.reservation_id },
    schema_version: 1,
  }
  const message = new TextEncoder().encode('ResiliNet.delivery.v1\n' + JSON.stringify(data))
  const publicKey = await crypto.subtle.importKey('raw', decode(key.public_key), 'Ed25519', false, [
    'verify',
  ])
  return crypto.subtle.verify('Ed25519', publicKey, decode(d.signature), message)
}
