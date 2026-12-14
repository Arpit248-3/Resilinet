"""Operation-scoped, bounded projections from one SQLite read transaction."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import text

from backend import responders
from backend.maintenance import DEMO_DISASTER
from backend.persistence.db import now, stamp
from backend.privacy import build_report_preview
from backend.router import errors
from backend.schemas import V1
from backend.security import Required, authorize, reading

router = APIRouter(prefix="/api", responses=errors)


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = 25
    offset: int = 0


class Filter(Page):
    disaster_id: UUID
    limit: Annotated[int, Query(ge=1, le=50)] = 25
    offset: Annotated[int, Query(ge=0, le=100000)] = 0
    since: Annotated[AwareDatetime | None, Query()] = None


class Incident(BaseModel):
    incident_id: UUID
    version: int
    state: str
    reports: int
    confidence_score: float | None
    urgency_score: float | None
    priority_score: float | None
    estimated_people: int | None
    emergency_review: bool | None
    stale: bool
    assessed_at: str | None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    location_status: Literal["reported", "unavailable"] = "unavailable"
    location_observed_at: str | None = None


class Stock(BaseModel):
    warehouse_id: UUID
    warehouse: str
    stock_id: UUID
    resource_id: UUID
    resource: str
    unit: str
    version: int
    on_hand: int
    reserved: int
    available: int
    in_transit: int
    delivered: int


class Zone(BaseModel):
    zone_id: UUID
    name: str
    classification: str | None
    estimated_risk: Literal["urgent", "high", "standard", "routine", "unknown"] | None
    suspected_unmet_demand: bool | None
    outreach_candidate: bool | None
    freshness: str | None
    observed_at: str | None
    computed_at: str | None


class Demand(BaseModel):
    incident_id: UUID
    resource_id: UUID
    unit: str
    confirmed: int
    reserved: int
    in_transit: int
    delivered: int
    outstanding: int
    uncommitted: int


class Report(BaseModel):
    event_id: UUID
    link_version: int
    incident_id: UUID | None
    received_at: str
    late: bool
    processing: str
    assessment_status: Literal["pending", "failed", "available", "unavailable"] = "pending"
    urgency_score: float | None
    confidence_score: float | None
    summary: str | None = None
    needs: list[str] | None = None
    categories: list[str] | None = None
    requires_review: bool | None = None
    emergency_review: bool | None = None
    review_reasons: list[str] | None = None
    zone_id: UUID | None = None
    zone_name: str | None = None
    landmark: str | None = None
    location_status: str = "unavailable"


class Task(BaseModel):
    assignment_id: UUID
    incident_id: UUID
    version: int
    lifecycle_status: str
    mission_status: str = "assigned"
    route: str | None
    route_version: int | None
    volunteer_id: UUID


class Delivery(BaseModel):
    delivery_id: UUID
    assignment_id: UUID
    record_status: str
    signature_status: str
    receipt_id: UUID | None
    evidence_status: str
    requires_reconciliation: bool


class DashboardFreshness(BaseModel):
    snapshot_at: str
    since: str | None = None
    stale_assessments: int
    stale_routes: int
    fresh_responders: int
    stale_responders: int
    last_known_responders: int
    sharing_stopped_responders: int
    unavailable_responders: int


class Dashboard(V1):
    disaster_id: UUID
    mode: Literal["exercise", "operational"]
    as_of: str
    page: Page
    counts: dict[str, int]
    jobs: dict[str, int]
    hazards: dict[str, int]
    signatures: dict[str, int]
    assignments: dict[str, int]
    reports: list[Report]
    incidents: list[Incident]
    demand: list[Demand]
    inventory: list[Stock]
    zones: list[Zone]
    tasks: list[Task]
    deliveries: list[Delivery]
    volunteers: list[UUID]
    responder_positions: list[responders.ResponderPositionView] = Field(default_factory=list)
    freshness: DashboardFreshness | None = None


LINKS = """
select disaster_id,event_id,incident_id,version from report_links l
where disaster_id=:d and version=(select max(version) from report_links
 where disaster_id=l.disaster_id and event_id=l.event_id)
"""

PHASE = """
select disaster_id,incident_id,status,needs_json from incident_transitions t
where disaster_id=:d and version=(select max(version) from incident_transitions
 where disaster_id=t.disaster_id and incident_id=t.incident_id)
"""

DEMAND = f"""
with needs as (
 select t.disaster_id,t.incident_id,json_extract(j.value,'$.resource_id') resource_id,
 json_extract(j.value,'$.unit') unit,json_extract(j.value,'$.quantity') confirmed
 from ({PHASE}) t, json_each(t.needs_json) j where t.status not in ('resolved','cancelled')
), committed as (
 select a.disaster_id,a.incident_id,i.resource_id,sum(c.reserved_qty) reserved,
 sum(c.in_transit_qty) in_transit,sum(c.delivered_qty) delivered
 from assignment_item_custody c join assignments a using(disaster_id,assignment_id)
 join inventory i using(disaster_id,stock_id) where c.disaster_id=:d group by 1,2,3
)
select incident_id, resource_id,unit, confirmed,ifnull(reserved,0) reserved,
 ifnull(in_transit,0) in_transit,ifnull(delivered,0) delivered,
 max(0,confirmed-ifnull(delivered,0)) outstanding,
 max(0,confirmed-ifnull(delivered,0)-ifnull(reserved,0)-ifnull(in_transit,0)) uncommitted
from needs left join committed using(disaster_id,incident_id,resource_id)
"""

SECTIONS = {
    "incidents": f"""
    select i.incident_id,i.version,coalesce(p.status,case i.status when 'closed' then 'resolved'
    else 'reported' end) state,ifnull(l.n,0) reports, x.confidence_score,x.urgency_score,
    x.priority_score,x.people_estimate estimated_people,x.emergency_review,
    coalesce(x.stale or x.override_stale,1) stale,x.updated_at assessed_at
    from incidents i left join incident_intelligence_state x using(disaster_id,incident_id)
    left join ({PHASE}) p using(disaster_id,incident_id)
    left join (select disaster_id,incident_id,count(*) n from ({LINKS}) group by 1,2) l
    using(disaster_id,incident_id) where i.disaster_id=:d
    and (:since is null or i.updated_at>=:since)
    order by i.updated_at desc,i.incident_id""",
    "reports": f"""
    select r.event_id,ifnull(l.version,0) link_version,l.incident_id,r.received_at,e.late,
    j.status processing,x.urgency_score,x.confidence_score,
    x.output_json,x.emergency_review x_emergency_review,x.requires_review x_requires_review,
    case when coalesce(rl.latitude,r.latitude) is not null and coalesce(rl.longitude,r.longitude) is not null
    then 1 else 0 end has_coords,
    rl.landmark,coalesce(rl.zone_id,iis.zone_id) zone_id,z.name zone_name
    from reports r join sos_events e using(disaster_id,event_id)
    left join report_locations rl using(disaster_id,event_id)
    left join ({LINKS}) l using(disaster_id,event_id)
    left join incident_intelligence_state iis on iis.disaster_id=r.disaster_id and iis.incident_id=l.incident_id
    left join zones z on z.disaster_id=r.disaster_id and z.zone_id=coalesce(rl.zone_id,iis.zone_id)
    join jobs j using(disaster_id,event_id)
    left join report_intelligence x on x.disaster_id=j.disaster_id and x.job_id=j.job_id and x.status='active'
    where r.disaster_id=:d and j.input_version=(select max(input_version) from jobs
    where disaster_id=:d and event_id=r.event_id)
    and (:since is null or r.received_at>=:since)
    order by r.received_at desc,r.event_id""",
    "demand": DEMAND + " order by incident_id,resource_id",
    "inventory": """
    select i.warehouse_id,w.name warehouse,i.stock_id,i.resource_id,r.name resource,r.unit,
    i.version,i.on_hand,i.reserved,coalesce(l.available,i.on_hand-i.reserved) available,
    ifnull(c.transit,0) in_transit,ifnull(c.delivered,0) delivered
    from inventory i join warehouses w using(disaster_id,warehouse_id)
    join resources r using(disaster_id,resource_id)
    left join (select stock_id,sum(case when suitability='suitable' and
    (expires_at is null or expires_at>:at) then max(0,on_hand-reserved) else 0 end) available
    from stock_lots where disaster_id=:d group by stock_id) l using(stock_id)
    left join (select stock_id,sum(in_transit_qty) transit,sum(delivered_qty) delivered
    from assignment_item_custody where disaster_id=:d group by stock_id) c using(stock_id)
    where i.disaster_id=:d order by i.warehouse_id,i.stock_id""",
    "zones": """
    select z.zone_id,z.name,a.classification,a.estimated_risk,a.suspected_unmet_demand,
    a.outreach_candidate,a.freshness,a.observed_at,a.computed_at from zones z
    left join zone_assessments a on a.disaster_id=z.disaster_id and a.zone_id=z.zone_id
    and a.stale=0 where z.disaster_id=:d order by z.name,z.zone_id""",
    "tasks": """
    select a.assignment_id,a.incident_id,a.version,coalesce(s.lifecycle_status,a.status)
    lifecycle_status,coalesce(m.mission_status,
      case when coalesce(s.lifecycle_status,a.status) in ('fully_delivered','completed') then 'completed'
      when coalesce(s.lifecycle_status,a.status) in ('cancelled','failed','returned') then 'cancelled'
      when s.lifecycle_status='reconciliation_required' then 'reconciliation_required'
      else 'assigned' end) mission_status,
    r.status route,r.route_version,a.user_id volunteer_id
    from assignments a left join assignment_states s using(disaster_id,assignment_id)
    left join assignment_mission_states m using(disaster_id,assignment_id)
    left join assignment_route_states r using(disaster_id,assignment_id)
    where a.disaster_id=:d and (:since is null or a.updated_at>=:since)
    order by a.updated_at desc,a.assignment_id""",
    "deliveries": """
    select d.delivery_id,d.assignment_id,s.record_status,s.signature_status,s.receipt_id,
    s.evidence_status,s.requires_reconciliation from delivery_records d
    join delivery_states s using(disaster_id,delivery_id)
    where d.disaster_id=:d and (:since is null or d.validated_at>=:since)
    order by d.validated_at desc,d.delivery_id""",
    "volunteers": """
    select m.user_id from memberships m join access_grants g using(disaster_id,user_id)
    join users u using(user_id) where m.disaster_id=:d and g.role='volunteer'
    and m.status='active' and u.status='active' order by m.user_id""",
}
TOTALS = {
    "reports": "reports",
    "incidents": "incidents",
    "high_priority": """incident_intelligence_state join incidents using(disaster_id,incident_id)
        where incidents.status='open' and stale=0 and override_stale=0 and priority_score>=0.8""",
    "pending_jobs": "jobs where status in ('pending','processing','retryable_failure')",
    "proposed_plans": "allocation_plans where status='proposed'",
    "outstanding_assignments": """assignment_states where lifecycle_status not in
        ('cancelled','failed','fully_delivered','returned')""",
    "stale_routes": "assignment_route_states where status='stale'",
    "no_route": "assignment_route_states where status='no_feasible_route'",
    "reconcile_assignments": "assignment_states where lifecycle_status='reconciliation_required'",
    "reconcile_deliveries": "delivery_states where requires_reconciliation=1",
    "reconcile_observations": "delivery_observation_states where requires_reconciliation=1",
    "silent_candidates": "zone_assessments where stale=0 and outreach_candidate=1",
    "partial": "assignment_states where lifecycle_status='partially_delivered'",
    "complete": "assignment_states where lifecycle_status='fully_delivered'",
    "deliveries": "delivery_states where record_status='current'",
}
GROUPS = {
    "jobs": ("jobs", "status"),
    "hazards": ("authoritative_hazards", "operational_state"),
    "assignments": ("assignment_states", "lifecycle_status"),
    "signatures": ("delivery_states", "signature_status"),
}


def snapshot(request: Request, identity: Required, filters: Annotated[Filter, Query()]):
    scope = str(filters.disaster_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        yield (
            s,
            dict(
                d=scope,
                at=stamp(now()),
                limit=filters.limit,
                offset=filters.offset,
                since=stamp(filters.since) if filters.since else None,
            ),
        )


Snapshot = Annotated[tuple, Depends(snapshot)]


def page(data, key):
    s, params = data
    rows = s.execute(text(SECTIONS[key] + " limit :limit offset :offset"), params).mappings().all()
    if key == "reports":
        projected = []
        for r in rows:
            preview = build_report_preview(
                processing_status=r["processing"],
                active_output_json=r["output_json"],
                emergency_review_col=r["x_emergency_review"],
                requires_review_col=r["x_requires_review"],
                landmark=r["landmark"],
                has_coords=bool(r["has_coords"]),
            )
            projected.append(
                {
                    "event_id": r["event_id"],
                    "link_version": r["link_version"],
                    "incident_id": r["incident_id"],
                    "received_at": r["received_at"],
                    "late": bool(r["late"]),
                    "processing": r["processing"],
                    "urgency_score": r["urgency_score"],
                    "confidence_score": r["confidence_score"],
                    "zone_id": r["zone_id"],
                    "zone_name": r["zone_name"],
                    **preview,
                }
            )
        return projected
    if key == "incidents" and rows:
        locs = responders.incident_locations_tx(s, params["d"], [r["incident_id"] for r in rows])
        out = []
        for r in rows:
            item = dict(r)
            loc = locs.get(item["incident_id"])
            if loc:
                item.update(
                    latitude=loc["latitude"],
                    longitude=loc["longitude"],
                    accuracy_m=loc["accuracy_m"],
                    location_status="reported",
                    location_observed_at=loc["observed_at"],
                )
            else:
                item.update(
                    latitude=None,
                    longitude=None,
                    accuracy_m=None,
                    location_status="unavailable",
                    location_observed_at=None,
                )
            out.append(item)
        return out
    return rows


@router.get("/incidents")
def incidents(data: Snapshot) -> list[Incident]:
    return page(data, "incidents")


@router.get("/inventory")
def inventory(data: Snapshot) -> list[Stock]:
    return page(data, "inventory")


@router.get("/zones")
def zones(data: Snapshot) -> list[Zone]:
    return page(data, "zones")


@router.get("/dashboard")
def dashboard(data: Snapshot) -> Dashboard:
    s, p = data
    counts = {}
    for name, source in TOTALS.items():
        table, _, condition = source.partition(" where ")
        sql = f"select count(*) from {table} where disaster_id=:d"
        counts[name] = s.scalar(text(sql + (" and " + condition if condition else "")), p)
    groups = {
        name: dict(
            s.execute(
                text(f"select {field},count(*) from {table} where disaster_id=:d group by 1"), p
            ).all()
        )
        for name, (table, field) in GROUPS.items()
    }
    sections = {name: page(data, name) for name in SECTIONS}
    sections["volunteers"] = [v["user_id"] for v in sections["volunteers"]]
    positions = responders.responder_positions_tx(s, p["d"], cutoff=datetime.fromisoformat(p["at"]))
    stale_assessments = (
        s.scalar(
            text(
                "select count(*) from incident_intelligence_state where disaster_id=:d and (stale=1 or override_stale=1)"
            ),
            p,
        )
        or 0
    )
    freshness = DashboardFreshness(
        snapshot_at=p["at"],
        since=p["since"],
        stale_assessments=stale_assessments,
        stale_routes=counts.get("stale_routes", 0),
        fresh_responders=sum(1 for pos in positions if pos.position_status == "fresh"),
        stale_responders=sum(1 for pos in positions if pos.position_status == "stale"),
        last_known_responders=sum(1 for pos in positions if pos.position_status == "last_known"),
        sharing_stopped_responders=sum(
            1 for pos in positions if pos.position_status == "sharing_stopped"
        ),
        unavailable_responders=sum(1 for pos in positions if pos.position_status == "unavailable"),
    )
    return Dashboard(
        schema_version=1,
        disaster_id=p["d"],
        mode="exercise" if p["d"] == DEMO_DISASTER else "operational",
        as_of=p["at"],
        page=Page(limit=p["limit"], offset=p["offset"]),
        counts=counts,
        **groups,
        **sections,
        responder_positions=positions,
        freshness=freshness,
    )
