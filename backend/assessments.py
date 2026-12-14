"""Versioned intelligence views, authorized overrides, silent-zone screens, and advisory snapshots."""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, Field, StrictInt
from sqlalchemy import select, update

from backend.advisory import ProposedItem, Recommendation
from backend.canonical import canonical_json
from backend.engine_adapter import (
    ZoneTelemetryInput,
    assess_zones_adapter,
    recommend_allocations_adapter,
)
from backend.errors import Problem
from backend.integrations import EngineBusyError, EngineTimeoutError, EngineUnavailableError
from backend.inventory_ops import _allocatable_for_stock
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import incidents, links, reports
from backend.persistence.v2 import (
    assignments,
    delivery_events,
    hazards,
    inventory,
    items,
    plans,
    resources,
    zones,
)
from backend.persistence.v3 import decisions, reviews
from backend.persistence.v4 import events, transitions
from backend.persistence.v5 import (
    allocation_plan_states,
    human_overrides,
    incident_intelligence_state,
    report_intelligence,
    zone_assessments,
    zone_telemetry,
)
from backend.persistence.v6 import (
    allocation_plan_contexts,
    assignment_item_custody,
    resource_policies,
)
from backend.requests import Command
from backend.router import errors
from backend.schemas import V1, Confidence
from backend.security import Required, authorize, reading
from backend.service import trace

router = APIRouter(responses=errors)
BASE = "/api/disasters/{disaster_id}"


class OverrideRequest(Command):
    reason: str = Field(min_length=3, max_length=512, pattern=r"\S")
    urgency_score: Confidence | None = None
    confidence_score: Confidence | None = None
    priority_score: Confidence | None = None
    people_estimate: StrictInt | None = Field(default=None, ge=0, le=10000000)
    emergency_review: bool = Field(default=False, strict=True)
    zone_id: UUID | None = None
    source_evidence_ids: tuple[UUID, ...] = Field(default=(), max_length=50)


class ZoneTelemetryRequest(Command):
    population_estimate: StrictInt | None = Field(default=None, gt=0, le=100000000)
    hazard_severity: Confidence | None = None
    connectivity_estimate: Confidence | None = None
    connectivity_status: Literal["unknown", "confirmed_loss", "degraded", "connected"] = "unknown"
    last_observation_at: AwareDatetime | None = None
    evidence_coverage: Confidence | None = None


class ZoneAssessRequest(V1):
    as_of: AwareDatetime | None = None


class ProposePlanRequest(V1):
    plan_id: UUID
    warehouse_id: UUID | None = None
    expires_hours: StrictInt = Field(default=24, ge=1, le=168)


class IncidentAssessmentView(V1):
    incident_id: UUID
    incident_version: int
    evidence_revision: int
    urgency_score: float | None
    confidence_score: float | None
    priority_score: float | None
    people_estimate: int | None
    emergency_review: bool
    requires_review: bool
    stale: bool
    override_id: UUID | None = None
    override_stale: bool = False
    active_job_id: UUID | None = None
    active_snapshot_fingerprint: str | None = None
    assessment: dict[str, Any] = Field(default_factory=dict)
    override: dict[str, Any] | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)


class ZoneAssessmentView(V1):
    assessment_id: UUID
    zone_id: UUID
    zone_version: int
    evidence_revision: int
    algorithm_version: str
    snapshot_fingerprint: str
    observed_at: AwareDatetime
    classification: str
    estimated_risk: Literal["urgent", "high", "standard", "routine", "unknown"]
    confidence: float | None
    freshness: Literal["fresh", "unknown", "stale"]
    outreach_candidate: bool
    suspected_unmet_demand: bool
    stale: bool
    recommended_action: str
    reason_codes: list[str]
    computed_at: AwareDatetime


class AllocationSnapshotView(V1):
    disaster_id: UUID
    as_of: AwareDatetime
    snapshot_fingerprint: str
    advisory_only: Literal[True] = True
    confirmed_demand: list[dict[str, Any]]
    estimated_demand: list[dict[str, Any]]
    incomplete_cases: list[dict[str, Any]]
    inventory: list[dict[str, Any]]
    silent_zones: list[dict[str, Any]]
    recommendations: list[dict[str, Any]]
    unmet_escalations: list[dict[str, Any]]
    unavailable_engines: list[str]


def mark_incident_stale(s, scope: str, incident_ids: list[str | None], reason: str, at: str):
    """Mark incident intelligence, overrides, and related proposed plans stale on grouping changes."""
    targets = [i for i in incident_ids if i]
    if not targets:
        return
    affected_zones = select(incident_intelligence_state.c.zone_id).where(
        incident_intelligence_state.c.disaster_id == scope,
        incident_intelligence_state.c.incident_id.in_(targets),
    )
    s.execute(
        update(zone_assessments)
        .where(
            zone_assessments.c.disaster_id == scope,
            zone_assessments.c.zone_id.in_(affected_zones),
            zone_assessments.c.stale == 0,
        )
        .values(stale=1)
    )
    s.execute(
        update(incident_intelligence_state)
        .where(
            incident_intelligence_state.c.disaster_id == scope,
            incident_intelligence_state.c.incident_id.in_(targets),
        )
        .values(
            evidence_revision=incident_intelligence_state.c.evidence_revision + 1,
            stale=1,
            requires_review=1,
            updated_at=at,
        )
    )
    s.execute(
        update(incident_intelligence_state)
        .where(
            incident_intelligence_state.c.disaster_id == scope,
            incident_intelligence_state.c.incident_id.in_(targets),
            incident_intelligence_state.c.override_id.is_not(None),
        )
        .values(override_stale=1)
    )
    # Mark any proposed allocation plans referencing affected incidents as stale.
    plan_rows = s.execute(
        select(allocation_plan_states.c.plan_id, allocation_plan_states.c.proposal_json).where(
            allocation_plan_states.c.disaster_id == scope,
            allocation_plan_states.c.stale == 0,
        )
    ).all()
    affected_plans = []
    for row in plan_rows:
        try:
            body = json.loads(row.proposal_json)
        except ValueError:
            continue
        items_list = body.get("items", [])
        if any(str(it.get("incident_id")) in targets for it in items_list):
            affected_plans.append(row.plan_id)
    if affected_plans:
        s.execute(
            update(allocation_plan_states)
            .where(
                allocation_plan_states.c.disaster_id == scope,
                allocation_plan_states.c.plan_id.in_(affected_plans),
            )
            .values(stale=1, stale_reason=reason, updated_at=at)
        )


def _incident_view(s, scope: str, incident_id: str) -> IncidentAssessmentView:
    inc = s.execute(select(incidents).filter_by(disaster_id=scope, incident_id=incident_id)).first()
    if not inc:
        raise Problem(404, "not_found")
    state = s.execute(
        select(incident_intelligence_state).filter_by(disaster_id=scope, incident_id=incident_id)
    ).first()
    hist_rows = s.execute(
        select(report_intelligence)
        .filter_by(disaster_id=scope, incident_id=incident_id)
        .order_by(report_intelligence.c.computed_at.desc())
        .limit(50)
    ).all()
    history = [
        {
            "job_id": r.job_id,
            "event_id": r.event_id,
            "input_version": r.input_version,
            "incident_version": r.incident_version,
            "evidence_revision": r.evidence_revision,
            "status": r.status,
            "urgency_score": r.urgency_score,
            "confidence_score": r.confidence_score,
            "priority_score": r.priority_score,
            "people_estimate": r.people_estimate,
            "emergency_review": bool(r.emergency_review),
            "requires_review": bool(r.requires_review),
            "proposed_group_id": r.proposed_group_id,
            "snapshot_fingerprint": r.snapshot_fingerprint,
            "nlp_version": r.nlp_version,
            "evidence_version": r.evidence_version,
            "priority_version": r.priority_version,
            "computed_at": r.computed_at,
            "output": json.loads(r.output_json),
        }
        for r in hist_rows
    ]
    ov_row = (
        s.execute(
            select(human_overrides).filter_by(disaster_id=scope, override_id=state.override_id)
        ).first()
        if state and state.override_id
        else None
    )
    ov_dict = (
        {
            "override_id": ov_row.override_id,
            "actor_id": ov_row.actor_id,
            "reason": ov_row.reason,
            "entity_version": ov_row.entity_version,
            "evidence_revision": ov_row.evidence_revision,
            "original_job_id": ov_row.original_job_id,
            "original_assessment": (
                json.loads(ov_row.original_assessment_json)
                if ov_row.original_assessment_json
                else None
            ),
            "override": json.loads(ov_row.override_json),
            "source_evidence_ids": json.loads(ov_row.source_evidence_json),
            "recorded_at": ov_row.recorded_at,
        }
        if ov_row
        else None
    )
    if not state:
        return IncidentAssessmentView(
            schema_version=1,
            incident_id=incident_id,
            incident_version=inc.version,
            evidence_revision=0,
            urgency_score=None,
            confidence_score=None,
            priority_score=None,
            people_estimate=None,
            emergency_review=False,
            requires_review=True,
            stale=False,
            history=history,
        )
    return IncidentAssessmentView(
        schema_version=1,
        incident_id=incident_id,
        incident_version=inc.version,
        evidence_revision=state.evidence_revision,
        urgency_score=state.urgency_score,
        confidence_score=state.confidence_score,
        priority_score=state.priority_score,
        people_estimate=state.people_estimate,
        emergency_review=bool(state.emergency_review),
        requires_review=bool(state.requires_review),
        stale=bool(state.stale),
        override_id=state.override_id,
        override_stale=bool(state.override_stale),
        active_job_id=state.active_job_id,
        active_snapshot_fingerprint=state.active_snapshot_fingerprint,
        assessment=json.loads(state.assessment_json),
        override=ov_dict,
        history=history,
    )


@router.get(BASE + "/incidents/{incident_id}/assessment")
def get_incident_assessment(
    disaster_id: UUID, incident_id: UUID, identity: Required, request: Request
) -> IncidentAssessmentView:
    scope, inc_id = str(disaster_id), str(incident_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        return _incident_view(s, scope, inc_id)


@router.post(BASE + "/incidents/{incident_id}/override")
def override_incident_assessment(
    disaster_id: UUID,
    incident_id: UUID,
    item: OverrideRequest,
    identity: Required,
    request: Request,
) -> IncidentAssessmentView:
    scope, inc_id = str(disaster_id), str(incident_id)
    req_id = str(item.request_id)
    override_payload = {
        "urgency_score": item.urgency_score,
        "confidence_score": item.confidence_score,
        "priority_score": item.priority_score,
        "people_estimate": item.people_estimate,
        "emergency_review": item.emergency_review,
        "zone_id": str(item.zone_id) if item.zone_id else None,
    }
    ov_json = canonical_json(override_payload).decode("utf-8")
    ev_json = json.dumps([str(x) for x in item.source_evidence_ids])
    with write(request.app.state.engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        prior = s.execute(
            select(human_overrides).filter_by(disaster_id=scope, request_id=req_id)
        ).first()
        if prior:
            if (
                prior.actor_id,
                prior.target_kind,
                prior.target_id,
                prior.entity_version,
                prior.reason,
                prior.override_json,
                prior.source_evidence_json,
            ) != (
                actor.user,
                "incident",
                inc_id,
                item.expected_version + 1,
                item.reason,
                ov_json,
                ev_json,
            ):
                raise Problem(409, "conflict")
            return _incident_view(s, scope, inc_id)

        inc = s.execute(select(incidents).filter_by(disaster_id=scope, incident_id=inc_id)).first()
        if not inc:
            raise Problem(404, "not_found")
        if inc.version != item.expected_version:
            raise Problem(409, "stale_version")
        if item.zone_id and not s.scalar(
            select(zones.c.zone_id).filter_by(disaster_id=scope, zone_id=str(item.zone_id))
        ):
            raise Problem(404, "not_found")
        if item.source_evidence_ids:
            found_ev = s.scalars(
                select(reports.c.event_id).where(
                    reports.c.disaster_id == scope,
                    reports.c.event_id.in_([str(x) for x in item.source_evidence_ids]),
                )
            ).all()
            if len(set(found_ev)) != len(set(item.source_evidence_ids)):
                raise Problem(404, "not_found")

        at = stamp(now())
        new_version = inc.version + 1
        updated = s.execute(
            update(incidents)
            .filter_by(disaster_id=scope, incident_id=inc_id, version=inc.version)
            .values(version=new_version, updated_at=at)
        )
        if updated.rowcount != 1:
            raise Problem(409, "stale_version")

        state = s.execute(
            select(incident_intelligence_state).filter_by(disaster_id=scope, incident_id=inc_id)
        ).first()
        ev_rev = (state.evidence_revision + 1) if state else 1
        override_id = str(uuid4())
        s.execute(
            human_overrides.insert().values(
                disaster_id=scope,
                override_id=override_id,
                request_id=req_id,
                target_kind="incident",
                target_id=inc_id,
                entity_version=new_version,
                evidence_revision=ev_rev,
                original_job_id=state.active_job_id if state else None,
                original_assessment_json=state.assessment_json if state else None,
                actor_id=actor.user,
                reason=item.reason,
                override_json=ov_json,
                source_evidence_json=ev_json,
                recorded_at=at,
            )
        )
        if state:
            s.execute(
                update(incident_intelligence_state)
                .filter_by(disaster_id=scope, incident_id=inc_id)
                .values(
                    zone_id=str(item.zone_id) if item.zone_id else state.zone_id,
                    incident_version=new_version,
                    evidence_revision=ev_rev,
                    urgency_score=item.urgency_score,
                    confidence_score=item.confidence_score,
                    priority_score=item.priority_score,
                    people_estimate=item.people_estimate,
                    emergency_review=int(item.emergency_review),
                    requires_review=0,
                    stale=0,
                    override_id=override_id,
                    override_stale=0,
                    updated_at=at,
                )
            )
        else:
            s.execute(
                incident_intelligence_state.insert().values(
                    disaster_id=scope,
                    incident_id=inc_id,
                    zone_id=str(item.zone_id) if item.zone_id else None,
                    incident_version=new_version,
                    evidence_revision=ev_rev,
                    active_job_id=None,
                    active_fence=0,
                    active_snapshot_fingerprint=None,
                    urgency_score=item.urgency_score,
                    confidence_score=item.confidence_score,
                    priority_score=item.priority_score,
                    people_estimate=item.people_estimate,
                    emergency_review=int(item.emergency_review),
                    requires_review=0,
                    stale=0,
                    assessment_json=ov_json,
                    override_id=override_id,
                    override_stale=0,
                    updated_at=at,
                )
            )
        # Initial association keeps the last outreach assessment as context.
        # Moving an already linked case changes both zones' evidence.
        if item.zone_id and state and state.zone_id and str(item.zone_id) != state.zone_id:
            s.execute(
                update(zone_assessments)
                .where(
                    zone_assessments.c.disaster_id == scope,
                    zone_assessments.c.zone_id.in_([state.zone_id, str(item.zone_id)]),
                    zone_assessments.c.stale == 0,
                )
                .values(stale=1)
            )
        trace(s, scope, "incident.override", inc_id, request.state.correlation_id, actor.user)
        return _incident_view(s, scope, inc_id)


@router.put(BASE + "/zones/{zone_id}/telemetry")
def update_zone_telemetry(
    disaster_id: UUID,
    zone_id: UUID,
    item: ZoneTelemetryRequest,
    identity: Required,
    request: Request,
) -> dict[str, Any]:
    scope, zid = str(disaster_id), str(zone_id)
    with write(request.app.state.engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        zone_row = s.execute(select(zones).filter_by(disaster_id=scope, zone_id=zid)).first()
        if not zone_row:
            raise Problem(404, "not_found")
        existing = s.execute(
            select(zone_telemetry).filter_by(disaster_id=scope, zone_id=zid)
        ).first()
        cur_ver = existing.version if existing else zone_row.version
        if cur_ver != item.expected_version:
            raise Problem(409, "stale_version")
        at = stamp(now())
        # On creation the expected version belongs to the zone, not to a telemetry row.
        new_ver = existing.version + 1 if existing else 1
        new_rev = (existing.evidence_revision + 1) if existing else 1
        conn_val = None if item.connectivity_status == "unknown" else item.connectivity_estimate
        obs_str = stamp(item.last_observation_at) if item.last_observation_at else None
        if existing:
            s.execute(
                update(zone_telemetry)
                .filter_by(disaster_id=scope, zone_id=zid)
                .values(
                    version=new_ver,
                    evidence_revision=new_rev,
                    population_estimate=item.population_estimate,
                    hazard_severity=item.hazard_severity,
                    connectivity_estimate=conn_val,
                    connectivity_status=item.connectivity_status,
                    last_observation_at=obs_str,
                    evidence_coverage=item.evidence_coverage,
                    updated_at=at,
                )
            )
        else:
            s.execute(
                zone_telemetry.insert().values(
                    disaster_id=scope,
                    zone_id=zid,
                    version=new_ver,
                    evidence_revision=new_rev,
                    population_estimate=item.population_estimate,
                    hazard_severity=item.hazard_severity,
                    connectivity_estimate=conn_val,
                    connectivity_status=item.connectivity_status,
                    last_observation_at=obs_str,
                    evidence_coverage=item.evidence_coverage,
                    updated_at=at,
                )
            )
        # Mark prior silent-zone assessments stale.
        s.execute(
            update(zone_assessments)
            .where(
                zone_assessments.c.disaster_id == scope,
                zone_assessments.c.zone_id == zid,
                zone_assessments.c.stale == 0,
            )
            .values(stale=1)
        )
        trace(s, scope, "zone.telemetry", zid, request.state.correlation_id, actor.user)
        return {
            "schema_version": 1,
            "zone_id": zid,
            "version": new_ver,
            "evidence_revision": new_rev,
            "connectivity_status": item.connectivity_status,
        }


def _zone_view(row) -> ZoneAssessmentView:
    return ZoneAssessmentView(
        schema_version=1,
        assessment_id=row.assessment_id,
        zone_id=row.zone_id,
        zone_version=row.zone_version,
        evidence_revision=row.evidence_revision,
        algorithm_version=row.algorithm_version,
        snapshot_fingerprint=row.snapshot_fingerprint,
        observed_at=row.observed_at,
        classification=row.classification,
        estimated_risk=row.estimated_risk,
        confidence=row.confidence,
        freshness=row.freshness,
        outreach_candidate=bool(row.outreach_candidate),
        suspected_unmet_demand=bool(row.suspected_unmet_demand),
        stale=bool(row.stale),
        recommended_action=row.recommended_action,
        reason_codes=json.loads(row.reason_codes_json),
        computed_at=row.computed_at,
    )


@router.get(BASE + "/zones/assessments")
def list_zone_assessments(
    disaster_id: UUID, identity: Required, request: Request
) -> list[ZoneAssessmentView]:
    scope = str(disaster_id)
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        rows = s.execute(
            select(zone_assessments)
            .filter_by(disaster_id=scope)
            .order_by(zone_assessments.c.computed_at.desc(), zone_assessments.c.zone_id)
            .limit(200)
        ).all()
        return [_zone_view(r) for r in rows]


def _zone_inputs(s, scope):
    zone_rows = s.execute(
        select(zones).filter_by(disaster_id=scope).order_by(zones.c.zone_id)
    ).all()
    if not zone_rows:
        return (), ()
    tel_rows = {
        r.zone_id: r for r in s.execute(select(zone_telemetry).filter_by(disaster_id=scope)).all()
    }
    # Count distinct non-rejected reports per zone via linked incidents; fallback to total if 1 zone.
    zone_report_counts: Counter[str] = Counter()
    inc_zone = {
        r.incident_id: r.zone_id
        for r in s.execute(
            select(
                incident_intelligence_state.c.incident_id,
                incident_intelligence_state.c.zone_id,
            ).where(
                incident_intelligence_state.c.disaster_id == scope,
                incident_intelligence_state.c.zone_id.is_not(None),
            )
        ).all()
    }
    latest_links = {}
    for lk in s.execute(
        select(links.c.event_id, links.c.incident_id, links.c.version)
        .filter_by(disaster_id=scope)
        .order_by(links.c.event_id, links.c.version)
    ).all():
        latest_links[lk.event_id] = lk.incident_id
    for _ev_id, inc_id in latest_links.items():
        if inc_id and inc_id in inc_zone:
            zone_report_counts[inc_zone[inc_id]] += 1
    total_reports = len(
        s.scalars(
            select(events.c.event_id).where(
                events.c.disaster_id == scope, events.c.status != "rejected"
            )
        ).all()
    )
    zone_inputs = []
    for z in zone_rows:
        t = tel_rows.get(z.zone_id)
        obs_at = (
            datetime.fromisoformat(t.last_observation_at) if t and t.last_observation_at else None
        )
        rep_count = zone_report_counts[z.zone_id]
        if len(zone_rows) == 1 and rep_count == 0 and t is not None:
            rep_count = total_reports
        zone_inputs.append(
            ZoneTelemetryInput(
                zone_id=UUID(z.zone_id),
                zone_version=t.version if t else z.version,
                evidence_revision=t.evidence_revision if t else 1,
                population_estimate=t.population_estimate if t else None,
                hazard_severity=t.hazard_severity if t else None,
                connectivity_estimate=t.connectivity_estimate if t else None,
                connectivity_status=t.connectivity_status if t else "unknown",
                report_count=rep_count,
                observed_at=obs_at,
                evidence_coverage=t.evidence_coverage if t else None,
            )
        )
    current = tuple(
        s.scalars(
            select(zone_assessments.c.assessment_id)
            .filter_by(disaster_id=scope, stale=0)
            .order_by(zone_assessments.c.zone_id)
        )
    )
    return tuple(zone_inputs), current


@router.post(BASE + "/zones/assess")
def assess_silent_zones_endpoint(
    disaster_id: UUID,
    identity: Required,
    request: Request,
    item: ZoneAssessRequest | None = None,
) -> list[ZoneAssessmentView]:
    scope = str(disaster_id)
    cutoff = item.as_of if item and item.as_of else now()
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        zone_inputs, baseline = _zone_inputs(s, scope)
        if not zone_inputs:
            return []
    runner = request.app.state.engine_runner
    loader = getattr(request.app.state, "engine_loader", None)
    try:
        assessed = assess_zones_adapter(
            tuple(zone_inputs),
            as_of=cutoff,
            settings=request.app.state.settings,
            runner=runner,
            **({"loader": loader} if loader else {}),
        )
    except EngineUnavailableError as exc:
        raise Problem(503, "engine_unavailable") from exc
    except EngineTimeoutError as exc:
        raise Problem(504, "request_timeout") from exc
    except EngineBusyError as exc:
        raise Problem(429, "rate_limited") from exc

    at = stamp(now())
    stored_views = []
    with write(request.app.state.engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        if _zone_inputs(s, scope) != (zone_inputs, baseline):
            raise Problem(409, "stale_version")
        for res in assessed:
            zid = str(res.zone_id)
            s.execute(
                update(zone_assessments)
                .where(
                    zone_assessments.c.disaster_id == scope,
                    zone_assessments.c.zone_id == zid,
                    zone_assessments.c.stale == 0,
                )
                .values(stale=1)
            )
            aid = str(uuid4())
            payload_row = dict(
                disaster_id=scope,
                assessment_id=aid,
                zone_id=zid,
                zone_version=res.zone_version,
                evidence_revision=res.evidence_revision,
                result_schema_version=1,
                algorithm_version=res.algorithm_version,
                snapshot_fingerprint=res.snapshot_fingerprint,
                observed_at=stamp(res.observed_at),
                classification=res.classification,
                estimated_risk=res.estimated_risk,
                confidence=res.confidence,
                reason_codes_json=json.dumps(list(res.reason_codes)),
                recommended_action=res.recommended_action,
                freshness=res.freshness,
                outreach_candidate=int(res.outreach_candidate),
                suspected_unmet_demand=int(res.suspected_unmet_demand),
                stale=0,
                output_json=res.model_dump_json(),
                computed_at=at,
            )
            s.execute(zone_assessments.insert().values(**payload_row))
            stored_views.append(_zone_view(type("Row", (), payload_row)()))
        trace(s, scope, "zone.assessed", scope, request.state.correlation_id, actor.user)
    return stored_views


def _collect_allocation_inputs(s, scope: str, warehouse_id: str | None, cutoff: datetime):
    res_map = {
        r.resource_id: (r.name, r.unit)
        for r in s.execute(select(resources).filter_by(disaster_id=scope)).all()
    }
    pol_map = {
        p.resource_id: (p.category, bool(p.restricted_medical))
        for p in s.execute(select(resource_policies).filter_by(disaster_id=scope)).all()
    }
    inv_stmt = select(inventory).filter_by(disaster_id=scope)
    if warehouse_id:
        inv_stmt = inv_stmt.filter_by(warehouse_id=warehouse_id)
    inv_rows = s.execute(inv_stmt.order_by(inventory.c.warehouse_id, inventory.c.resource_id)).all()
    chosen_wh = warehouse_id or (inv_rows[0].warehouse_id if inv_rows else None)
    if chosen_wh and not warehouse_id:
        inv_rows = [r for r in inv_rows if r.warehouse_id == chosen_wh]

    at_iso = stamp(cutoff)
    stock_rows = []
    stock_views = []
    for r in inv_rows:
        name, unit = res_map[r.resource_id]
        cat, med = pol_map.get(r.resource_id, ("general", False))
        allocatable, _ = _allocatable_for_stock(s, scope, r, at_iso)
        stock_rows.append(
            {
                "stock_id": r.stock_id,
                "warehouse_id": r.warehouse_id,
                "resource_id": r.resource_id,
                "unit": unit,
                "on_hand": r.on_hand,
                "reserved": r.reserved,
                "allocatable": allocatable,
                "restricted_medical": med,
                "version": r.version,
            }
        )
        stock_views.append(
            {
                "stock_id": r.stock_id,
                "warehouse_id": r.warehouse_id,
                "resource_id": r.resource_id,
                "name": name,
                "unit": unit,
                "on_hand": r.on_hand,
                "reserved": r.reserved,
                "available": r.on_hand - r.reserved,
                "allocatable": allocatable,
                "expired_or_unsuitable": (r.on_hand - r.reserved) - allocatable,
                "category": cat,
                "restricted_medical": med,
                "version": r.version,
            }
        )

    open_incidents = s.execute(
        select(incidents)
        .filter_by(disaster_id=scope, status="open")
        .order_by(incidents.c.incident_id)
    ).all()

    # Verified legacy deliveries (only for assignments without Stage 6 custody rows).
    delivered = Counter()
    in_transit = Counter()
    held = Counter()

    cust_rows = s.execute(
        select(
            assignments.c.incident_id,
            inventory.c.resource_id,
            resources.c.unit,
            assignment_item_custody.c.reserved_qty,
            assignment_item_custody.c.in_transit_qty,
            assignment_item_custody.c.delivered_qty,
        )
        .join(
            assignments,
            (assignments.c.disaster_id == scope)
            & (assignments.c.assignment_id == assignment_item_custody.c.assignment_id),
        )
        .join(
            inventory,
            (inventory.c.disaster_id == scope)
            & (inventory.c.stock_id == assignment_item_custody.c.stock_id),
        )
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(assignment_item_custody.c.disaster_id == scope)
    ).all()
    for row in cust_rows:
        key = (row.incident_id, row.resource_id, row.unit)
        held[key] += row.reserved_qty
        in_transit[key] += row.in_transit_qty
        delivered[key] += row.delivered_qty

    del_rows = s.execute(
        select(delivery_events.c.original_json, assignments.c.incident_id)
        .join(
            assignments,
            (assignments.c.disaster_id == scope)
            & (assignments.c.assignment_id == delivery_events.c.assignment_id),
        )
        .outerjoin(
            assignment_item_custody,
            (assignment_item_custody.c.disaster_id == scope)
            & (assignment_item_custody.c.assignment_id == assignments.c.assignment_id),
        )
        .join(
            reviews,
            (reviews.c.disaster_id == scope) & (reviews.c.event_id == delivery_events.c.event_id),
        )
        .join(
            decisions,
            (decisions.c.disaster_id == scope)
            & (decisions.c.event_id == delivery_events.c.event_id),
        )
        .where(
            delivery_events.c.disaster_id == scope,
            assignment_item_custody.c.item_id.is_(None),
            reviews.c.reason == "owner",
            decisions.c.decision == "verified_evidence",
        )
    ).all()
    for row in del_rows:
        obs = json.loads(row.original_json)
        for line in obs.get("items", []):
            delivered[(row.incident_id, line["resource_id"], line["unit"])] += line["quantity"]

    hold_rows = s.execute(
        select(
            assignments.c.incident_id, inventory.c.resource_id, resources.c.unit, items.c.quantity
        )
        .join(
            items,
            (items.c.disaster_id == scope) & (items.c.assignment_id == assignments.c.assignment_id),
        )
        .outerjoin(
            assignment_item_custody,
            (assignment_item_custody.c.disaster_id == scope)
            & (assignment_item_custody.c.item_id == items.c.item_id),
        )
        .join(
            inventory,
            (inventory.c.disaster_id == scope) & (inventory.c.stock_id == items.c.stock_id),
        )
        .join(
            resources,
            (resources.c.disaster_id == scope)
            & (resources.c.resource_id == inventory.c.resource_id),
        )
        .where(
            assignments.c.disaster_id == scope,
            assignment_item_custody.c.item_id.is_(None),
            assignments.c.status.in_(["planned", "dispatched"]),
        )
    ).all()
    for row in hold_rows:
        held[(row.incident_id, row.resource_id, row.unit)] += row.quantity

    blocked_zones = set(
        s.scalars(
            select(hazards.c.zone_id).where(
                hazards.c.disaster_id == scope, hazards.c.status == "blocked"
            )
        ).all()
    )

    confirmed_demand = []
    estimated_demand = []
    incomplete_cases = []
    planner_inputs = []
    reachable_set: set[UUID] = set()
    any_blocked = bool(blocked_zones)

    for inc in open_incidents:
        phase = s.execute(
            select(transitions)
            .filter_by(disaster_id=scope, incident_id=inc.incident_id)
            .order_by(transitions.c.version.desc())
            .limit(1)
        ).first()
        intel = s.execute(
            select(incident_intelligence_state).filter_by(
                disaster_id=scope, incident_id=inc.incident_id
            )
        ).first()
        needs = json.loads(phase.needs_json) if phase else []
        waiting = max(
            0,
            int(
                (cutoff - datetime.fromisoformat(inc.updated_at).astimezone(UTC)).total_seconds()
                // 60
            ),
        )
        priority_score = intel.priority_score if intel else None
        urgency_score = intel.urgency_score if intel else None
        confidence_score = intel.confidence_score if intel else None
        emergency_review = bool(intel.emergency_review) if intel else False
        people_est = intel.people_estimate if intel else None
        inc_zone = intel.zone_id if intel else None
        if not any_blocked or (inc_zone not in blocked_zones):
            reachable_set.add(UUID(inc.incident_id))

        if intel or people_est is not None:
            estimated_demand.append(
                {
                    "incident_id": inc.incident_id,
                    "incident_version": inc.version,
                    "zone_id": inc_zone,
                    "people_estimate": people_est,
                    "urgency_score": urgency_score,
                    "confidence_score": confidence_score,
                    "priority_score": priority_score,
                    "emergency_review": emergency_review,
                    "stale": bool(intel.stale) if intel else False,
                    "override_stale": bool(intel.override_stale) if intel else False,
                }
            )

        for need in needs:
            rid, unit, gross_qty = need["resource_id"], need["unit"], need["quantity"]
            res_qty = held[(inc.incident_id, rid, unit)]
            tr_qty = in_transit[(inc.incident_id, rid, unit)]
            del_qty = delivered[(inc.incident_id, rid, unit)]
            ful_qty = del_qty
            outstanding = max(0, gross_qty - res_qty - tr_qty - ful_qty)
            confirmed_demand.append(
                {
                    "incident_id": inc.incident_id,
                    "incident_version": inc.version,
                    "zone_id": inc_zone,
                    "resource_id": rid,
                    "unit": unit,
                    "gross_quantity": gross_qty,
                    "reserved_quantity": res_qty,
                    "in_transit_quantity": tr_qty,
                    "delivered_quantity": del_qty,
                    "fulfilled_quantity": ful_qty,
                    "outstanding_quantity": outstanding,
                }
            )
            if priority_score is None or (intel and (intel.stale or intel.override_stale)):
                incomplete_cases.append(
                    {
                        "incident_id": inc.incident_id,
                        "resource_id": rid,
                        "unit": unit,
                        "outstanding_quantity": outstanding,
                        "emergency_review": emergency_review,
                        "reason": "Incomplete priority score; excluded from automated ranking",
                    }
                )
            elif outstanding > 0:
                planner_inputs.append(
                    {
                        "incident_id": inc.incident_id,
                        "incident_version": inc.version,
                        "zone_id": inc_zone,
                        "resource_id": rid,
                        "unit": unit,
                        "gross_quantity": gross_qty,
                        # The engine's reserved input represents all unfulfilled commitments.
                        "reserved_quantity": res_qty + tr_qty,
                        "fulfilled_quantity": ful_qty,
                        "priority_score": priority_score,
                        "waiting_minutes": waiting,
                        "emergency_review": emergency_review,
                        "reasons": [
                            f"Incident version {inc.version}, confidence {confidence_score}"
                        ],
                    }
                )

    zone_rows = s.execute(
        select(zone_assessments)
        .filter_by(disaster_id=scope, stale=0)
        .order_by(zone_assessments.c.zone_id, zone_assessments.c.computed_at.desc())
    ).all()
    seen_zones: set[str] = set()
    silent_zones = []
    for z in zone_rows:
        if z.zone_id in seen_zones:
            continue
        seen_zones.add(z.zone_id)
        silent_zones.append(
            {
                "assessment_id": z.assessment_id,
                "zone_id": z.zone_id,
                "zone_version": z.zone_version,
                "evidence_revision": z.evidence_revision,
                "classification": z.classification,
                "estimated_risk": z.estimated_risk,
                "confidence": z.confidence,
                "freshness": z.freshness,
                "outreach_candidate": bool(z.outreach_candidate),
                "suspected_unmet_demand": bool(z.suspected_unmet_demand),
                "recommended_action": z.recommended_action,
                "reason_codes": json.loads(z.reason_codes_json),
            }
        )

    reachable_filter = frozenset(reachable_set) if any_blocked else None
    snap_payload = {
        "disaster_id": scope,
        "warehouse_id": chosen_wh,
        "confirmed_demand": confirmed_demand,
        "estimated_demand": estimated_demand,
        "inventory": stock_views,
        "silent_zones": silent_zones,
        "blocked_zones": sorted(blocked_zones),
    }
    fp = hashlib.sha256(canonical_json(snap_payload)).hexdigest()
    return (
        chosen_wh,
        confirmed_demand,
        estimated_demand,
        incomplete_cases,
        stock_rows,
        stock_views,
        silent_zones,
        planner_inputs,
        reachable_filter,
        fp,
    )


@router.get(BASE + "/allocation-snapshot")
def get_allocation_snapshot(
    disaster_id: UUID,
    identity: Required,
    request: Request,
    warehouse_id: UUID | None = None,
) -> AllocationSnapshotView:
    scope = str(disaster_id)
    cutoff = now()
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        (
            chosen_wh,
            confirmed_demand,
            estimated_demand,
            incomplete_cases,
            stock_rows,
            stock_views,
            silent_zones,
            planner_inputs,
            reachable_filter,
            fp,
        ) = _collect_allocation_inputs(
            s, scope, str(warehouse_id) if warehouse_id else None, cutoff
        )

    runner = request.app.state.engine_runner
    loader = getattr(request.app.state, "engine_loader", None)
    unavailable = []
    recs_list = []
    escalations_list = []
    try:
        recs, escalations = recommend_allocations_adapter(
            tuple(planner_inputs),
            tuple(stock_rows),
            silent_zones=tuple(silent_zones),
            reachable_incidents=reachable_filter,
            settings=request.app.state.settings,
            runner=runner,
            **({"loader": loader} if loader else {}),
        )
        recs_list = [
            {
                "warehouse_id": chosen_wh,
                "incident_id": str(r.incident_id),
                "resource_id": str(r.resource_id),
                "unit": r.unit,
                "quantity": r.quantity,
                "reasons": list(r.reasons),
            }
            for r in recs
        ]
        escalations_list = list(escalations)
    except (EngineUnavailableError, EngineTimeoutError, EngineBusyError):
        unavailable.append("allocation")

    return AllocationSnapshotView(
        schema_version=1,
        disaster_id=disaster_id,
        as_of=cutoff,
        snapshot_fingerprint=fp,
        confirmed_demand=confirmed_demand,
        estimated_demand=estimated_demand,
        incomplete_cases=incomplete_cases,
        inventory=stock_views,
        silent_zones=silent_zones,
        recommendations=recs_list,
        unmet_escalations=escalations_list,
        unavailable_engines=unavailable,
    )


@router.post("/api/allocate")
@router.post(BASE + "/allocations/propose")
def propose_allocation_plan(
    disaster_id: UUID,
    item: ProposePlanRequest,
    identity: Required,
    request: Request,
) -> dict[str, Any]:
    """Create a proposed allocation plan from Arpit's engine. Never approves or reserves stock."""
    scope, pid = str(disaster_id), str(item.plan_id)
    cutoff = now()
    with reading(request.app.state.engine) as s:
        authorize(s, scope, identity, "coordinator")
        (
            chosen_wh,
            confirmed_demand,
            _,
            _,
            stock_rows,
            stock_views,
            silent_zones,
            planner_inputs,
            reachable_filter,
            fp,
        ) = _collect_allocation_inputs(
            s, scope, str(item.warehouse_id) if item.warehouse_id else None, cutoff
        )
    if not chosen_wh:
        raise Problem(404, "not_found")
    runner = request.app.state.engine_runner
    loader = getattr(request.app.state, "engine_loader", None)
    try:
        recs, escalations = recommend_allocations_adapter(
            tuple(planner_inputs),
            tuple(stock_rows),
            silent_zones=tuple(silent_zones),
            reachable_incidents=reachable_filter,
            settings=request.app.state.settings,
            runner=runner,
            **({"loader": loader} if loader else {}),
        )
    except EngineUnavailableError as exc:
        raise Problem(503, "engine_unavailable") from exc
    except EngineTimeoutError as exc:
        raise Problem(504, "request_timeout") from exc
    except EngineBusyError as exc:
        raise Problem(429, "rate_limited") from exc

    if not recs:
        raise Problem(409, "conflict")

    stock_by_res = {r["resource_id"]: r["version"] for r in stock_rows}
    inc_ver_by_id = {p["incident_id"]: p["incident_version"] for p in planner_inputs}
    expires_at = cutoff + timedelta(hours=item.expires_hours)
    proposal = Recommendation(
        schema_version=1,
        disaster_id=disaster_id,
        plan_id=item.plan_id,
        version=1,
        state="proposed",
        expires_at=expires_at,
        items=tuple(
            ProposedItem(
                incident_id=r.incident_id,
                incident_version=inc_ver_by_id[str(r.incident_id)],
                warehouse_id=UUID(chosen_wh),
                resource_id=r.resource_id,
                stock_version=stock_by_res[str(r.resource_id)],
                quantity=r.quantity,
                unit=r.unit,
            )
            for r in recs
        ),
    )
    prop_json = proposal.model_dump_json()
    at = stamp(cutoff)
    with write(request.app.state.engine) as s:
        actor = authorize(s, scope, identity, "coordinator")
        if s.scalar(select(plans.c.plan_id).filter_by(disaster_id=scope, plan_id=pid)):
            raise Problem(409, "conflict")
        s.execute(
            plans.insert().values(
                disaster_id=scope,
                plan_id=pid,
                proposal_json=prop_json,
                status="proposed",
                expires_at=stamp(expires_at),
                updated_at=at,
            )
        )
        s.execute(
            allocation_plan_states.insert().values(
                disaster_id=scope,
                plan_id=pid,
                plan_version=1,
                stale=0,
                stale_reason=None,
                snapshot_fingerprint=fp,
                algorithm_version="priority-allocation-v1",
                proposal_json=prop_json,
                updated_at=at,
            )
        )
        relevant_zone_ids = {p["zone_id"] for p in planner_inputs if p.get("zone_id")}
        zone_vers = {
            z["zone_id"]: {
                "assessment_id": z["assessment_id"],
                "zone_version": z["zone_version"],
                "evidence_revision": z["evidence_revision"],
            }
            for z in silent_zones
            if z["zone_id"] in relevant_zone_ids
        }
        s.execute(
            allocation_plan_contexts.insert().values(
                disaster_id=scope,
                plan_id=pid,
                warehouse_id=chosen_wh,
                inventory_versions_json=json.dumps(stock_by_res),
                incident_versions_json=json.dumps(inc_ver_by_id),
                zone_versions_json=json.dumps(zone_vers),
                escalations_json=json.dumps(list(escalations)),
                snapshot_json=json.dumps(
                    {
                        "confirmed_demand": confirmed_demand,
                        "inventory": stock_views,
                        "silent_zones": silent_zones,
                    }
                ),
                created_at=at,
            )
        )
        trace(s, scope, "plan.proposed", pid, request.state.correlation_id, actor.user)
    return {
        "schema_version": 1,
        "plan_id": pid,
        "items": [x.model_dump(mode="json") for x in proposal.items],
        "version": proposal.version,
        "status": "proposed",
        "stale": False,
        "escalations": list(escalations),
        "requires_medical_review": any(r["restricted_medical"] for r in stock_rows),
    }
