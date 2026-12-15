"""Authoritative delivery validation, atomic custody deduction, receipt-job enqueueing, and immutable corrections."""

import hashlib
import json
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, StrictInt, StrictStr, field_validator, model_validator
from sqlalchemy import select, update

from backend.canonical import canonical_json
from backend.config import Settings
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v2 import assignments, deliveries, delivery_events, inventory, resources
from backend.persistence.v3 import changes, commands, decisions, reviews
from backend.persistence.v6 import (
    assignment_item_custody,
    assignment_lot_holds,
    assignment_states,
)
from backend.persistence.v8 import (
    delivery_corrections,
    delivery_observation_records,
    delivery_observation_states,
    delivery_records,
    delivery_states,
    receipt_records,
    receipt_signing_jobs,
    signing_key_metadata,
)
from backend.receipt_worker import process_one_receipt
from backend.requests import Observation, Version
from backend.schemas import V1, ClientTime, Location, Model
from backend.security import authorize, reading
from backend.service import trace
from backend.trust_ops import ReceiptPayload, _b64u_encode, verify_receipt
from backend.units import Unit, to_base_units, validate_exact_input


class DeliveryLineInput(Model):
    stock_id: UUID | None = None
    resource_id: UUID | None = None
    quantity: StrictInt | StrictStr
    unit: Unit

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)

    @model_validator(mode="after")
    def need_target(self):
        if self.stock_id is None and self.resource_id is None:
            raise ValueError("Supply stock_id or resource_id")
        return self


class DeliveryConfirmRequest(V1):
    event_id: UUID
    assignment_id: UUID
    expected_version: Version
    captured_at: ClientTime
    location: Location | None = None
    items: tuple[DeliveryLineInput, ...] = Field(min_length=1, max_length=50)
    evidence_kind: Literal[
        "none", "recipient_ack", "camp_manager", "field_inspection", "reconciliation"
    ] = "none"
    evidence_ref: StrictStr | None = Field(default=None, min_length=1, max_length=120)
    reconcile_assignment_change: bool = Field(default=False, strict=True)
    reason: StrictStr | None = Field(default=None, min_length=3, max_length=250)


class ConfirmObservationRequest(V1):
    request_id: UUID
    expected_assignment_version: Version | None = None
    reconcile_assignment_change: bool = Field(default=False, strict=True)
    reason: StrictStr | None = Field(default=None, min_length=3, max_length=250)


class DeliveryCorrectionRequest(V1):
    request_id: UUID
    expected_assignment_version: Version
    action_kind: Literal["reverse", "correct"]
    reason: StrictStr = Field(min_length=3, max_length=300)
    replacement_items: tuple[DeliveryLineInput, ...] | None = Field(
        default=None, min_length=1, max_length=50
    )
    captured_at: ClientTime | None = None

    @model_validator(mode="after")
    def check_replacement(self):
        if self.action_kind == "correct" and not self.replacement_items:
            raise ValueError("action_kind='correct' requires replacement_items")
        if self.action_kind == "reverse" and self.replacement_items is not None:
            raise ValueError("action_kind='reverse' must not supply replacement_items")
        return self


class DeliveryDetailView(V1):
    delivery_id: UUID
    event_id: UUID
    assignment_id: UUID
    disaster_id: UUID
    volunteer_id: UUID
    confirmed_by_id: UUID
    status: Literal["accepted", "duplicate"]
    record_status: Literal["current", "superseded", "corrected"]
    business_status: Literal["validated"]
    evidence_status: Literal["none", "submitted", "needs_review", "verified_evidence", "rejected"]
    signature_status: Literal["signature_pending", "signed", "signing_failed"]
    requires_reconciliation: bool
    physical_delivery_confirmed: bool
    reported_at: str
    received_at: str
    validated_at: str
    receipt_id: UUID | None = None
    signing_job_id: UUID
    supersedes_delivery_id: UUID | None = None
    superseded_by_delivery_id: UUID | None = None
    items: list[dict]
    assignment_lifecycle_status: str
    assignment_version: int


class SignedReceiptView(V1):
    receipt: ReceiptPayload
    signature_b64: str
    payload_b64: str
    payload_sha256: str
    canonical_format: Literal["rfc8785"]
    signature_encoding: Literal["base64url"]
    attestation_type: Literal["server_attested"]
    record_status: Literal["current", "superseded", "corrected"]
    physical_delivery_evidence_status: str
    physical_delivery_confirmed: bool
    key_status: str
    warnings: list[str]


def _delivery_detail_tx(s, scope: str, did: str, *, dup: bool = False) -> DeliveryDetailView:
    d_row = s.execute(select(deliveries).filter_by(disaster_id=scope, delivery_id=did)).first()
    rec = s.execute(select(delivery_records).filter_by(disaster_id=scope, delivery_id=did)).first()
    st = s.execute(select(delivery_states).filter_by(disaster_id=scope, delivery_id=did)).first()
    job = s.execute(
        select(receipt_signing_jobs).filter_by(disaster_id=scope, delivery_id=did)
    ).first()
    task = s.execute(
        select(assignments).filter_by(disaster_id=scope, assignment_id=rec.assignment_id)
    ).first()
    ast = s.execute(
        select(assignment_states).filter_by(disaster_id=scope, assignment_id=rec.assignment_id)
    ).first()
    return DeliveryDetailView(
        schema_version=1,
        delivery_id=UUID(did),
        event_id=UUID(rec.event_id),
        assignment_id=UUID(rec.assignment_id),
        disaster_id=UUID(scope),
        volunteer_id=UUID(rec.volunteer_id),
        confirmed_by_id=UUID(rec.confirmed_by_id),
        status="duplicate" if dup else "accepted",
        record_status=st.record_status if st else "current",
        business_status="validated",
        evidence_status=st.evidence_status if st else rec.evidence_status_at_commit,
        signature_status=st.signature_status if st else "signature_pending",
        requires_reconciliation=bool(st.requires_reconciliation) if st else False,
        physical_delivery_confirmed=(
            st is not None
            and st.record_status == "current"
            and st.evidence_status == "verified_evidence"
        ),
        reported_at=rec.reported_at,
        received_at=rec.received_at,
        validated_at=d_row.validated_at,
        receipt_id=UUID(st.receipt_id) if (st and st.receipt_id) else None,
        signing_job_id=UUID(job.job_id),
        supersedes_delivery_id=UUID(rec.supersedes_delivery_id)
        if rec.supersedes_delivery_id
        else None,
        superseded_by_delivery_id=UUID(st.superseded_by_delivery_id)
        if (st and st.superseded_by_delivery_id)
        else None,
        items=json.loads(rec.custody_refs_json),
        assignment_lifecycle_status=ast.lifecycle_status if ast else task.status,
        assignment_version=task.version,
    )


def _delivery_fingerprint(
    scope: str,
    assignment_id: str,
    expected_version: int,
    captured_at: datetime,
    resolved_items: list[tuple[object, int]],
    evidence_kind: str,
    evidence_ref: str | None,
) -> str:
    body = {
        "disaster_id": scope,
        "assignment_id": assignment_id,
        "expected_version": expected_version,
        "captured_at": captured_at,
        "evidence_kind": evidence_kind,
        "evidence_ref": evidence_ref,
        "items": sorted(
            [
                {
                    "stock_id": c.stock_id,
                    "resource_id": c.resource_id,
                    "quantity": q,
                    "unit": c.unit,
                }
                for c, q in resolved_items
            ],
            key=lambda x: (x["stock_id"], x["resource_id"], x["unit"]),
        ),
    }
    return hashlib.sha256(canonical_json(body)).hexdigest()


def _resolve_delivery_lines(
    s, scope: str, cust_rows: list, req_items: tuple[DeliveryLineInput, ...]
) -> list[tuple[object, int, str, str]]:
    """Resolve input quantities strictly in resource base units against assignment custody rows."""
    res_map = {
        r.resource_id: (r.name, r.unit)
        for r in s.execute(select(resources).filter_by(disaster_id=scope)).all()
    }
    stk_wh = {
        inv.stock_id: inv.warehouse_id
        for inv in s.execute(
            select(inventory.c.stock_id, inventory.c.warehouse_id).filter_by(disaster_id=scope)
        ).all()
    }
    resolved = []
    seen: set[str] = set()
    for line in req_items:
        matches = [
            c
            for c in cust_rows
            if (not line.stock_id or c.stock_id == str(line.stock_id))
            and (not line.resource_id or c.resource_id == str(line.resource_id))
        ]
        if len(matches) != 1 or matches[0].item_id in seen:
            raise Problem(404 if not matches else 409, "not_found" if not matches else "conflict")
        c = matches[0]
        seen.add(c.item_id)
        r_name, base_unit = res_map[c.resource_id]
        qty = to_base_units(line.quantity, line.unit, base_unit, allow_negative=False)
        resolved.append((c, qty, r_name, stk_wh[c.stock_id]))
    return resolved


def _apply_custody_delivery_and_enqueue_tx(
    s,
    settings: Settings | None,
    scope: str,
    task,
    st_row,
    cust_rows: list,
    resolved: list[tuple[object, int, str, str]],
    *,
    event_id: str,
    actor,
    reported_at: str,
    received_at: str,
    at: str,
    fp: str,
    evidence_kind: str,
    evidence_ref: str | None,
    evidence_status: str,
    requires_reconciliation: bool,
    original_json: str,
    req_id_for_ledger: str,
    reason: str,
    correlation: UUID,
    supersedes_delivery_id: str | None = None,
    correction_reason: str | None = None,
    expected_version_for_obs: int = 1,
    skip_lifecycle_update: bool = False,
    promote_observation: bool = False,
) -> str:
    """Shared atomic custody deduction, validated delivery record creation, and signing job enqueueing."""
    from backend.inventory_ops import _append_ledger, _update_assignment_lifecycle

    aid = task.assignment_id
    if supersedes_delivery_id is None and actor.role == "volunteer":
        from backend.responders import guard_mission_work

        guard_mission_work(s, scope, aid)
    existing_observation = s.scalar(
        select(delivery_events.c.assignment_id).filter_by(disaster_id=scope, event_id=event_id)
    )
    # Only the explicit confirmation command may promote a stored field observation.
    if existing_observation != (aid if promote_observation else None):
        raise Problem(409, "conflict")
    did = str(uuid4())
    origin: Literal["volunteer", "coordinator"] = (
        "volunteer" if actor.role == "volunteer" else "coordinator"
    )
    custody_refs = []
    wh_ids: list[str] = []

    for c, qty, r_name, wh_id in resolved:
        upd_c = s.execute(
            update(assignment_item_custody)
            .where(
                assignment_item_custody.c.disaster_id == scope,
                assignment_item_custody.c.item_id == c.item_id,
                assignment_item_custody.c.in_transit_qty >= qty,
            )
            .values(
                in_transit_qty=assignment_item_custody.c.in_transit_qty - qty,
                delivered_qty=assignment_item_custody.c.delivered_qty + qty,
                version=assignment_item_custody.c.version + 1,
                updated_at=at,
            )
        )
        if upd_c.rowcount != 1:
            raise Problem(409, "excess_delivery")

        holds = s.execute(
            select(assignment_lot_holds)
            .filter_by(disaster_id=scope, item_id=c.item_id)
            .where(assignment_lot_holds.c.in_transit_qty > 0)
            .order_by(assignment_lot_holds.c.hold_id)
        ).all()
        rem = qty
        for h in holds:
            if rem <= 0:
                break
            tk = min(rem, h.in_transit_qty)
            s.execute(
                update(assignment_lot_holds)
                .filter_by(disaster_id=scope, hold_id=h.hold_id)
                .values(
                    in_transit_qty=assignment_lot_holds.c.in_transit_qty - tk,
                    delivered_qty=assignment_lot_holds.c.delivered_qty + tk,
                    version=assignment_lot_holds.c.version + 1,
                    updated_at=at,
                )
            )
            rem -= tk

        inv_row = s.execute(
            select(inventory).filter_by(disaster_id=scope, stock_id=c.stock_id)
        ).first()
        _append_ledger(
            s,
            scope,
            request_id=req_id_for_ledger,
            stock_id=c.stock_id,
            lot_id=holds[0].lot_id if len(holds) == 1 else None,
            kind="deliver_custody",
            v2_kind=None,
            qty=qty,
            delta_on_hand=0,
            delta_reserved=0,
            delta_in_transit=-qty,
            delta_delivered=qty,
            on_hand_after=inv_row.on_hand,
            reserved_after=inv_row.reserved,
            stock_version=inv_row.version,
            actor_id=actor.user,
            actor_origin=origin,
            reason=reason,
            reference_kind="assignment",
            reference_id=aid,
            at=at,
        )
        wh_ids.append(wh_id)
        custody_refs.append(
            {
                "custody_item_id": c.item_id,
                "stock_id": c.stock_id,
                "warehouse_id": wh_id,
                "resource_id": c.resource_id,
                "resource_name": r_name,
                "quantity": qty,
                "unit": c.unit,
            }
        )

    if not skip_lifecycle_update:
        updated_cust = s.execute(
            select(assignment_item_custody).filter_by(disaster_id=scope, assignment_id=aid)
        ).all()
        if all(
            x.reserved_qty == 0
            and x.in_transit_qty == 0
            and x.returned_qty == 0
            and x.reconciled_loss_qty == 0
            for x in updated_cust
        ):
            new_life, v2_st = "fully_delivered", "completed"
        elif all(x.reserved_qty == 0 and x.in_transit_qty == 0 for x in updated_cust):
            new_life, v2_st = "partially_delivered", "completed"
        else:
            new_life, v2_st = "partially_delivered", "dispatched"
        _update_assignment_lifecycle(s, scope, aid, task.version, v2_st, new_life, at)

    # Ensure backing observation record exists BEFORE inserting deliveries (FK event_id -> delivery_observations).
    if not promote_observation:
        s.execute(
            delivery_events.insert().values(
                disaster_id=scope,
                event_id=event_id,
                assignment_id=aid,
                user_id=actor.user,
                original_json=original_json,
                captured_at=reported_at,
                received_at=received_at,
            )
        )
        s.execute(
            reviews.insert().values(
                disaster_id=scope,
                event_id=event_id,
                reason="assisted" if actor.role == "coordinator" else "owner",
                recovery_reason=None,
            )
        )
        s.execute(
            delivery_observation_records.insert().values(
                disaster_id=scope,
                event_id=event_id,
                fingerprint=fp,
                captured_at=reported_at,
                received_at=received_at,
                reporter_id=actor.user,
                assignment_id=aid,
                expected_version=expected_version_for_obs,
                evidence_kind=evidence_kind,
                evidence_summary=evidence_ref,
                items_json=json.dumps(
                    [
                        {
                            "resource_id": r["resource_id"],
                            "quantity": r["quantity"],
                            "unit": r["unit"],
                        }
                        for r in custody_refs
                    ],
                    sort_keys=True,
                ),
            )
        )

    validated_summary = json.dumps(
        [
            {"resource_id": r["resource_id"], "quantity": r["quantity"], "unit": r["unit"]}
            for r in custody_refs
        ],
        sort_keys=True,
    )
    wh_unique = list(dict.fromkeys(wh_ids))
    s.execute(
        deliveries.insert().values(
            disaster_id=scope,
            delivery_id=did,
            event_id=event_id,
            validated_at=at,
            validated_items_json=validated_summary,
            user_id=actor.user,
        )
    )
    if not promote_observation:
        s.execute(
            delivery_observation_states.insert().values(
                disaster_id=scope,
                event_id=event_id,
                business_status="validated",
                evidence_status=evidence_status,
                requires_reconciliation=int(requires_reconciliation),
                review_reasons_json=json.dumps([reason] if reason else []),
                delivery_id=did,
                version=1,
                updated_at=at,
            )
        )
    else:
        obs_st = s.execute(
            select(delivery_observation_states).filter_by(disaster_id=scope, event_id=event_id)
        ).first()
        if obs_st:
            s.execute(
                update(delivery_observation_states)
                .filter_by(disaster_id=scope, event_id=event_id, version=obs_st.version)
                .values(
                    business_status="reconciled" if requires_reconciliation else "validated",
                    delivery_id=did,
                    requires_reconciliation=int(requires_reconciliation),
                    version=obs_st.version + 1,
                    updated_at=at,
                )
            )
    s.execute(
        delivery_records.insert().values(
            disaster_id=scope,
            delivery_id=did,
            event_id=event_id,
            assignment_id=aid,
            warehouse_id=wh_unique[0] if len(wh_unique) == 1 else None,
            volunteer_id=task.user_id,
            confirmed_by_id=actor.user,
            payload_fingerprint=fp,
            reported_at=reported_at,
            received_at=received_at,
            validated_at=at,
            custody_refs_json=json.dumps(custody_refs, sort_keys=True),
            evidence_status_at_commit=evidence_status,
            supersedes_delivery_id=supersedes_delivery_id,
            correction_reason=correction_reason,
        )
    )
    s.execute(
        delivery_states.insert().values(
            disaster_id=scope,
            delivery_id=did,
            record_status="current",
            superseded_by_delivery_id=None,
            signature_status="signature_pending",
            receipt_id=None,
            evidence_status=evidence_status,
            requires_reconciliation=int(requires_reconciliation),
            version=1,
            updated_at=at,
        )
    )
    job_id = str(uuid4())
    s.execute(
        receipt_signing_jobs.insert().values(
            disaster_id=scope,
            job_id=job_id,
            delivery_id=did,
            status="pending",
            attempt_count=0,
            max_attempts=settings.max_attempts if settings else 5,
            next_retry_at=at,
            lease_until=None,
            claim_version=0,
            worker_id=None,
            last_error_code=None,
            created_at=at,
            completed_at=None,
        )
    )
    trace(s, scope, "delivery.confirmed", did, correlation, actor.user)
    return did


def _authorize_delivery_actor_and_task(
    s, scope: str, aid: str, actor, *, expected_version: int, reconcile: bool, reason: str | None
):
    task = s.execute(select(assignments).filter_by(disaster_id=scope, assignment_id=aid)).first()
    if not task:
        raise Problem(404, "not_found")
    st_row = s.execute(
        select(assignment_states).filter_by(disaster_id=scope, assignment_id=aid)
    ).first()
    if not st_row:
        raise Problem(409, "invalid_transition")

    if actor.role == "volunteer":
        if task.user_id != actor.user:
            was_reassigned = s.scalar(
                select(changes.c.request_id).filter_by(
                    disaster_id=scope, assignment_id=aid, old_user=actor.user
                )
            )
            if was_reassigned:
                raise Problem(409, "assignment_reassigned_reconciliation_required")
            raise Problem(404, "not_found")
        if task.version != expected_version:
            raise Problem(409, "stale_version")
        if st_row.lifecycle_status not in ("picked_up", "in_transit", "partially_delivered"):
            raise Problem(409, "invalid_transition")
    else:
        if task.version != expected_version:
            raise Problem(409, "stale_version")
        if st_row.lifecycle_status in ("reconciliation_required",):
            if not reconcile or not reason:
                raise Problem(409, "reconciliation_required")
        elif st_row.lifecycle_status not in ("picked_up", "in_transit", "partially_delivered"):
            raise Problem(409, "invalid_transition")
        if task.user_id != actor.user and not reason:
            raise Problem(409, "reconciliation_reason_required")
    return task, st_row


def confirm_delivery(
    engine,
    settings: Settings,
    scope: str,
    identity,
    item: DeliveryConfirmRequest,
    correlation: UUID,
) -> DeliveryDetailView:
    """Confirm a validated delivery atomically with custody deduction and persistent signing job."""
    ev_id = str(item.event_id)
    aid = str(item.assignment_id)
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        # Check idempotent replay BEFORE live version checks for lost-ack recovery!
        cust_all = s.execute(
            select(assignment_item_custody)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .order_by(assignment_item_custody.c.item_id)
        ).all()
        if not cust_all:
            if not s.scalar(
                select(assignments.c.assignment_id).filter_by(disaster_id=scope, assignment_id=aid)
            ):
                raise Problem(404, "not_found")
            raise Problem(409, "conflict")
        res_units = {
            r.resource_id: r.unit
            for r in s.execute(select(resources).filter_by(disaster_id=scope)).all()
        }
        inv_res = {
            inv.stock_id: inv.resource_id
            for inv in s.execute(
                select(inventory.c.stock_id, inventory.c.resource_id).filter_by(disaster_id=scope)
            ).all()
        }

        # Attach unit and resource_id onto custody rows consistently for fingerprinting
        class _CustProxy:
            def __init__(self, c):
                self._c = c
                self.item_id = c.item_id
                self.stock_id = c.stock_id
                self.resource_id = inv_res[c.stock_id]
                self.unit = res_units[self.resource_id]

        resolved_fp = _resolve_delivery_lines(
            s, scope, [_CustProxy(c) for c in cust_all], item.items
        )
        fp = _delivery_fingerprint(
            scope,
            aid,
            item.expected_version,
            item.captured_at,
            [(c, q) for c, q, _, _ in resolved_fp],
            item.evidence_kind,
            item.evidence_ref,
        )

        existing = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        if existing:
            if (existing.confirmed_by_id, existing.payload_fingerprint) != (actor.user, fp):
                raise Problem(409, "conflict")
            # Older hashes cover the normalized stock lines but omit these audit fields.
            original = json.loads(
                s.scalar(
                    select(delivery_events.c.original_json).filter_by(
                        disaster_id=scope, event_id=ev_id
                    )
                )
            )
            if "reconcile_assignment_change" not in original:
                raise Problem(409, "conflict")
            prior = DeliveryConfirmRequest.model_validate(original)
            for field in ("location", "reconcile_assignment_change", "reason"):
                if getattr(prior, field) != getattr(item, field):
                    raise Problem(409, "conflict")
            return _delivery_detail_tx(s, scope, existing.delivery_id, dup=True)

        task, st_row = _authorize_delivery_and_load(
            s,
            scope,
            aid,
            actor,
            expected_version=item.expected_version,
            reconcile=item.reconcile_assignment_change,
            reason=item.reason,
        )
        at = stamp(now())
        ev_status = "submitted" if item.evidence_kind == "none" else "needs_review"
        did = _apply_custody_delivery_and_enqueue_tx(
            s,
            settings,
            scope,
            task,
            st_row,
            cust_all,
            resolved_fp,
            event_id=ev_id,
            actor=actor,
            reported_at=stamp(item.captured_at),
            received_at=at,
            at=at,
            fp=fp,
            evidence_kind=item.evidence_kind,
            evidence_ref=item.evidence_ref,
            evidence_status=ev_status,
            requires_reconciliation=False,
            original_json=item.model_dump_json(),
            req_id_for_ledger=ev_id,
            reason=item.reason or "delivery_confirmed",
            correlation=correlation,
            expected_version_for_obs=item.expected_version,
        )
        return _delivery_detail_tx(s, scope, did, dup=False)


def _authorize_delivery_and_load(
    s, scope: str, aid: str, actor, *, expected_version: int, reconcile: bool, reason: str | None
):
    return _authorize_delivery_actor_and_task(
        s, scope, aid, actor, expected_version=expected_version, reconcile=reconcile, reason=reason
    )


def confirm_observed_delivery(
    engine,
    settings: Settings,
    scope: str,
    event_id: UUID,
    identity,
    item: ConfirmObservationRequest,
    correlation: UUID,
) -> DeliveryDetailView:
    """Validate and apply an already-recorded offline delivery observation into inventory custody + signing queue."""
    ev_id = str(event_id)
    req_id = str(item.request_id)
    with write(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        existing = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        prior_cmd = s.execute(
            select(commands).filter_by(disaster_id=scope, request_id=req_id)
        ).first()
        fingerprint = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()
        if existing or prior_cmd:
            if (
                existing
                and prior_cmd
                and (
                    prior_cmd.user_id,
                    prior_cmd.entity_id,
                    prior_cmd.action,
                    prior_cmd.fingerprint,
                )
                == (actor.user, ev_id, "delivery.confirm_observed", fingerprint)
            ):
                return _delivery_detail_tx(s, scope, existing.delivery_id, dup=True)
            raise Problem(409, "conflict")

        obs_row = s.execute(
            select(delivery_events).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        if not obs_row:
            raise Problem(404, "not_found")
        obs_rec = s.execute(
            select(delivery_observation_records).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        obs_st = s.execute(
            select(delivery_observation_states).filter_by(disaster_id=scope, event_id=ev_id)
        ).first()
        rev = s.execute(select(reviews).filter_by(disaster_id=scope, event_id=ev_id)).first()
        dec = s.execute(select(decisions).filter_by(disaster_id=scope, event_id=ev_id)).first()

        if dec and dec.decision == "rejected":
            raise Problem(409, "evidence_rejected")
        parsed = Observation.model_validate_json(obs_row.original_json)
        aid = obs_row.assignment_id
        exp_ver = item.expected_assignment_version or parsed.expected_version

        task, st_row = _authorize_delivery_actor_and_task(
            s,
            scope,
            aid,
            actor,
            expected_version=exp_ver,
            reconcile=item.reconcile_assignment_change,
            reason=item.reason,
        )
        if rev and rev.reason in ("assignment_changed", "assisted") and actor.role != "coordinator":
            raise Problem(409, "assignment_reassigned_reconciliation_required")
        if (
            rev
            and rev.reason in ("assignment_changed", "assisted")
            and not (item.reconcile_assignment_change and item.reason)
        ):
            raise Problem(409, "reconciliation_required")

        cust_all = s.execute(
            select(assignment_item_custody)
            .filter_by(disaster_id=scope, assignment_id=aid)
            .order_by(assignment_item_custody.c.item_id)
        ).all()
        if not cust_all:
            raise Problem(409, "conflict")
        res_units = {
            r.resource_id: r.unit
            for r in s.execute(select(resources).filter_by(disaster_id=scope)).all()
        }
        inv_res = {
            inv.stock_id: inv.resource_id
            for inv in s.execute(
                select(inventory.c.stock_id, inventory.c.resource_id).filter_by(disaster_id=scope)
            ).all()
        }

        class _CustProxy:
            def __init__(self, c):
                self._c = c
                self.item_id = c.item_id
                self.stock_id = c.stock_id
                self.resource_id = inv_res[c.stock_id]
                self.unit = res_units[self.resource_id]

        line_inputs = tuple(
            DeliveryLineInput(resource_id=ln.resource_id, quantity=ln.quantity, unit=ln.unit)
            for ln in parsed.items
        )
        resolved = _resolve_delivery_lines(s, scope, [_CustProxy(c) for c in cust_all], line_inputs)
        fp = (
            obs_rec.fingerprint
            if obs_rec
            else _delivery_fingerprint(
                scope,
                aid,
                exp_ver,
                parsed.captured_at,
                [(c, q) for c, q, _, _ in resolved],
                parsed.evidence_kind,
                parsed.evidence_ref,
            )
        )
        at = stamp(now())
        ev_status = (
            dec.decision
            if dec
            else (
                obs_st.evidence_status
                if obs_st
                else ("submitted" if rev and rev.reason == "owner" else "needs_review")
            )
        )
        reconciled = bool(rev and rev.reason in ("assignment_changed", "assisted"))
        did = _apply_custody_delivery_and_enqueue_tx(
            s,
            settings,
            scope,
            task,
            st_row,
            cust_all,
            resolved,
            event_id=ev_id,
            actor=actor,
            reported_at=stamp(parsed.captured_at),
            received_at=obs_row.received_at,
            at=at,
            fp=fp,
            evidence_kind=parsed.evidence_kind,
            evidence_ref=parsed.evidence_ref,
            evidence_status=ev_status,
            requires_reconciliation=reconciled,
            original_json=obs_row.original_json,
            req_id_for_ledger=req_id,
            reason=item.reason or "observed_delivery_confirmed",
            correlation=correlation,
            expected_version_for_obs=parsed.expected_version,
            promote_observation=True,
        )
        view = _delivery_detail_tx(s, scope, did, dup=False)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=ev_id,
                action="delivery.confirm_observed",
                fingerprint=fingerprint,
                result_json=view.model_dump_json(),
            )
        )
        return view


def correct_or_reverse_delivery(
    engine,
    settings: Settings,
    scope: str,
    delivery_id: UUID,
    identity,
    item: DeliveryCorrectionRequest,
    correlation: UUID,
) -> DeliveryDetailView:
    """Reverse or replace a committed delivery with compensating movements while preserving immutable history."""
    from backend.inventory_ops import _append_ledger, _update_assignment_lifecycle

    old_did = str(delivery_id)
    req_id = str(item.request_id)
    fp = hashlib.sha256(canonical_json(item.model_dump(mode="json"))).hexdigest()
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                old_did,
                "delivery.corrected",
                fp,
            ):
                raise Problem(409, "conflict")
            return DeliveryDetailView.model_validate_json(prior.result_json)

        old_rec = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, delivery_id=old_did)
        ).first()
        old_st = s.execute(
            select(delivery_states).filter_by(disaster_id=scope, delivery_id=old_did)
        ).first()
        if not old_rec or not old_st:
            raise Problem(404, "not_found")
        if old_st.record_status != "current":
            raise Problem(409, "already_superseded")

        aid = old_rec.assignment_id
        task = s.execute(
            select(assignments).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        ast = s.execute(
            select(assignment_states).filter_by(disaster_id=scope, assignment_id=aid)
        ).first()
        if task.version != item.expected_assignment_version:
            raise Problem(409, "stale_version")

        at = stamp(now())
        old_items = json.loads(old_rec.custody_refs_json)
        compensating = []
        # Compensate previous delivery quantities safely back into in_transit_qty (never deleting history).
        for entry in old_items:
            qty = int(entry["quantity"])
            upd = s.execute(
                update(assignment_item_custody)
                .where(
                    assignment_item_custody.c.disaster_id == scope,
                    assignment_item_custody.c.item_id == entry["custody_item_id"],
                    assignment_item_custody.c.delivered_qty >= qty,
                )
                .values(
                    delivered_qty=assignment_item_custody.c.delivered_qty - qty,
                    in_transit_qty=assignment_item_custody.c.in_transit_qty + qty,
                    version=assignment_item_custody.c.version + 1,
                    updated_at=at,
                )
            )
            if upd.rowcount != 1:
                raise Problem(409, "conflict")
            holds = s.execute(
                select(assignment_lot_holds)
                .filter_by(disaster_id=scope, item_id=entry["custody_item_id"])
                .where(assignment_lot_holds.c.delivered_qty > 0)
                .order_by(assignment_lot_holds.c.hold_id)
            ).all()
            rem = qty
            for h in holds:
                if rem <= 0:
                    break
                tk = min(rem, h.delivered_qty)
                s.execute(
                    update(assignment_lot_holds)
                    .filter_by(disaster_id=scope, hold_id=h.hold_id)
                    .values(
                        delivered_qty=assignment_lot_holds.c.delivered_qty - tk,
                        in_transit_qty=assignment_lot_holds.c.in_transit_qty + tk,
                        version=assignment_lot_holds.c.version + 1,
                        updated_at=at,
                    )
                )
                rem -= tk
            inv_row = s.execute(
                select(inventory).filter_by(disaster_id=scope, stock_id=entry["stock_id"])
            ).first()
            _append_ledger(
                s,
                scope,
                request_id=f"{req_id}:rev:{entry['custody_item_id']}",
                stock_id=entry["stock_id"],
                lot_id=holds[0].lot_id if len(holds) == 1 else None,
                kind="count_adjustment",
                v2_kind=None,
                qty=qty,
                delta_on_hand=0,
                delta_reserved=0,
                delta_in_transit=qty,
                delta_delivered=-qty,
                on_hand_after=inv_row.on_hand,
                reserved_after=inv_row.reserved,
                stock_version=inv_row.version,
                actor_id=actor.user,
                actor_origin="coordinator",
                reason=f"delivery_reversal: {item.reason}",
                reference_kind="assignment",
                reference_id=aid,
                at=at,
            )
            compensating.append(
                {
                    "custody_item_id": entry["custody_item_id"],
                    "stock_id": entry["stock_id"],
                    "reversed_qty": qty,
                    "unit": entry["unit"],
                }
            )

        new_did = None
        if item.action_kind == "correct":
            cust_all = s.execute(
                select(assignment_item_custody)
                .filter_by(disaster_id=scope, assignment_id=aid)
                .order_by(assignment_item_custody.c.item_id)
            ).all()
            res_units = {
                r.resource_id: r.unit
                for r in s.execute(select(resources).filter_by(disaster_id=scope)).all()
            }
            inv_res = {
                inv.stock_id: inv.resource_id
                for inv in s.execute(
                    select(inventory.c.stock_id, inventory.c.resource_id).filter_by(
                        disaster_id=scope
                    )
                ).all()
            }

            class _CustProxy:
                def __init__(self, c):
                    self._c = c
                    self.item_id = c.item_id
                    self.stock_id = c.stock_id
                    self.resource_id = inv_res[c.stock_id]
                    self.unit = res_units[self.resource_id]

            resolved_rep = _resolve_delivery_lines(
                s, scope, [_CustProxy(c) for c in cust_all], item.replacement_items
            )
            cap_dt = item.captured_at or datetime.fromisoformat(old_rec.reported_at)
            new_ev = str(uuid4())
            rep_fp = _delivery_fingerprint(
                scope,
                aid,
                task.version,
                cap_dt,
                [(c, q) for c, q, _, _ in resolved_rep],
                "reconciliation",
                old_did,
            )
            new_did = _apply_custody_delivery_and_enqueue_tx(
                s,
                settings,
                scope,
                task,
                ast,
                cust_all,
                resolved_rep,
                event_id=new_ev,
                actor=actor,
                reported_at=stamp(cap_dt),
                received_at=at,
                at=at,
                fp=rep_fp,
                evidence_kind="reconciliation",
                evidence_ref=old_did,
                evidence_status="needs_review",
                requires_reconciliation=False,
                original_json=item.model_dump_json(),
                req_id_for_ledger=f"{req_id}:rep",
                reason=f"delivery_correction: {item.reason}",
                correlation=correlation,
                supersedes_delivery_id=old_did,
                correction_reason=item.reason,
                expected_version_for_obs=task.version,
            )
            new_st_label = "superseded"
        else:
            updated_cust = s.execute(
                select(assignment_item_custody).filter_by(disaster_id=scope, assignment_id=aid)
            ).all()
            any_deliv = any(c.delivered_qty > 0 for c in updated_cust)
            new_life = "partially_delivered" if any_deliv else "in_transit"
            _update_assignment_lifecycle(
                s, scope, aid, task.version, "dispatched", new_life, at, reason=item.reason
            )
            new_st_label = "corrected"

        s.execute(
            update(delivery_states)
            .filter_by(disaster_id=scope, delivery_id=old_did, version=old_st.version)
            .values(
                record_status=new_st_label,
                superseded_by_delivery_id=new_did,
                version=old_st.version + 1,
                updated_at=at,
            )
        )
        s.execute(
            delivery_corrections.insert().values(
                disaster_id=scope,
                correction_id=str(uuid4()),
                request_id=req_id,
                original_delivery_id=old_did,
                superseding_delivery_id=new_did,
                original_receipt_id=old_st.receipt_id,
                superseding_receipt_id=None,
                actor_id=actor.user,
                action_kind=item.action_kind,
                reason=item.reason,
                compensating_movements_json=json.dumps(compensating, sort_keys=True),
                recorded_at=at,
            )
        )
        trace(
            s,
            scope,
            f"delivery.{item.action_kind}",
            old_did,
            correlation,
            actor.user,
        )
        result_view = _delivery_detail_tx(s, scope, new_did or old_did, dup=False)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=old_did,
                action="delivery.corrected",
                fingerprint=fp,
                result_json=result_view.model_dump_json(),
            )
        )
        return result_view


def get_delivery_detail(engine, scope: str, delivery_id: UUID, identity) -> DeliveryDetailView:
    did = str(delivery_id)
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator")
        rec = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, delivery_id=did)
        ).first()
        if not rec:
            raise Problem(404, "not_found")
        if actor.role == "volunteer" and rec.volunteer_id != actor.user:
            raise Problem(404, "not_found")
        return _delivery_detail_tx(s, scope, did, dup=False)


def get_signed_receipt(engine, scope: str, receipt_id: UUID, identity) -> SignedReceiptView:
    rid = str(receipt_id)
    with reading(engine) as s:
        actor = authorize(s, scope, identity, "volunteer", "coordinator", "administrator")
        rec_row = s.execute(
            select(receipt_records).filter_by(disaster_id=scope, receipt_id=rid)
        ).first()
        if not rec_row:
            raise Problem(404, "not_found")
        d_rec = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, delivery_id=rec_row.delivery_id)
        ).first()
        if actor.role == "volunteer" and d_rec.volunteer_id != actor.user:
            raise Problem(404, "not_found")
        st_row = s.execute(
            select(delivery_states).filter_by(disaster_id=scope, delivery_id=rec_row.delivery_id)
        ).first()
        key_row = s.execute(
            select(signing_key_metadata).filter_by(disaster_id=scope, key_id=rec_row.key_id)
        ).first()

        # Reconstruct canonical Payload and verify live status safely without mutating DB.
        from backend.trust_ops import ReceiptLine, ReceiptPayload, VerifyReceiptRequest

        wh_ids = sorted(
            {UUID(entry["warehouse_id"]) for entry in json.loads(d_rec.custody_refs_json)},
            key=str,
        )
        cust_refs = sorted(
            {UUID(entry["custody_item_id"]) for entry in json.loads(d_rec.custody_refs_json)},
            key=str,
        )
        items = [
            ReceiptLine(
                resource_id=UUID(entry["resource_id"]),
                resource_name=entry["resource_name"],
                stock_id=UUID(entry["stock_id"]),
                quantity=int(entry["quantity"]),
                unit=entry["unit"],
            )
            for entry in json.loads(d_rec.custody_refs_json)
        ]
        sup_deliv = UUID(d_rec.supersedes_delivery_id) if d_rec.supersedes_delivery_id else None
        sup_rec = UUID(rec_row.supersedes_receipt_id) if rec_row.supersedes_receipt_id else None
        payload = ReceiptPayload(
            receipt_schema_version=1,
            receipt_id=UUID(rid),
            delivery_id=UUID(rec_row.delivery_id),
            event_id=UUID(rec_row.event_id),
            assignment_id=UUID(rec_row.assignment_id),
            disaster_id=UUID(scope),
            warehouse_ids=tuple(wh_ids),
            custody_refs=tuple(cust_refs),
            volunteer_id=UUID(d_rec.volunteer_id),
            attestation_type="server_attested",
            issuer_id=key_row.issuer_id if key_row else "resilinet-server",
            key_id=UUID(rec_row.key_id),
            items=tuple(items),
            reported_at=datetime.fromisoformat(d_rec.reported_at),
            recorded_at=datetime.fromisoformat(d_rec.validated_at),
            issued_at=datetime.fromisoformat(rec_row.issued_at),
            supersedes_delivery_id=sup_deliv,
            supersedes_receipt_id=sup_rec,
        )
        # Ensure exact payload_b64 stored matches
        payload_b64 = _b64u_encode(rec_row.payload_json.encode("utf-8"))
        # Read warnings cleanly via verify_receipt outside nested session? Build via reading cleanly or return fields.
    ver = verify_receipt(
        engine,
        VerifyReceiptRequest(
            schema_version=1, receipt=payload, signature_b64=rec_row.signature_b64
        ),
    )
    return SignedReceiptView(
        schema_version=1,
        receipt=payload,
        signature_b64=rec_row.signature_b64,
        payload_b64=payload_b64,
        payload_sha256=rec_row.payload_sha256,
        canonical_format="rfc8785",
        signature_encoding="base64url",
        attestation_type="server_attested",
        record_status=st_row.record_status if st_row else "current",
        physical_delivery_evidence_status=ver.physical_delivery_evidence_status,
        physical_delivery_confirmed=ver.physical_delivery_confirmed,
        key_status=ver.key_status,
        warnings=ver.warnings,
    )


def process_pending_receipts(engine, settings: Settings, scope: str, identity) -> dict:
    """Authorized coordinator/administrator trigger to drain due receipt-signing jobs."""
    with reading(engine) as s:
        authorize(s, scope, identity, "coordinator", "administrator")
    processed = 0
    while processed < 50:
        if not process_one_receipt(engine, settings, f"api-worker-{uuid4().hex[:8]}"):
            break
        processed += 1
    with reading(engine) as s:
        rem = (
            s.execute(select(receipt_signing_jobs.c.status).filter_by(disaster_id=scope))
            .scalars()
            .all()
        )
    return {
        "schema_version": 1,
        "processed": processed,
        "pending": sum(1 for st in rem if st == "pending"),
        "retryable_failure": sum(1 for st in rem if st == "retryable_failure"),
        "manual_review": sum(1 for st in rem if st == "manual_review"),
        "completed": sum(1 for st in rem if st == "completed"),
    }
