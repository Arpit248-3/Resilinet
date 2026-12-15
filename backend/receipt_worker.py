"""Persistent fenced Ed25519 receipt-signing worker (never drops committed deliveries)."""

import argparse
import json
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4, uuid5

from sqlalchemy import Engine, and_, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from backend.config import Settings
from backend.integrations import PermanentFailure
from backend.logs import record
from backend.persistence.db import database, now, stamp, worker_heartbeat, write
from backend.persistence.v2 import receipts, resources
from backend.persistence.v8 import (
    delivery_corrections,
    delivery_records,
    delivery_states,
    receipt_records,
    receipt_signing_jobs,
    signing_key_metadata,
)
from backend.security import reading
from backend.service import trace
from backend.trust_ops import (
    ReceiptLine,
    ReceiptPayload,
    SigningKeyUnavailableError,
    resolve_active_signing_key,
    sign_receipt_payload,
)

due_receipts = receipt_signing_jobs.c.status.in_(["pending", "retryable_failure"])


def receipt_backoff(attempt: int) -> float:
    seconds = min(300, 2 ** min(9, attempt))
    return random.uniform(seconds / 2, seconds)


@dataclass(frozen=True)
class ReceiptSigningClaim:
    scope: str
    job_id: str
    worker_id: str
    fence: int
    delivery_id: str
    event_id: str
    assignment_id: str
    volunteer_id: str
    warehouse_ids: tuple[str, ...]
    custody_refs: tuple[str, ...]
    items: tuple[dict[str, Any], ...]
    reported_at: str
    validated_at: str
    attempt: int
    maximum: int
    supersedes_delivery_id: str | None = None
    supersedes_receipt_id: str | None = None


@dataclass(frozen=True)
class SignedReceiptBundle:
    payload: ReceiptPayload
    payload_json: str
    payload_b64: str
    payload_sha256: str
    signature_b64: str
    key_id: str
    issued_at: str


def claim_receipt_job(
    engine: Engine, settings: Settings, worker_id: str, *, clock=now
) -> ReceiptSigningClaim | None:
    """Acquire a fenced lease on one pending/due receipt-signing job."""
    with write(engine) as s:
        instant = clock()
        at = stamp(instant)
        expired = and_(
            receipt_signing_jobs.c.status == "processing",
            receipt_signing_jobs.c.lease_until <= at,
        )
        # Reclaim permanently exhausted crashed jobs without stranding leases.
        exhausted = s.execute(
            select(receipt_signing_jobs.c.disaster_id, receipt_signing_jobs.c.delivery_id).where(
                expired, receipt_signing_jobs.c.attempt_count >= receipt_signing_jobs.c.max_attempts
            )
        ).all()
        s.execute(
            update(receipt_signing_jobs)
            .where(
                expired,
                receipt_signing_jobs.c.attempt_count >= receipt_signing_jobs.c.max_attempts,
            )
            .values(status="manual_review", lease_until=None, last_error_code="lease_exhausted")
        )
        for ex in exhausted:
            s.execute(
                update(delivery_states)
                .filter_by(disaster_id=ex.disaster_id, delivery_id=ex.delivery_id)
                .values(
                    signature_status="signing_failed",
                    version=delivery_states.c.version + 1,
                    updated_at=at,
                )
            )
        active = s.scalar(
            select(func.count())
            .select_from(receipt_signing_jobs)
            .where(
                receipt_signing_jobs.c.status == "processing",
                receipt_signing_jobs.c.lease_until > at,
            )
        )
        if active >= settings.worker_concurrency:
            return None

        eligible = or_(and_(due_receipts, receipt_signing_jobs.c.next_retry_at <= at), expired)
        job = s.execute(
            select(receipt_signing_jobs)
            .where(eligible)
            .order_by(receipt_signing_jobs.c.created_at, receipt_signing_jobs.c.job_id)
            .limit(1)
        ).first()
        if not job:
            return None

        lease = stamp(instant + timedelta(seconds=settings.lease_seconds))
        fence = job.claim_version + 1
        attempt = job.attempt_count + 1
        updated = s.execute(
            update(receipt_signing_jobs)
            .where(
                receipt_signing_jobs.c.disaster_id == job.disaster_id,
                receipt_signing_jobs.c.job_id == job.job_id,
                receipt_signing_jobs.c.claim_version == job.claim_version,
            )
            .values(
                status="processing",
                attempt_count=attempt,
                claim_version=fence,
                worker_id=worker_id,
                lease_until=lease,
            )
        )
        if updated.rowcount != 1:
            return None

        rec = s.execute(
            select(delivery_records).filter_by(
                disaster_id=job.disaster_id, delivery_id=job.delivery_id
            )
        ).first()
        if not rec:
            raise PermanentFailure(f"Missing immutable delivery record for {job.delivery_id}")
        cust_refs = json.loads(rec.custody_refs_json)
        res_names = {
            r.resource_id: r.name
            for r in s.execute(
                select(resources.c.resource_id, resources.c.name).filter_by(
                    disaster_id=job.disaster_id
                )
            ).all()
        }
        items = []
        wh_ids = set()
        item_ids = set()
        for entry in cust_refs:
            wh_ids.add(entry["warehouse_id"])
            item_ids.add(entry["custody_item_id"])
            items.append(
                {
                    "resource_id": entry["resource_id"],
                    "resource_name": entry.get("resource_name")
                    or res_names.get(entry["resource_id"], "Resource"),
                    "stock_id": entry["stock_id"],
                    "quantity": int(entry["quantity"]),
                    "unit": entry["unit"],
                }
            )
        sup_rec_id = None
        if rec.supersedes_delivery_id:
            corr = s.execute(
                select(delivery_corrections.c.original_receipt_id).filter_by(
                    disaster_id=job.disaster_id,
                    original_delivery_id=rec.supersedes_delivery_id,
                    superseding_delivery_id=rec.delivery_id,
                )
            ).first()
            if corr and corr.original_receipt_id:
                sup_rec_id = corr.original_receipt_id
            else:
                prev_st = s.execute(
                    select(delivery_states.c.receipt_id).filter_by(
                        disaster_id=job.disaster_id, delivery_id=rec.supersedes_delivery_id
                    )
                ).first()
                if prev_st and prev_st.receipt_id:
                    sup_rec_id = prev_st.receipt_id
        return ReceiptSigningClaim(
            scope=job.disaster_id,
            job_id=job.job_id,
            worker_id=worker_id,
            fence=fence,
            delivery_id=job.delivery_id,
            event_id=rec.event_id,
            assignment_id=rec.assignment_id,
            volunteer_id=rec.volunteer_id,
            warehouse_ids=tuple(sorted(wh_ids)),
            custody_refs=tuple(sorted(item_ids)),
            items=tuple(items),
            reported_at=rec.reported_at,
            validated_at=rec.validated_at,
            attempt=attempt,
            maximum=job.max_attempts,
            supersedes_delivery_id=rec.supersedes_delivery_id,
            supersedes_receipt_id=sup_rec_id,
        )


def build_receipt_payload(
    claim_obj: ReceiptSigningClaim, key_id: str, issuer_id: str, issued_dt: datetime
) -> ReceiptPayload:
    """Build deterministic immutable ReceiptPayload containing zero citizen PII."""
    rid = uuid5(UUID(claim_obj.scope), f"receipt:{claim_obj.delivery_id}")
    return ReceiptPayload(
        receipt_schema_version=1,
        receipt_id=rid,
        delivery_id=UUID(claim_obj.delivery_id),
        event_id=UUID(claim_obj.event_id),
        assignment_id=UUID(claim_obj.assignment_id),
        disaster_id=UUID(claim_obj.scope),
        warehouse_ids=tuple(UUID(w) for w in claim_obj.warehouse_ids),
        custody_refs=tuple(UUID(c) for c in claim_obj.custody_refs),
        volunteer_id=UUID(claim_obj.volunteer_id),
        attestation_type="server_attested",
        issuer_id=issuer_id,
        key_id=UUID(key_id),
        items=tuple(ReceiptLine(**line) for line in claim_obj.items),
        reported_at=datetime.fromisoformat(claim_obj.reported_at).astimezone(UTC),
        recorded_at=datetime.fromisoformat(claim_obj.validated_at).astimezone(UTC),
        issued_at=issued_dt.astimezone(UTC),
        supersedes_delivery_id=UUID(claim_obj.supersedes_delivery_id)
        if claim_obj.supersedes_delivery_id
        else None,
        supersedes_receipt_id=UUID(claim_obj.supersedes_receipt_id)
        if claim_obj.supersedes_receipt_id
        else None,
    )


def sign_claimed_receipt(
    engine: Engine,
    settings: Settings,
    claim_obj: ReceiptSigningClaim,
    *,
    clock=now,
    signer_fn=None,
) -> SignedReceiptBundle:
    """Produce and verify RFC 8785 Ed25519 signature OUTSIDE database write transactions."""
    with reading(engine) as s:
        kid, issuer_id, pub_b64, priv = resolve_active_signing_key(s, settings, claim_obj.scope)
    issued_dt = clock().astimezone(UTC)
    payload = build_receipt_payload(claim_obj, kid, issuer_id, issued_dt)
    if signer_fn is not None:
        payload_json, payload_b64, payload_sha, sig_b64 = signer_fn(payload, pub_b64)
    else:
        payload_json, payload_b64, payload_sha, sig_b64 = sign_receipt_payload(
            priv, payload, pub_b64
        )
    return SignedReceiptBundle(
        payload=payload,
        payload_json=payload_json,
        payload_b64=payload_b64,
        payload_sha256=payload_sha,
        signature_b64=sig_b64,
        key_id=kid,
        issued_at=stamp(issued_dt),
    )


def complete_receipt_job(
    engine: Engine, claim_obj: ReceiptSigningClaim, bundle: SignedReceiptBundle, *, clock=now
) -> bool:
    """Atomically persist immutable receipt and mark signing job completed under worker fencing."""
    with write(engine) as s:
        job = s.execute(
            select(receipt_signing_jobs).filter_by(
                disaster_id=claim_obj.scope, job_id=claim_obj.job_id
            )
        ).first()
        if not job or job.status != "processing" or job.claim_version != claim_obj.fence:
            return False
        if s.scalar(
            select(receipts.c.receipt_id).filter_by(
                disaster_id=claim_obj.scope, delivery_id=claim_obj.delivery_id
            )
        ):
            return False
        key_meta = s.execute(
            select(signing_key_metadata).filter_by(
                disaster_id=claim_obj.scope, key_id=bundle.key_id
            )
        ).first()
        if not key_meta or key_meta.status != "active":
            raise SigningKeyUnavailableError("Active signing key changed or revoked before commit")

        at = stamp(clock())
        rid = str(bundle.payload.receipt_id)
        s.execute(
            receipts.insert().values(
                disaster_id=claim_obj.scope,
                receipt_id=rid,
                delivery_id=claim_obj.delivery_id,
                key_id=bundle.key_id,
                payload_b64=bundle.payload_b64,
                signature_b64=bundle.signature_b64,
                issued_at=bundle.issued_at,
            )
        )
        s.execute(
            receipt_records.insert().values(
                disaster_id=claim_obj.scope,
                receipt_id=rid,
                delivery_id=claim_obj.delivery_id,
                event_id=claim_obj.event_id,
                assignment_id=claim_obj.assignment_id,
                key_id=bundle.key_id,
                receipt_schema_version=1,
                attestation_type="server_attested",
                canonical_format="rfc8785",
                signature_encoding="base64url",
                payload_json=bundle.payload_json,
                payload_sha256=bundle.payload_sha256,
                signature_b64=bundle.signature_b64,
                supersedes_receipt_id=claim_obj.supersedes_receipt_id,
                issued_at=bundle.issued_at,
            )
        )
        ds = s.execute(
            select(delivery_states).filter_by(
                disaster_id=claim_obj.scope, delivery_id=claim_obj.delivery_id
            )
        ).first()
        if ds:
            s.execute(
                update(delivery_states)
                .filter_by(
                    disaster_id=claim_obj.scope,
                    delivery_id=claim_obj.delivery_id,
                    version=ds.version,
                )
                .values(
                    signature_status="signed",
                    receipt_id=rid,
                    version=ds.version + 1,
                    updated_at=at,
                )
            )
        s.execute(
            update(receipt_signing_jobs)
            .filter_by(
                disaster_id=claim_obj.scope,
                job_id=claim_obj.job_id,
                claim_version=claim_obj.fence,
            )
            .values(
                status="completed",
                lease_until=None,
                last_error_code=None,
                completed_at=at,
            )
        )
        trace(s, claim_obj.scope, "receipt.signed", rid, UUID(claim_obj.job_id), None)
        return True


def fail_receipt_job(
    engine: Engine,
    settings: Settings,
    claim_obj: ReceiptSigningClaim,
    error_code: str = "signing_failed",
    *,
    permanent: bool = False,
    clock=now,
) -> bool:
    """Record bounded retryable failure or manual_review without affecting committed deliveries."""
    with write(engine) as s:
        instant = clock()
        at = stamp(instant)
        exhausted = permanent or claim_obj.attempt >= claim_obj.maximum
        next_at = (
            at
            if exhausted
            else stamp(instant + timedelta(seconds=receipt_backoff(claim_obj.attempt)))
        )
        res = s.execute(
            update(receipt_signing_jobs)
            .where(
                receipt_signing_jobs.c.disaster_id == claim_obj.scope,
                receipt_signing_jobs.c.job_id == claim_obj.job_id,
                receipt_signing_jobs.c.status == "processing",
                receipt_signing_jobs.c.claim_version == claim_obj.fence,
            )
            .values(
                status="manual_review" if exhausted else "retryable_failure",
                next_retry_at=next_at,
                lease_until=None,
                last_error_code=error_code,
            )
        )
        if res.rowcount != 1:
            return False
        ds = s.execute(
            select(delivery_states).filter_by(
                disaster_id=claim_obj.scope, delivery_id=claim_obj.delivery_id
            )
        ).first()
        if ds and ds.signature_status != "signing_failed":
            s.execute(
                update(delivery_states)
                .filter_by(
                    disaster_id=claim_obj.scope,
                    delivery_id=claim_obj.delivery_id,
                    version=ds.version,
                )
                .values(
                    signature_status="signing_failed",
                    version=ds.version + 1,
                    updated_at=at,
                )
            )
        trace(
            s,
            claim_obj.scope,
            "receipt.signing_manual_review" if exhausted else "receipt.signing_retryable_failure",
            claim_obj.delivery_id,
            UUID(claim_obj.job_id),
            None,
        )
        return True


def process_one_receipt(
    engine: Engine,
    settings: Settings,
    worker_id: str,
    *,
    clock=now,
    signer_fn=None,
) -> bool:
    """Execute one pending receipt-signing job cleanly with crash/failure isolation."""
    claim_obj = claim_receipt_job(engine, settings, worker_id, clock=clock)
    if not claim_obj:
        return False
    try:
        bundle = sign_claimed_receipt(engine, settings, claim_obj, clock=clock, signer_fn=signer_fn)
        complete_receipt_job(engine, claim_obj, bundle, clock=clock)
    except PermanentFailure as exc:
        record(
            "receipt_worker.permanent_failure",
            UUID(claim_obj.job_id),
            disaster_id=claim_obj.scope,
            entity_id=claim_obj.delivery_id,
        )
        fail_receipt_job(
            engine,
            settings,
            claim_obj,
            str(exc)[:64] or "invalid_signing_input",
            permanent=True,
            clock=clock,
        )
    except SigningKeyUnavailableError:
        record(
            "receipt_worker.key_unavailable",
            UUID(claim_obj.job_id),
            disaster_id=claim_obj.scope,
            entity_id=claim_obj.delivery_id,
        )
        fail_receipt_job(
            engine, settings, claim_obj, "signing_key_unavailable", permanent=False, clock=clock
        )
    except Exception:
        record(
            "receipt_worker.retryable_error",
            UUID(claim_obj.job_id),
            disaster_id=claim_obj.scope,
            entity_id=claim_obj.delivery_id,
        )
        fail_receipt_job(engine, settings, claim_obj, "signing_error", permanent=False, clock=clock)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--worker-id", default="receipt-worker-1")
    args = parser.parse_args()
    settings = Settings()
    engine = database(settings)
    next_beat = 0
    try:
        while True:
            try:
                if not args.once and time.monotonic() >= next_beat:
                    worker_heartbeat(engine, "receipt")
                    next_beat = time.monotonic() + 10
                did_work = process_one_receipt(engine, settings, args.worker_id)
            except (SQLAlchemyError, OSError):
                if args.once:
                    raise SystemExit(1) from None
                record("receipt_worker.storage_error", uuid4())
                did_work = False
            if args.once and not did_work:
                break
            if not did_work:
                time.sleep(0.5)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
