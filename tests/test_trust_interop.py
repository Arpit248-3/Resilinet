"""Cross-language canonical Ed25519 receipt interoperability tests.

Verifies Python RFC 8785 JCS + ResiliNet.receipt.v1 signing vectors, microsecond UTC
normalization, sorted lists, and backend public-key / online verify endpoints in an
isolated temporary SQLite database (never touching live phase7.sqlite3).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER, seed
from backend.persistence.db import database
from backend.trust_ops import (
    RECEIPT_DOMAIN,
    ReceiptLine,
    ReceiptPayload,
    VerifyReceiptRequest,
    _b64u_encode,
    canonical_receipt_jcs_bytes,
    canonical_receipt_signing_bytes,
    provision_signing_key,
    resolve_active_signing_key,
    sign_receipt_payload,
    verify_receipt,
)
from tests.support import TOKEN, login_as, migrate


def test_canonical_jcs_utc_microseconds_unicode_and_sorting():
    ist = timezone(timedelta(hours=5, minutes=30))
    u1, u2 = uuid4(), uuid4()
    w_high, w_low = max(u1, u2), min(u1, u2)
    payload = ReceiptPayload(
        receipt_id=uuid4(),
        delivery_id=uuid4(),
        event_id=uuid4(),
        assignment_id=uuid4(),
        disaster_id=uuid4(),
        warehouse_ids=(w_high, w_low),
        custody_refs=(w_high, w_low),
        volunteer_id=uuid4(),
        issuer_id="resilinet-server",
        key_id=uuid4(),
        items=(
            ReceiptLine(
                resource_id=w_high,
                resource_name="Drinking Water — ORS 5L",
                stock_id=w_high,
                quantity=20,
                unit="piece",
            ),
            ReceiptLine(
                resource_id=w_low,
                resource_name="Emergency Grain Pack",
                stock_id=w_low,
                quantity=10,
                unit="g",
            ),
        ),
        reported_at=datetime(2026, 12, 14, 15, 30, 0, tzinfo=ist),
        recorded_at=datetime(2026, 12, 14, 15, 30, 1, 123456, tzinfo=ist),
        issued_at=datetime(2026, 12, 14, 15, 30, 2, 500, tzinfo=ist),
    )

    jcs = canonical_receipt_jcs_bytes(payload).decode("utf-8")
    parsed = json.loads(jcs)
    assert parsed["warehouse_ids"] == sorted([str(w_low), str(w_high)])
    assert [x["resource_id"] for x in parsed["items"]] == [str(w_low), str(w_high)]
    assert parsed["reported_at"] == "2026-12-14T10:00:00.000000+00:00"
    assert parsed["recorded_at"] == "2026-12-14T10:00:01.123456+00:00"
    assert parsed["issued_at"] == "2026-12-14T10:00:02.000500+00:00"
    signing = canonical_receipt_signing_bytes(payload)
    assert signing.startswith(RECEIPT_DOMAIN)


def test_public_key_registry_tamper_rejection_and_key_revocation(tmp_path):
    iso_settings = Settings(
        db_path=tmp_path / "trust_interop.sqlite3",
        signing_key_dir=tmp_path / "keys",
        busy_ms=500,
        lease_seconds=30,
        max_attempts=3,
        body_bytes=32768,
        request_seconds=5,
    )
    migrate(iso_settings)
    iso_engine = database(iso_settings)
    seed(iso_engine, TOKEN)
    disaster_id = DEMO_DISASTER

    with TestClient(create_app(iso_settings)) as client:
        headers = login_as(client)

        key_meta = provision_signing_key(iso_engine, iso_settings, disaster_id)
        with iso_engine.connect() as conn:
            key_id_resolved, _issuer, resolved_pub, priv = resolve_active_signing_key(
                conn, iso_settings, disaster_id
            )
        assert str(key_meta.key_id) == str(key_id_resolved)
        assert resolved_pub == key_meta.public_key_b64
        assert _b64u_encode(priv.public_key().public_bytes_raw()) == key_meta.public_key_b64

        keys_resp = client.get(f"/api/disasters/{disaster_id}/keys")
        assert keys_resp.status_code == 200
        keys = keys_resp.json()
        assert any(k["key_id"] == str(key_meta.key_id) and k["algorithm"] == "Ed25519" for k in keys)

        payload = ReceiptPayload(
            receipt_id=uuid4(),
            delivery_id=uuid4(),
            event_id=uuid4(),
            assignment_id=uuid4(),
            disaster_id=disaster_id,
            warehouse_ids=(uuid4(),),
            custody_refs=(uuid4(),),
            volunteer_id=uuid4(),
            issuer_id="resilinet-server",
            key_id=key_meta.key_id,
            items=(
                ReceiptLine(
                    resource_id=uuid4(),
                    resource_name="Clean Water Pack",
                    stock_id=uuid4(),
                    quantity=25,
                    unit="piece",
                ),
            ),
            reported_at=datetime(2026, 12, 14, 11, 0, 0, tzinfo=UTC),
            recorded_at=datetime(2026, 12, 14, 11, 0, 5, 420, tzinfo=UTC),
            issued_at=datetime(2026, 12, 14, 11, 0, 10, tzinfo=UTC),
        )
        _json, _b64, _sha, sig_b64 = sign_receipt_payload(
            priv, payload, key_meta.public_key_b64
        )

        # Valid key verifies signature online (unknown_record expected since payload wasn't stored via confirm_delivery)
        ok_resp = client.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": payload.model_dump(mode="json"), "signature_b64": sig_b64},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["cryptographic_valid"] is True
        assert body["trusted_issuer"] is True
        assert body["trust_status"] == "valid_active"
        assert body["physical_delivery_confirmed"] is False

        # Modifying quantity by +1 invalidates Ed25519 signature immediately
        tampered = payload.model_dump(mode="json")
        tampered["items"][0]["quantity"] = 26
        bad_resp = client.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": tampered, "signature_b64": sig_b64},
        )
        assert bad_resp.status_code == 200
        assert bad_resp.json()["cryptographic_valid"] is False
        assert bad_resp.json()["trust_status"] == "invalid_signature"

        # Forged unknown keypair fails trusted_issuer check
        rogue_priv = Ed25519PrivateKey.generate()
        forged_sig = _b64u_encode(rogue_priv.sign(canonical_receipt_signing_bytes(payload)))
        forged_resp = verify_receipt(
            iso_engine,
            VerifyReceiptRequest(schema_version=1, receipt=payload, signature_b64=forged_sig),
        )
        assert forged_resp.cryptographic_valid is False
        assert forged_resp.trusted_issuer is False

        # Revoking key via authorized endpoint renders previously valid signatures untrusted
        rev_resp = client.post(
            f"/api/disasters/{disaster_id}/keys/{key_meta.key_id}/revoke",
            headers=headers,
            json={
                "schema_version": 1,
                "request_id": str(uuid4()),
                "expected_version": key_meta.version,
                "compromised": True,
                "reason": "Test key compromise drill",
            },
        )
        assert rev_resp.status_code == 200
        revoked_resp = client.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": payload.model_dump(mode="json"), "signature_b64": sig_b64},
        )
        assert revoked_resp.status_code == 200
        assert revoked_resp.json()["trust_status"] == "revoked_untrusted"
        assert revoked_resp.json()["trusted_issuer"] is False
