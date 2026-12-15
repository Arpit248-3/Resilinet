# Cryptographic Receipt QR Generation, Scanning, and Offline Verification

## Cryptographic & Canonical Specification

ResiliNet uses server-side Ed25519 digital signatures over RFC 8785 (JCS) canonical JSON (`backend/trust_ops.py` & `backend/canonical.py`), mirrored deterministically in browser TypeScript (`frontend/src/lib/cryptoReceipt.ts`):

- **Domain Separator:** UTF-8 bytes `"ResiliNet.receipt.v1\n"` (`RECEIPT_DOMAIN`).
- **Timestamp Canonicalization:** Every aware ISO-8601 timestamp (`reported_at`, `recorded_at`, `issued_at`) is normalized to UTC with exact 6-digit microseconds and `+00:00` suffix (`YYYY-MM-DDTHH:MM:SS.ffffff+00:00`) via `normalizePythonUtcTimestamp`, avoiding millisecond truncation from native JS `Date.toISOString()`.
- **Deterministic Ordering:** `warehouse_ids` and `custody_refs` are sorted lexicographically and deduplicated; `items` are sorted by `(resource_id, stock_id, unit)`; JSON object keys follow UTF-16 code-unit sorting (`rfc8785CanonicalJson`); `-0` normalizes to `0`.
- **Verification Primitive:** Native Web Crypto `crypto.subtle.verify('Ed25519', publicKey, signatureBytes, signingBytes)` over `ResiliNet.receipt.v1\n` + RFC 8785 JCS bytes (`decodeBase64UrlStrict` validates canonical no-padding base64url and fixed 32-byte key / 64-byte signature sizes).

## Supported QR & Portable Formats

1. **Format A — Self-Contained Offline Envelope (`resilinet-receipt-v1`)**:
   - JSON payload `{ v: 1, fmt: "resilinet-receipt-v1", receipt: CanonicalReceiptPayload, signature_b64: string }`.
   - Verifiable offline in both Coordinator Delivery Verification (`#verification`) and Citizen PWA (`#citizen` → `Verify QR receipt` tab) using locally cached public keys.
   - Automatically degrades to Format B + recommends downloading `.resilinet-receipt.json` if payload exceeds `2200` UTF-8 bytes.
2. **Format B — Compact Reference URI**:
   - `resilinet://receipt/<disaster_id>/<receipt_id>` (or `/api/disasters/{id}/receipts/{id}`).
   - Resolves live receipt payload online when signed in as authorized personnel; clearly warns offline verifiers to scan Format A or import `.resilinet-receipt.json`.
3. **Portable JSON Download (`receipt-<id>.resilinet-receipt.json`)**:
   - Full RFC 8785-ready signed envelope exported for physical sharing or offline audit.

## Security Model (No Untrusted Keys)

- Trusted Ed25519 public keys are fetched ONLY from `GET /api/disasters/{disaster_id}/keys` (`frontend/src/lib/cryptoReceipt.ts::syncTrustedPublicKeysFromServer`) and cached locally in IndexedDB store `resilinet-trusted-keys`.
- Embedded keys inside scanned QR strings are **never trusted as trust roots**. Every offline check resolves `(receipt.disaster_id, receipt.key_id)` strictly from local trusted storage:
  - Rejects unknown keys (`unknown_issuer`) when keys have never been synced.
  - Rejects revoked / compromised keys (`revoked_untrusted`), even if signature bytes are mathematically valid.
  - Enforces `trustedKey.issuer_id === receipt.issuer_id`.
  - Clearly distinguishes `valid_retired` keys (valid for historical archival receipts).

## Honest Trust Boundaries Revealed in UI

Every verification badge explicitly separates:
1. **Ed25519 Signature Math** (`Valid signature` vs `Invalid / tampered payload`)
2. **Issuer Key Status** (`Active trusted` vs `Retired` vs `Revoked` vs `Unknown local key`)
3. **Physical Handover** (Cryptographic verification confirms digital server record integrity **only** — physical aid handoff stays marked `Unconfirmed` unless independent physical delivery evidence is verified).
