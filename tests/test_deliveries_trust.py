"""Mandatory Stage 8 tests: delivery lifecycle, persistent Ed25519 keys, RFC 8785 signing worker, verification, and corrections."""

import base64
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import update

from backend.config import Settings
from backend.integrations import arpit_probes
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.persistence import v1, v2, v3, v6, v8
from backend.persistence.db import TABLES, database, now, stamp, write
from backend.receipt_worker import (
    claim_receipt_job,
    complete_receipt_job,
    process_one_receipt,
    sign_claimed_receipt,
)
from backend.security import create_identity, hasher
from backend.trust_ops import (
    RECEIPT_DOMAIN,
    SigningKeyUnavailableError,
    provision_signing_key,
    resolve_active_signing_key,
)
from tests.support import PATH, change, group_path, login_as, rows

BASE = f"/api/disasters/{SCOPE}"


def uid():
    return str(uuid4())


@pytest.fixture
def trust_env(client, engine, settings, tmp_path):
    """Provision scoped users, warehouse/stock, keypair, and incident ready for delivery/trust tests."""
    key_dir = tmp_path / "keys"
    cfg = settings.model_copy(update={"signing_key_dir": key_dir, "max_attempts": 5})
    zone, wh, res_w, res_m, stk_w, stk_m, inc, other_scope = (uid() for _ in range(8))
    pw = secrets.token_hex(16)
    enc = hasher.hash(pw)
    ids = {}
    auth = {}
    at = stamp(now())

    with write(engine) as s:
        s.execute(
            v1.disasters.insert().values(
                disaster_id=other_scope, name="OtherOp", status="active", updated_at=at
            )
        )
        for name, role, inv in [
            ("coord", "coordinator", 1),
            ("coord2", "coordinator", 1),
            ("vol_a", "volunteer", 0),
            ("vol_b", "volunteer", 0),
            ("citizen", "citizen", 0),
            ("admin", "administrator", 0),
        ]:
            u = uid()
            ids[name] = u
            create_identity(s, u, name, enc)
            s.execute(
                v1.memberships.insert().values(
                    disaster_id=SCOPE, user_id=u, role="reporter", status="active"
                )
            )
            s.execute(
                v3.grants.insert().values(
                    disaster_id=SCOPE, user_id=u, role=role, inventory_write=inv
                )
            )
        s.execute(
            v1.memberships.insert().values(
                disaster_id=other_scope, user_id=ids["vol_a"], role="reporter", status="active"
            )
        )
        s.execute(
            v3.grants.insert().values(
                disaster_id=other_scope, user_id=ids["vol_a"], role="volunteer", inventory_write=0
            )
        )
        s.execute(
            v2.zones.insert().values(disaster_id=SCOPE, zone_id=zone, name="Z", geometry_json="{}")
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh, zone_id=zone, name="Depot"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res_w, name="Water", unit="piece"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res_m, name="FirstAid", unit="piece"
            )
        )
        s.execute(
            v2.inventory.insert().values(
                disaster_id=SCOPE,
                stock_id=stk_w,
                warehouse_id=wh,
                resource_id=res_w,
                on_hand=100,
                reserved=0,
                updated_at=at,
            )
        )
        s.execute(
            v2.inventory.insert().values(
                disaster_id=SCOPE,
                stock_id=stk_m,
                warehouse_id=wh,
                resource_id=res_m,
                on_hand=50,
                reserved=0,
                updated_at=at,
            )
        )

    for name in ids:
        auth[name] = login_as(client, name, pw)

    # Seed incident with needs (40 Water + 10 FirstAid) -> reserve 40 Water -> pickup 40 Water -> in_transit!
    ev_sos = uid()
    assert (
        client.post(
            PATH,
            json={
                "schema_version": 1,
                "event_id": ev_sos,
                "text": "Need water & medical",
                "captured_at": at,
            },
        ).status_code
        == 202
    )
    assert (
        client.put(group_path({"event_id": ev_sos}), json=change(inc, create=True)).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/incidents/{inc}/state",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 2,
                "state": "response_pending",
                "reason": "assessment",
                "needs": [
                    {"resource_id": res_w, "quantity": 40, "unit": "piece"},
                    {"resource_id": res_m, "quantity": 10, "unit": "piece"},
                ],
            },
        ).status_code
        == 200
    )
    r_res = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc,
            "volunteer_id": ids["vol_a"],
            "items": [{"warehouse_id": wh, "resource_id": res_w, "quantity": 40, "unit": "piece"}],
        },
        headers=auth["coord"],
    )
    assert r_res.status_code == 200
    aid = r_res.json()["assignment_ids"][0]
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/pickup",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=auth["vol_a"],
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/dispatch",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 2},
            headers=auth["vol_a"],
        ).status_code
        == 200
    )

    # Explicitly provision persistent Ed25519 keypair outside DB/Git.
    key_info = provision_signing_key(
        engine, cfg, SCOPE, actor_id=ids["coord"], issuer_id="resilinet-server", reason="test_setup"
    )
    return dict(
        cfg=cfg,
        key_dir=key_dir,
        key_id=str(key_info.key_id),
        zone=zone,
        wh=wh,
        res_w=res_w,
        res_m=res_m,
        stk_w=stk_w,
        stk_m=stk_m,
        inc=inc,
        aid=aid,
        other_scope=other_scope,
        pw=pw,
        ids=ids,
        auth=auth,
    )


def _create_second_reserved_assignment(client, te):
    r2 = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": te["inc"],
            "volunteer_id": te["ids"]["vol_a"],
            "items": [
                {
                    "warehouse_id": te["wh"],
                    "resource_id": te["res_m"],
                    "quantity": 10,
                    "unit": "piece",
                }
            ],
        },
        headers=te["auth"]["coord"],
    )
    assert r2.status_code == 200
    return r2.json()["assignment_ids"][0]


def test_delivery_authorization_partials_concurrency_and_idempotency(client, engine, trust_env):
    te = trust_env
    aid = te["aid"]
    res_w = te["res_w"]
    at = stamp(now())

    with TestClient(create_app(te["cfg"], arpit_probes())) as api:
        assert api.get("/api/health").json()["signing"] == "ready"
        # Only the main operation has keys. Global coverage is therefore incomplete.
        assert api.get("/api/health/dependencies").json()["signing"] == "degraded"

        # 1. Wrong volunteer / citizen / wrong disaster / without pickup -> rejected!
        d_req = {
            "schema_version": 1,
            "event_id": uid(),
            "assignment_id": aid,
            "expected_version": 3,
            "captured_at": at,
            "items": [{"resource_id": res_w, "quantity": 15, "unit": "piece"}],
        }
        assert (
            api.post(f"{BASE}/deliveries", json=d_req, headers=te["auth"]["vol_b"]).status_code
            == 404
        )
        assert (
            api.post(f"{BASE}/deliveries", json=d_req, headers=te["auth"]["citizen"]).status_code
            == 403
        )
        assert (
            api.post(
                f"/api/disasters/{te['other_scope']}/deliveries",
                json=d_req,
                headers=te["auth"]["vol_a"],
            ).status_code
            == 404
        )
        unpicked_aid = _create_second_reserved_assignment(api, te)
        assert (
            api.post(
                f"{BASE}/deliveries",
                json={
                    **d_req,
                    "event_id": uid(),
                    "assignment_id": unpicked_aid,
                    "expected_version": 1,
                    "items": [{"resource_id": te["res_m"], "quantity": 5, "unit": "piece"}],
                },
                headers=te["auth"]["vol_a"],
            ).status_code
            == 409
        )

        # 2. Excess delivery (> 40 in transit) rejected cleanly!
        assert (
            api.post(
                f"{BASE}/deliveries",
                json={**d_req, "items": [{"resource_id": res_w, "quantity": 45, "unit": "piece"}]},
                headers=te["auth"]["vol_a"],
            ).status_code
            == 409
        )

        # 3. Valid partial delivery 15 -> leaves 25 in_transit; warehouse on_hand stays 60 (no duplicate deduction)!
        c1 = api.post(f"{BASE}/deliveries", json=d_req, headers=te["auth"]["vol_a"])
        assert c1.status_code == 200, c1.text
        b1 = c1.json()
        assert b1["status"] == "accepted" and b1["signature_status"] == "signature_pending"
        assert b1["physical_delivery_confirmed"] is False
        assert b1["assignment_lifecycle_status"] == "partially_delivered"
        assert b1["assignment_version"] == 4
        assert (
            api.get(f"{BASE}/inventory/{te['stk_w']}", headers=te["auth"]["coord"]).json()[
                "on_hand"
            ]
            == 60
        )

        # Conflicting event_id payload rejected without mutating original; exact replay & lost-ack retry return duplicate!
        assert (
            api.post(
                f"{BASE}/deliveries",
                json={**d_req, "items": [{"resource_id": res_w, "quantity": 10, "unit": "piece"}]},
                headers=te["auth"]["vol_a"],
            ).status_code
            == 409
        )
        # Lost-ack retry still passes old expected_version=3 + same event_id!
        dup1 = api.post(f"{BASE}/deliveries", json=d_req, headers=te["auth"]["vol_a"])
        assert dup1.status_code == 200 and dup1.json()["status"] == "duplicate"
        assert dup1.json()["delivery_id"] == b1["delivery_id"]

        # 4. Second partial delivery of 10 (total delivered=25, remaining in_transit=15)!
        d2_req = {
            "schema_version": 1,
            "event_id": uid(),
            "assignment_id": aid,
            "expected_version": 4,
            "captured_at": at,
            "items": [{"resource_id": res_w, "quantity": 10, "unit": "piece"}],
        }
        c2 = api.post(f"{BASE}/deliveries", json=d2_req, headers=te["auth"]["vol_a"])
        assert c2.status_code == 200 and c2.json()["assignment_version"] == 5

        # 5. Concurrent delivery race: two threads try delivering 10 each when only 15 remains -> only 1 succeeds!
        barrier = Barrier(2)

        def race(ev_id):
            barrier.wait(timeout=5)
            return api.post(
                f"{BASE}/deliveries",
                json={
                    "schema_version": 1,
                    "event_id": ev_id,
                    "assignment_id": aid,
                    "expected_version": 5,
                    "captured_at": at,
                    "items": [{"resource_id": res_w, "quantity": 10, "unit": "piece"}],
                },
                headers=te["auth"]["vol_a"],
            )

        with ThreadPoolExecutor(2) as pool:
            res_race = list(pool.map(race, [uid(), uid()]))
        assert sorted(r.status_code for r in res_race) == [200, 409]
        # Remaining custody must stay positive (5 in transit), warehouse on_hand still 60!
        cust = api.get(f"{BASE}/assignments/{aid}", headers=te["auth"]["coord"]).json()["items"][0]
        assert cust["delivered_qty"] == 35 and cust["in_transit_qty"] == 5
        assert (
            api.get(f"{BASE}/inventory/{te['stk_w']}", headers=te["auth"]["coord"]).json()[
                "on_hand"
            ]
            == 60
        )
        assert (
            len(rows(engine, v2.deliveries)) == 3
            and len(rows(engine, v8.receipt_signing_jobs)) == 3
        )
        # Warehouse on_hand delta on deliver_custody entries must all be zero!
        deliv_ledgers = [r for r in rows(engine, v6.stock_ledger) if r.kind == "deliver_custody"]
        assert len(deliv_ledgers) == 3 and all(r.delta_on_hand == 0 for r in deliv_ledgers)


def test_offline_expired_auth_reassignment_and_observation_confirmation(client, engine, trust_env):
    te = trust_env
    aid = te["aid"]
    at = stamp(now())

    # 1. Offline sync with expired session preserves queue & returns authentication_required!
    with write(engine) as s:
        s.execute(
            update(v3.sessions)
            .filter_by(user_id=te["ids"]["vol_a"])
            .values(expires_at=stamp(now() - timedelta(minutes=2)))
        )
    obs_event = {
        "schema_version": 1,
        "event_id": uid(),
        "assignment_id": aid,
        "expected_version": 3,
        "event_type": "delivery",
        "captured_at": at,
        "location": {
            "latitude": 12.9,
            "longitude": 77.5,
            "landmark": "Sensitive Camp Alpha Phone 9999",
        },
        "evidence_kind": "recipient_ack",
        "evidence_ref": "ACK-01",
        "items": [{"resource_id": te["res_w"], "quantity": 10, "unit": "piece"}],
    }
    sync_unauth = client.post(
        "/api/sync",
        json={"schema_version": 1, "disaster_id": SCOPE, "batch_id": uid(), "events": [obs_event]},
        headers=te["auth"]["vol_a"],
    ).json()
    assert sync_unauth["results"][0]["status"] == "authentication_required"
    assert not rows(engine, v2.delivery_events)

    # 2. While offline, coordinator reassigns assignment to vol_b!
    assert (
        client.put(
            f"{BASE}/assignments/{aid}/owner",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "volunteer_id": te["ids"]["vol_b"],
            },
            headers=te["auth"]["coord"],
        ).status_code
        == 200
    )

    # Re-authenticated vol_a syncs offline observation -> preserved in needs_review WITHOUT deducting stock!
    fresh_vol_a = login_as(client, "vol_a", te["pw"])
    sync_ok = client.post(
        "/api/sync",
        json={"schema_version": 1, "disaster_id": SCOPE, "batch_id": uid(), "events": [obs_event]},
        headers=fresh_vol_a,
    ).json()
    assert sync_ok["results"][0]["status"] == "accepted"
    assert sync_ok["results"][0]["evidence_status"] == "needs_review"
    assert len(rows(engine, v2.delivery_events)) == 1 and not rows(engine, v2.deliveries)

    # Direct confirmation by reassigned vol_a is refused without coordinator reconciliation!
    with TestClient(create_app(te["cfg"])) as api:
        assert (
            api.post(
                f"{BASE}/delivery-observations/{obs_event['event_id']}/confirm",
                json={"schema_version": 1, "request_id": uid(), "expected_assignment_version": 4},
                headers=fresh_vol_a,
            ).status_code
            == 409
        )
        # Coordinator reviews evidence AND reconciles assignment change -> validated delivery + pending signing job!
        assert (
            api.put(
                f"{BASE}/delivery-observations/{obs_event['event_id']}/review",
                json={
                    "schema_version": 1,
                    "decision": "verified_evidence",
                    "reason": "field_records",
                },
                headers=te["auth"]["coord"],
            ).status_code
            == 200
        )
        confirmation_id = uid()
        conf = api.post(
            f"{BASE}/delivery-observations/{obs_event['event_id']}/confirm",
            json={
                "schema_version": 1,
                "request_id": confirmation_id,
                "expected_assignment_version": 4,
                "reconcile_assignment_change": True,
                "reason": "Volunteer handed off prior to offline sync",
            },
            headers=te["auth"]["coord"],
        )
        assert conf.status_code == 200, conf.text
        cbody = conf.json()
        assert (
            api.post(
                f"{BASE}/delivery-observations/{obs_event['event_id']}/confirm",
                json={
                    "schema_version": 1,
                    "request_id": confirmation_id,
                    "expected_assignment_version": 4,
                    "reconcile_assignment_change": True,
                    "reason": "Changed offline claim",
                },
                headers=te["auth"]["coord"],
            ).status_code
            == 409
        )
        assert cbody["requires_reconciliation"] is True
        assert cbody["evidence_status"] == "verified_evidence"
        assert cbody["physical_delivery_confirmed"] is True


def test_signing_worker_failures_concurrency_crash_and_stale_fence(client, engine, trust_env):
    te = trust_env
    at = stamp(now())
    # Create one validated delivery via API with missing signing directory first (signing outage)!
    broken_cfg = te["cfg"].model_copy(update={"signing_key_dir": te["key_dir"] / "missing_dir"})
    with TestClient(create_app(te["cfg"])) as api:
        conf = api.post(
            f"{BASE}/deliveries",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": te["aid"],
                "expected_version": 3,
                "captured_at": at,
                "items": [{"resource_id": te["res_w"], "quantity": 10, "unit": "piece"}],
            },
            headers=te["auth"]["vol_a"],
        )
        assert conf.status_code == 200
        did = conf.json()["delivery_id"]

    # 1. Signing fails -> delivery remains committed while job transitions to retryable_failure!
    assert process_one_receipt(engine, broken_cfg, "w-fail")
    job_r = rows(engine, v8.receipt_signing_jobs)[0]
    assert (
        job_r.status == "retryable_failure" and job_r.last_error_code == "signing_key_unavailable"
    )
    assert (
        len(rows(engine, v2.deliveries)) == 1 and rows(engine, v2.deliveries)[0].delivery_id == did
    )
    assert not rows(engine, v2.receipts)

    # 2. Recoverable retry (clock past backoff) -> simulated crash AFTER signing before DB commit leaves job recoverable!
    future = now() + timedelta(minutes=10)
    crash_claim = claim_receipt_job(engine, te["cfg"], "w-crash", clock=lambda: future)
    assert crash_claim is not None and crash_claim.attempt == 2
    crash_bundle = sign_claimed_receipt(engine, te["cfg"], crash_claim, clock=lambda: future)
    assert crash_bundle.signature_b64 and not rows(engine, v2.receipts)
    assert rows(engine, v8.receipt_signing_jobs)[0].status == "processing"

    # 3. Stale worker claim expires, newer worker claims & completes; late old worker cannot overwrite!
    expired_t = future + timedelta(seconds=te["cfg"].lease_seconds + 5)
    old_claim = claim_receipt_job(engine, te["cfg"], "w-old", clock=lambda: expired_t)
    assert old_claim is not None and old_claim.attempt == 3
    old_bundle = sign_claimed_receipt(engine, te["cfg"], old_claim, clock=lambda: expired_t)

    expired_t2 = expired_t + timedelta(seconds=te["cfg"].lease_seconds + 5)
    new_claim = claim_receipt_job(engine, te["cfg"], "w-new", clock=lambda: expired_t2)
    assert new_claim.fence == old_claim.fence + 1
    new_bundle = sign_claimed_receipt(engine, te["cfg"], new_claim, clock=lambda: expired_t2)
    assert complete_receipt_job(engine, new_claim, new_bundle, clock=lambda: expired_t2) is True
    assert complete_receipt_job(engine, old_claim, old_bundle, clock=lambda: expired_t2) is False
    assert len(rows(engine, v2.receipts)) == 1
    assert rows(engine, v8.delivery_states)[0].signature_status == "signed"

    # 4. Concurrent duplicate signing workers on second delivery -> only 1 wins!
    with TestClient(create_app(te["cfg"])) as api:
        c2 = api.post(
            f"{BASE}/deliveries",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": te["aid"],
                "expected_version": 4,
                "captured_at": at,
                "items": [{"resource_id": te["res_w"], "quantity": 10, "unit": "piece"}],
            },
            headers=te["auth"]["vol_a"],
        )
        assert c2.status_code == 200
    bar = Barrier(2)

    def sign_race(w):
        bar.wait(timeout=5)
        return process_one_receipt(database(te["cfg"]), te["cfg"], w)

    with ThreadPoolExecutor(2) as pool:
        outcomes = sorted(pool.map(sign_race, ["r1", "r2"]))
    assert outcomes == [False, True]
    assert len(rows(engine, v2.receipts)) == 2
    assert len(rows(engine, v8.delivery_records)) == 2


def test_receipt_verification_tampering_attackers_pii_rotation_revocation_and_restart(
    client, engine, settings, trust_env
):
    te = trust_env
    at = stamp(now())
    # Verify private keys never appear in public endpoints or API responses & production rejects unconfigured key dir!
    assert (
        Settings(
            environment="production",
            db_path=settings.db_path,
            cors_origins=["https://resilinet.invalid"],
            jwt_key=secrets.token_hex(32),
        ).signing_key_dir
        is None
    )
    with write(engine) as s:
        with pytest.raises(SigningKeyUnavailableError):
            resolve_active_signing_key(
                s,
                Settings(
                    environment="production",
                    db_path=settings.db_path,
                    cors_origins=["https://resilinet.invalid"],
                    jwt_key=secrets.token_hex(32),
                ),
                SCOPE,
            )

    with TestClient(create_app(te["cfg"])) as api:
        keys_pub = api.get(f"{BASE}/keys").json()
        assert len(keys_pub) == 1 and "PRIVATE KEY" not in json.dumps(keys_pub)

        # Submit delivery with sensitive location text in observation, confirm, and sign receipt.
        conf = api.post(
            f"{BASE}/deliveries",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": te["aid"],
                "expected_version": 3,
                "captured_at": at,
                "location": {
                    "latitude": 12.91,
                    "longitude": 77.52,
                    "landmark": "SECRET-MEDICAL-PATIENT-99",
                },
                "evidence_kind": "camp_manager",
                "evidence_ref": "CAMP-42",
                "items": [{"resource_id": te["res_w"], "quantity": 15, "unit": "piece"}],
            },
            headers=te["auth"]["vol_a"],
        ).json()
        assert (
            api.post(f"{BASE}/receipts/process", headers=te["auth"]["coord"]).json()["processed"]
            == 1
        )
        rec_id = api.get(
            f"{BASE}/deliveries/{conf['delivery_id']}", headers=te["auth"]["vol_a"]
        ).json()["receipt_id"]
        signed = api.get(f"{BASE}/receipts/{rec_id}", headers=te["auth"]["vol_a"]).json()

        # Signed receipt payload and public verify response must NEVER leak sensitive PII or protected details!
        assert "SECRET-MEDICAL-PATIENT-99" not in json.dumps(signed)
        assert "PRIVATE KEY" not in json.dumps(signed)

        # Valid signature check, yet physical_delivery_confirmed is FALSE because evidence review is still pending!
        before_snap = [rows(engine, t) for t in TABLES]
        v_ok = api.post(
            "/api/receipts/verify",
            json={
                "schema_version": 1,
                "receipt": signed["receipt"],
                "signature_b64": signed["signature_b64"],
            },
        )
        assert v_ok.status_code == 200
        vb = v_ok.json()
        assert vb["cryptographic_valid"] is True and vb["trusted_issuer"] is True
        assert vb["trust_status"] == "valid_active" and vb["attestation_type"] == "server_attested"
        assert vb["record_status"] == "current"
        assert vb["physical_delivery_evidence_status"] == "needs_review"
        assert vb["physical_delivery_confirmed"] is False
        assert "items" not in vb and "volunteer_id" not in vb

        # Repeated verification causes zero database side effects!
        assert [rows(engine, t) for t in TABLES] == before_snap

        # Tamper quantity, assignment_id, disaster_id, unit, key_id, issuer_id, timestamps, and signature bytes!
        base_r = signed["receipt"]
        sig = signed["signature_b64"]
        tamper_cases = [
            {**base_r, "items": [{**base_r["items"][0], "quantity": 16}]},
            {**base_r, "assignment_id": uid()},
            {**base_r, "disaster_id": uid()},
            {**base_r, "items": [{**base_r["items"][0], "unit": "mL"}]},
            {**base_r, "key_id": uid()},
            {**base_r, "issuer_id": "forged-issuer"},
            {**base_r, "delivery_id": uid()},
            {**base_r, "issued_at": "2001-01-01T00:00:00Z"},
            {**base_r, "reported_at": "2001-01-01T00:00:00Z"},
            {**base_r, "items": [{**base_r["items"][0], "resource_id": uid()}]},
        ]
        for bad_r in tamper_cases:
            bad_v = api.post(
                "/api/receipts/verify",
                json={"schema_version": 1, "receipt": bad_r, "signature_b64": sig},
            ).json()
            expected_status = (
                "unknown_issuer"
                if (
                    bad_r["key_id"] != base_r["key_id"]
                    or bad_r["disaster_id"] != base_r["disaster_id"]
                )
                else "invalid_signature"
            )
            assert bad_v["cryptographic_valid"] is False and bad_v["trusted_issuer"] is False
            assert bad_v["trust_status"] == expected_status
            assert bad_v["physical_delivery_evidence_status"] == "unknown"
            assert bad_v["physical_delivery_confirmed"] is False

        # Modifying a single byte within valid 64-byte base64url signature encoding fails cryptographic verification!
        raw_sig = bytearray(base64.urlsafe_b64decode(sig + "=="))
        raw_sig[0] ^= 0x01
        bad_sig = base64.urlsafe_b64encode(bytes(raw_sig)).rstrip(b"=").decode("ascii")
        bad_sig_res = api.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": base_r, "signature_b64": bad_sig},
        ).json()
        assert bad_sig_res["cryptographic_valid"] is False
        assert bad_sig_res["trusted_issuer"] is False
        assert bad_sig_res["trust_status"] == "invalid_signature"

        # Attacker-generated Ed25519 keypair + mathematically valid signature NEVER passes trusted verification!
        attacker_priv = Ed25519PrivateKey.generate()
        from backend.trust_ops import ReceiptPayload

        att_payload = ReceiptPayload.model_validate(base_r)
        from backend.trust_ops import canonical_receipt_jcs_bytes

        att_sig_b64 = (
            base64.urlsafe_b64encode(
                attacker_priv.sign(RECEIPT_DOMAIN + canonical_receipt_jcs_bytes(att_payload))
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        att_res = api.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": base_r, "signature_b64": att_sig_b64},
        ).json()
        assert att_res["cryptographic_valid"] is False and att_res["trusted_issuer"] is False
        # Attacker attempting to inject caller public_key rejected at validation!
        assert (
            api.post(
                "/api/receipts/verify",
                json={
                    "schema_version": 1,
                    "receipt": base_r,
                    "signature_b64": att_sig_b64,
                    "public_key_b64": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                },
            ).status_code
            == 422
        )
        # Malformed signatures rejected cleanly (422).
        assert (
            api.post(
                "/api/receipts/verify",
                json={"schema_version": 1, "receipt": base_r, "signature_b64": "not-valid-sig"},
            ).status_code
            == 422
        )

        # Coordinator approves independent field evidence -> physical_delivery_confirmed flips True!
        assert (
            api.put(
                f"{BASE}/delivery-observations/{base_r['event_id']}/review",
                json={
                    "schema_version": 1,
                    "decision": "verified_evidence",
                    "reason": "coordinator_witness",
                },
                headers=te["auth"]["coord"],
            ).status_code
            == 200
        )
        vb_after_ev = api.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": base_r, "signature_b64": sig},
        ).json()
        assert vb_after_ev["physical_delivery_evidence_status"] == "verified_evidence"
        assert vb_after_ev["physical_delivery_confirmed"] is True

    # Backend full restart using same DB & signing_key_dir -> no replacement key created, old receipt still verifies!
    engine.dispose()
    restarted_engine = database(te["cfg"])
    with TestClient(create_app(te["cfg"])) as restarted_api:
        assert len(restarted_api.get(f"{BASE}/keys").json()) == 1
        assert (
            restarted_api.post(
                "/api/receipts/verify",
                json={"schema_version": 1, "receipt": base_r, "signature_b64": sig},
            ).json()["trust_status"]
            == "valid_active"
        )

        # Controlled key rotation -> historical receipt becomes valid_retired (still trusted); new receipt is valid_active!
        rot = restarted_api.post(
            f"{BASE}/keys/rotate",
            json={"schema_version": 1, "request_id": uid(), "reason": "Quarter 4 rotation"},
            headers=te["auth"]["coord"],
        )
        assert rot.status_code == 200 and rot.json()["key_id"] != te["key_id"]
        assert (
            restarted_api.post(
                "/api/receipts/verify",
                json={"schema_version": 1, "receipt": base_r, "signature_b64": sig},
            ).json()["trust_status"]
            == "valid_retired"
        )

        # Issue second delivery under new key.
        c2 = restarted_api.post(
            f"{BASE}/deliveries",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": te["aid"],
                "expected_version": 4,
                "captured_at": at,
                "items": [{"resource_id": te["res_w"], "quantity": 10, "unit": "piece"}],
            },
            headers=te["auth"]["vol_a"],
        ).json()
        restarted_api.post(f"{BASE}/receipts/process", headers=te["auth"]["coord"])
        r2_id = restarted_api.get(
            f"{BASE}/deliveries/{c2['delivery_id']}", headers=te["auth"]["vol_a"]
        ).json()["receipt_id"]
        s2 = restarted_api.get(f"{BASE}/receipts/{r2_id}", headers=te["auth"]["vol_a"]).json()
        assert (
            restarted_api.post(
                "/api/receipts/verify",
                json={
                    "schema_version": 1,
                    "receipt": s2["receipt"],
                    "signature_b64": s2["signature_b64"],
                },
            ).json()["trust_status"]
            == "valid_active"
        )

        # Revoke old key (compromised=True) -> cryptographic_valid=True yet trusted_issuer=False & compromised=True!
        assert (
            restarted_api.post(
                f"{BASE}/keys/{te['key_id']}/revoke",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 2,
                    "compromised": True,
                    "reason": "Device key backup exposed",
                },
                headers=te["auth"]["admin"],
            ).status_code
            == 200
        )
        rev_v = restarted_api.post(
            "/api/receipts/verify",
            json={"schema_version": 1, "receipt": base_r, "signature_b64": sig},
        ).json()
        assert (
            rev_v["cryptographic_valid"] is True
            and rev_v["trusted_issuer"] is False
            and rev_v["trust_status"] == "revoked_untrusted"
            and rev_v["compromised"] is True
        )
    restarted_engine.dispose()


def test_delivery_correction_preserves_originals_and_partial_incident_honesty(
    client, engine, trust_env
):
    te = trust_env
    at = stamp(now())
    with TestClient(create_app(te["cfg"])) as api:
        c1 = api.post(
            f"{BASE}/deliveries",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "assignment_id": te["aid"],
                "expected_version": 3,
                "captured_at": at,
                "items": [{"resource_id": te["res_w"], "quantity": 25, "unit": "piece"}],
            },
            headers=te["auth"]["vol_a"],
        ).json()
        api.post(f"{BASE}/receipts/process", headers=te["auth"]["coord"])
        r1_id = api.get(
            f"{BASE}/deliveries/{c1['delivery_id']}", headers=te["auth"]["vol_a"]
        ).json()["receipt_id"]
        s1 = api.get(f"{BASE}/receipts/{r1_id}", headers=te["auth"]["vol_a"]).json()

        # Incident cannot be resolved with only partial needs covered!
        assert (
            api.put(
                f"{BASE}/incidents/{te['inc']}/state",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 3,
                    "state": "resolved",
                    "reason": "field_review",
                    "evidence_event_ids": [],
                },
                headers=te["auth"]["coord"],
            ).status_code
            == 409
        )

        # Coordinator corrects mistaken 25 -> 18 units (reversing 25, committing new 18 linked to original)!
        corr = api.post(
            f"{BASE}/deliveries/{c1['delivery_id']}/correct",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_assignment_version": 4,
                "action_kind": "correct",
                "reason": "Recount showed 18 handed off instead of 25",
                "replacement_items": [
                    {"resource_id": te["res_w"], "quantity": 18, "unit": "piece"}
                ],
            },
            headers=te["auth"]["coord"],
        )
        assert corr.status_code == 200, corr.text
        cb = corr.json()
        assert cb["supersedes_delivery_id"] == c1["delivery_id"]
        cust = api.get(f"{BASE}/assignments/{te['aid']}", headers=te["auth"]["coord"]).json()[
            "items"
        ][0]
        assert cust["delivered_qty"] == 18 and cust["in_transit_qty"] == 22

        # Sign replacement receipt and verify BOTH old (superseded) and new (current, linked)!
        api.post(f"{BASE}/receipts/process", headers=te["auth"]["coord"])
        s2 = api.get(
            f"{BASE}/receipts/{api.get(f'{BASE}/deliveries/{cb["delivery_id"]}', headers=te['auth']['coord']).json()['receipt_id']}",
            headers=te["auth"]["coord"],
        ).json()
        assert s2["receipt"]["supersedes_delivery_id"] == c1["delivery_id"]
        assert s2["receipt"]["supersedes_receipt_id"] == r1_id
        assert (
            api.post(
                "/api/receipts/verify",
                json={
                    "schema_version": 1,
                    "receipt": s1["receipt"],
                    "signature_b64": s1["signature_b64"],
                },
            ).json()["record_status"]
            == "superseded"
        )
        assert (
            api.post(
                "/api/receipts/verify",
                json={
                    "schema_version": 1,
                    "receipt": s2["receipt"],
                    "signature_b64": s2["signature_b64"],
                },
            ).json()["record_status"]
            == "current"
        )
        # Historical rows remain immutable & preserved!
        assert len(rows(engine, v2.deliveries)) == 2 and len(rows(engine, v2.receipts)) == 2
        assert len(rows(engine, v8.delivery_corrections)) == 1


def _field_event(te):
    return dict(
        schema_version=1,
        event_id=uid(),
        assignment_id=te["aid"],
        expected_version=3,
        captured_at=stamp(now()),
        items=[dict(resource_id=te["res_w"], quantity=10, unit="piece")],
    )


def test_direct_delivery_replay_and_cross_channel_collision(client, trust_env):
    event = _field_event(trust_env)
    auth = trust_env["auth"]["vol_a"]
    url = BASE + "/deliveries"
    assert client.post(url, json=event, headers=auth).status_code == 200
    for update_fields in (
        dict(location={"source": "manual", "landmark": "A different site"}),
        dict(reason="Different account"),
        dict(reconcile_assignment_change=True),
    ):
        assert client.post(url, json=event | update_fields, headers=auth).status_code == 409
    assert client.post(BASE + "/delivery-observations", json=event, headers=auth).status_code == 409
    assert client.post(url, json=event, headers=auth).json()["status"] == "duplicate"


def test_pending_observation_cannot_be_replaced_or_rejected_then_confirmed(
    client, engine, trust_env
):
    event = _field_event(trust_env)
    auth = trust_env["auth"]["vol_a"]
    url = BASE + "/delivery-observations"
    assert client.post(url, json=event, headers=auth).status_code == 202
    assert client.post(BASE + "/deliveries", json=event, headers=auth).status_code == 409
    assert (
        client.post(
            BASE + f"/assignments/{trust_env['aid']}/deliver",
            json=dict(schema_version=1, request_id=event["event_id"], expected_version=3),
            headers=auth,
        ).status_code
        == 409
    )
    review = dict(schema_version=1, decision="rejected", reason="conflicting_records")
    path = url + "/" + event["event_id"]
    assert (
        client.put(path + "/review", json=review, headers=trust_env["auth"]["coord"]).status_code
        == 200
    )
    assert (
        client.post(
            path + "/confirm", json=dict(schema_version=1, request_id=uid()), headers=auth
        ).status_code
        == 409
    )
    assert not rows(engine, v2.deliveries)
    assert not rows(engine, v8.receipt_signing_jobs)
    assert rows(engine, v6.assignment_item_custody)[0].in_transit_qty == 40


def test_incident_uses_current_reviewed_custody_only(client, engine, trust_env):
    te = trust_env
    auth = te["auth"]["vol_a"]
    coord = te["auth"]["coord"]
    event = _field_event(te)
    url = BASE + "/delivery-observations"
    assert client.post(url, json=event, headers=auth).status_code == 202
    review = dict(schema_version=1, decision="verified_evidence", reason="field_records")
    path = url + "/" + event["event_id"]
    assert client.put(path + "/review", json=review, headers=coord).status_code == 200
    state = BASE + f"/incidents/{te['inc']}/state"

    def partial(ids):
        version = client.get(state, headers=coord).json()["version"]
        return client.put(
            state,
            headers=coord,
            json=dict(
                schema_version=1,
                request_id=uid(),
                expected_version=version,
                state="partially_fulfilled",
                reason="field_review",
                evidence_event_ids=ids,
            ),
        )

    assert partial([event["event_id"]]).status_code == 409
    result = client.post(
        path + "/confirm", json=dict(schema_version=1, request_id=uid()), headers=auth
    )
    assert result.status_code == 200
    assert partial([event["event_id"]]).status_code == 200
    changed = client.post(
        BASE + f"/deliveries/{result.json()['delivery_id']}/correct",
        headers=coord,
        json=dict(
            schema_version=1,
            request_id=uid(),
            expected_assignment_version=4,
            action_kind="correct",
            reason="Updated field count",
            replacement_items=[{**event["items"][0], "quantity": 8}],
        ),
    )
    assert changed.status_code == 200
    assert changed.json()["physical_delivery_confirmed"] is False
    old = client.get(BASE + f"/deliveries/{result.json()['delivery_id']}", headers=coord)
    assert old.json()["physical_delivery_confirmed"] is False
    check = BASE + "/reconciliation"
    assert "obsolete_evidence" in {
        row["code"] for row in client.get(check, headers=coord).json()["discrepancies"]
    }
    assert partial([event["event_id"]]).status_code == 409
    direct = _field_event(te)
    direct["expected_version"] = changed.json()["assignment_version"]
    assert client.post(BASE + "/deliveries", json=direct, headers=auth).status_code == 200
    assert (
        client.put(
            url + "/" + direct["event_id"] + "/review", json=review, headers=coord
        ).status_code
        == 200
    )
    updated = partial([direct["event_id"]])
    assert updated.status_code == 200
    assert updated.json()["evidence_event_ids"] == [direct["event_id"]]
    assert "obsolete_evidence" not in {
        row["code"] for row in client.get(check, headers=coord).json()["discrepancies"]
    }
