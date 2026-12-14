"""Read-only diagnostics. An entity can have multiple independent discrepancies."""

import json
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import literal_column, select, text

from backend.dashboard import DEMAND
from backend.incidents import CLOSED, NEXT
from backend.persistence.db import TABLES, now, stamp
from backend.router import errors
from backend.schemas import V1
from backend.security import Required, authorize, reading
from backend.trust_ops import VerifyReceiptRequest, verify_in_snapshot

router = APIRouter(responses=errors)

# All predicates use composite operation keys, even for UUIDs.
CHECKS = {
    "intake": """
    select r.event_id from reports r left join sos_events e using(disaster_id,event_id)
    where r.disaster_id=:d and (e.event_id is null or not exists
      (select 1 from jobs j where j.disaster_id=:d and j.event_id=r.event_id and input_version=1)
      or (select count(*) from audit_events a where a.disaster_id=:d
      and entity_id=r.event_id and action in ('sos.accepted','sos.correction'))<>1)
    """,
    "missing_report": """select e.event_id from sos_events e left join reports r using(disaster_id,event_id)
    where e.disaster_id=:d and r.event_id is null""",
    "orphan_job": """select j.job_id from jobs j left join reports r using(disaster_id,event_id)
    where j.disaster_id=:d and r.event_id is null""",
    "missing_link_job": """select l.event_id from report_links l where l.disaster_id=:d and not exists
    (select 1 from jobs where disaster_id=:d and event_id=l.event_id and input_version=l.version+1)""",
    "duplicate_processing": """select event_id from jobs where disaster_id=:d
    group by event_id,input_version,job_type having count(*)>1""",
    "processing_effect": """select j.job_id from jobs j left join report_analyses a using(disaster_id,job_id)
    where j.disaster_id=:d and (j.status='completed')<>(a.job_id is not null)""",
    "expired_lease": """select job_id from jobs where disaster_id=:d and status='processing'
    and (lease_until is null or lease_until<=:at) union all select job_id from receipt_signing_jobs
    where disaster_id=:d and status='processing' and (lease_until is null or lease_until<=:at)""",
    "incident_link": """select l.event_id from report_links l left join incidents i using(disaster_id,incident_id)
    left join reports r using(disaster_id,event_id) where l.disaster_id=:d and (r.event_id is null
    or (l.incident_id is not null and i.incident_id is null))""",
    "assignment": """select a.assignment_id from assignments a left join incidents i using(disaster_id,incident_id)
    left join memberships m using(disaster_id,user_id) left join allocation_plans p using(disaster_id,plan_id)
    where a.disaster_id=:d and (i.incident_id is null or m.user_id is null or p.plan_id is null)""",
    "assignment_items": """select s.assignment_id from assignment_states s
    left join assignments a using(disaster_id,assignment_id)
    left join assignment_item_custody c using(disaster_id,assignment_id)
    where s.disaster_id=:d and (a.assignment_id is null or c.item_id is null or
    (s.lifecycle_status in ('cancelled','failed','fully_delivered','returned')
     and c.reserved_qty+c.in_transit_qty<>0))""",
    "custody": """select c.item_id from assignment_item_custody c left join assignment_items i
    using(disaster_id,assignment_id,item_id,stock_id) where c.disaster_id=:d and
    (i.item_id is null or c.authorized_qty<>i.quantity or
    c.reserved_qty+c.picked_up_qty>c.authorized_qty or
    c.picked_up_qty<>c.in_transit_qty+c.delivered_qty+c.returned_qty+c.reconciled_loss_qty)""",
    "lot_holds": """select c.item_id from assignment_item_custody c left join assignment_lot_holds h
    using(disaster_id,item_id,assignment_id) where c.disaster_id=:d group by c.item_id
    having coalesce(sum(h.reserved_qty),0)<>c.reserved_qty or
    coalesce(sum(h.picked_up_qty),0)<>c.picked_up_qty or
    coalesce(sum(h.in_transit_qty),0)<>c.in_transit_qty or
    coalesce(sum(h.delivered_qty),0)<>c.delivered_qty""",
    "lot_balance": """select i.stock_id from inventory i join stock_lots l using(disaster_id,stock_id)
    where i.disaster_id=:d group by i.stock_id having sum(l.on_hand)<>i.on_hand or
    sum(l.reserved)<>i.reserved or max(l.reserved-l.on_hand)>0""",
    "reservation": """select i.stock_id from inventory i left join assignment_item_custody c
    using(disaster_id,stock_id) where i.disaster_id=:d group by i.stock_id having
    i.reserved>i.on_hand or i.reserved<>coalesce(sum(c.reserved_qty),0)""",
    "ledger": """with l as (select stock_id,sum(delta_on_hand) hand,sum(delta_reserved) held,
    sum(delta_in_transit) transit,sum(delta_delivered) delivered,max(stock_version) ver
    from stock_ledger where disaster_id=:d group by stock_id),
    c as (select stock_id,sum(in_transit_qty) transit,sum(delivered_qty) delivered
    from assignment_item_custody where disaster_id=:d group by stock_id)
    select i.stock_id from inventory i left join l using(stock_id) left join c using(stock_id)
    where i.disaster_id=:d and (i.on_hand<>coalesce(l.hand,0) or i.reserved<>coalesce(l.held,0)
    or coalesce(c.transit,0)<>coalesce(l.transit,0) or coalesce(c.delivered,0)<>coalesce(l.delivered,0)
    or i.version<>coalesce(l.ver,1))""",
    "overcommit": f"""select incident_id from ({DEMAND}) where reserved+in_transit+delivered>confirmed""",
    "obsolete_route": """select s.assignment_id from assignment_route_states s
    left join road_graphs g using(disaster_id)
    left join route_records r on s.disaster_id=r.disaster_id and s.current_route_id=r.route_id
    where s.disaster_id=:d and s.status='feasible' and (g.graph_id is null or r.route_id is null
    or s.graph_version<>g.graph_version or s.hazard_version<>g.hazard_version
    or r.assignment_id<>s.assignment_id or r.status<>'feasible' or r.route_version<>s.route_version
    or r.graph_version<>g.graph_version or r.hazard_version<>g.hazard_version
    or r.from_node_id<>s.from_node_id or r.to_node_id<>s.to_node_id or r.transport_mode<>s.transport_mode)""",
    "signing": """select d.delivery_id from delivery_records d
    left join delivery_states s using(disaster_id,delivery_id)
    left join receipt_signing_jobs j using(disaster_id,delivery_id)
    left join receipt_records r using(disaster_id,delivery_id)
    left join assignments a using(disaster_id,assignment_id)
    where d.disaster_id=:d and (a.assignment_id is null or s.delivery_id is null or j.job_id is null
    or (s.signature_status='signed')<>(r.receipt_id is not null)
    or (j.status='completed')<>(r.receipt_id is not null) or r.receipt_id is not s.receipt_id)""",
    "receipt_link": """select r.receipt_id from receipt_records r left join delivery_records d
    using(disaster_id,delivery_id,assignment_id,event_id) where r.disaster_id=:d and d.delivery_id is null""",
    "key_registry": """select k.key_id from signing_key_metadata k left join trusted_keys t
    using(disaster_id,key_id) where k.disaster_id=:d and (t.key_id is null or k.status<>t.status
    or k.public_key_b64<>t.public_key_b64)""",
    "obsolete_evidence": """select distinct t.incident_id from incident_transitions t
    join json_each(t.evidence_json) e
    join deliveries d on d.disaster_id=t.disaster_id and d.event_id=e.value
    join delivery_states s on s.disaster_id=d.disaster_id and s.delivery_id=d.delivery_id
    where t.disaster_id=:d and t.status in ('partially_fulfilled','resolved')
    and t.version=(select max(version) from incident_transitions
      where disaster_id=:d and incident_id=t.incident_id)
    and s.record_status<>'current'""",
    "transition_actor": """select t.request_id from incident_transitions t
    left join memberships m using(disaster_id,user_id) where t.disaster_id=:d and
    (m.user_id is null or not exists (select 1 from audit_events a where a.disaster_id=:d
    and a.user_id=t.user_id and a.entity_id=t.incident_id and a.action='incident.'||t.status))""",
    "mission_owner": """select m.assignment_id from assignment_mission_states m
    join assignments a using(disaster_id,assignment_id) where m.disaster_id=:d
    and (m.owner_user_id is null or m.owner_user_id<>a.user_id)""",
    "mission_terminal_mismatch": """select m.assignment_id from assignment_mission_states m
    join assignment_states s using(disaster_id,assignment_id) where m.disaster_id=:d and
    ((s.lifecycle_status='fully_delivered' and m.mission_status<>'completed') or
     (s.lifecycle_status in ('cancelled','failed','returned') and m.mission_status<>'cancelled'))""",
    "telemetry_window_bounds": """select user_id from responder_telemetry_events
    where disaster_id=:d group by user_id having count(*)>50""",
    "sharing_stopped_missing_ts": """select user_id from responder_profiles
    where disaster_id=:d and sharing_status='stopped' and sharing_stopped_at is null""",
    "telemetry_future_observed": """select event_id from responder_telemetry_events
    where disaster_id=:d and julianday(observed_at)-julianday(received_at)>(120.0/86400.0)""",
    "concurrent_active_missions": """select owner_user_id from assignment_mission_states
    where disaster_id=:d and owner_user_id is not null and mission_status in ('acknowledged','en_route','arrived')
    group by owner_user_id having count(*)>1""",
    "active_mission_lock_mismatch": """select r.assignment_id from responder_active_missions r
    left join assignment_mission_states m using(disaster_id,assignment_id)
    where r.disaster_id=:d and (m.assignment_id is null or m.owner_user_id<>r.user_id
    or m.mission_status not in ('acknowledged','en_route','arrived'))""",
}


class Discrepancy(BaseModel):
    code: str
    entity_id: str


class Report(V1):
    disaster_id: UUID
    as_of: str
    total: int
    checked_receipts: int
    discrepancies: list[Discrepancy]
    truncated: bool


def check(s, scope):
    at = stamp(now())
    params = {"d": scope, "at": at}
    issues = []
    count = 0

    def flag(code, key):
        nonlocal count
        count += 1
        if len(issues) < 200:
            issues.append(Discrepancy(code=code, entity_id=str(key)))

    # Inspect legacy imports as well as the current schema. SQLite reports rowids
    # across the whole file. Resolve them only against this operation's own rows.
    broken = {}
    for table, rowid, _, _ in s.execute(text("PRAGMA foreign_key_check")):
        broken.setdefault(table, set()).add(rowid)
    for table in TABLES:
        if table.name not in broken or "disaster_id" not in table.c:
            continue
        pk = next(
            (col for col in table.primary_key if col.name != "disaster_id"), table.c.disaster_id
        )
        for key in s.scalars(
            select(pk).where(
                table.c.disaster_id == scope, literal_column("rowid").in_(broken[table.name])
            )
        ):
            flag("foreign_key:" + table.name, key)

    for code, sql in CHECKS.items():
        for key in s.scalars(text(sql), params):
            flag(code, key)
    previous = {}
    for row in s.execute(
        text("""select * from incident_transitions where disaster_id=:d
            order by incident_id,version"""),
        params,
    ):
        prior = previous.get(row.incident_id, "reported")
        allowed = NEXT.get(prior, set()) | (
            {"cancelled", "manual_review"} if prior not in CLOSED else set()
        )
        if prior != row.previous_state or row.status not in allowed:
            flag("illegal_transition", row.request_id)
        previous[row.incident_id] = row.status
    checked = 0
    for row in s.execute(text("select * from receipt_records where disaster_id=:d"), params):
        checked += 1
        try:
            item = VerifyReceiptRequest(
                schema_version=1,
                receipt=json.loads(row.payload_json),
                signature_b64=row.signature_b64,
            )
            rec = item.receipt
            if any(
                str(getattr(rec, key)) != getattr(row, key)
                for key in (
                    "disaster_id",
                    "receipt_id",
                    "delivery_id",
                    "event_id",
                    "assignment_id",
                    "key_id",
                )
            ):
                flag("receipt_binding", row.receipt_id)
                continue
            result = verify_in_snapshot(s, item)
            if (
                not result.cryptographic_valid
                or not result.trusted_issuer
                or result.record_status in ("unknown_record", "record_mismatch")
            ):
                flag("receipt_trust", row.receipt_id)
        except (ValueError, TypeError, OverflowError):
            flag("malformed_receipt", row.receipt_id)
    return Report(
        schema_version=1,
        disaster_id=scope,
        as_of=at,
        total=count,
        checked_receipts=checked,
        discrepancies=issues,
        truncated=count > len(issues),
    )


@router.get("/api/disasters/{disaster_id}/reconciliation")
def reconcile(disaster_id: UUID, request: Request, identity: Required) -> Report:
    scope = str(disaster_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        request.app.state.limiter.check("reconciliation", scope, 15)
        return check(s, scope)
