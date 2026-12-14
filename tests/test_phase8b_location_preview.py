"""Regression tests for Phase 8B M1 (StructuredLocation) and M2 (Coordinator Report Preview)."""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import update

from backend.engine_adapter import (
    ArpitIntelligenceAdapter,
    build_structured_location,
)
from backend.integrations import AnalysisInput, arpit_probes
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.persistence import v1, v2, v3, v5
from backend.persistence.db import now, stamp, write
from backend.schemas import SOS
from backend.security import create_identity, hasher
from backend.worker import process_one
from intelligence import interfaces as if_mod
from tests.support import change, group_path, login_as, rows
from tests.test_sync import sync

BASE = f"/api/disasters/{SCOPE}"


def _uid() -> str:
    return str(uuid4())


def _seed_env(engine, settings):
    pw = secrets.token_hex(16)
    enc = hasher.hash(pw)
    zone_id = _uid()
    other_disaster = _uid()
    coord_id = _uid()
    cit_id = _uid()
    vol_id = _uid()
    other_coord_id = _uid()
    at = stamp(now())
    with write(engine) as s:
        s.execute(
            v1.disasters.insert().values(
                disaster_id=other_disaster,
                name="Other Disaster",
                status="active",
                updated_at=at,
            )
        )
        s.execute(
            v2.zones.insert().values(
                disaster_id=SCOPE, zone_id=zone_id, name="Willow Bend", geometry_json="{}"
            )
        )
        s.execute(
            v5.zone_telemetry.insert().values(
                disaster_id=SCOPE,
                zone_id=zone_id,
                version=1,
                evidence_revision=1,
                population_estimate=600,
                hazard_severity=0.8,
                connectivity_estimate=0.5,
                connectivity_status="degraded",
                last_observation_at=at,
                evidence_coverage=0.8,
                updated_at=at,
            )
        )
        for uid_val, uname, role, disc in (
            (coord_id, "coord_p8b", "coordinator", SCOPE),
            (cit_id, "cit_p8b", "citizen", SCOPE),
            (vol_id, "vol_p8b", "volunteer", SCOPE),
            (other_coord_id, "ocoord_p8b", "coordinator", other_disaster),
        ):
            create_identity(s, uid_val, uname, enc)
            s.execute(
                v1.memberships.insert().values(
                    disaster_id=disc, user_id=uid_val, role="reporter", status="active"
                )
            )
            s.execute(
                v3.grants.insert().values(
                    disaster_id=disc,
                    user_id=uid_val,
                    role=role,
                    inventory_write=int(role == "coordinator"),
                )
            )
    client = TestClient(create_app(settings, arpit_probes()))
    return {
        "client": client,
        "pw": pw,
        "zone_id": zone_id,
        "other_disaster": other_disaster,
        "coord_h": login_as(client, "coord_p8b", pw),
        "cit_h": login_as(client, "cit_p8b", pw),
        "vol_h": login_as(client, "vol_p8b", pw),
        "other_coord_h": login_as(client, "ocoord_p8b", pw),
    }


def test_structured_location_edge_cases_and_trust_separation():
    cur = now()
    # 1. Missing / legacy location remains None -> location_status == unknown, never (0, 0).
    loc_none, reasons_none = build_structured_location(
        if_mod, None, report_captured_at=cur, as_of=cur
    )
    assert loc_none is None
    assert reasons_none == ()

    # 2. Invalid / non-finite / out-of-range / unpaired / negative accuracy / null-island rejected safely.
    bad = SimpleNamespace(
        latitude=95.0,
        longitude=float("nan"),
        accuracy_m=-12.0,
        source="gps",
        landmark="   ",
        captured_at=cur - timedelta(hours=12),
    )
    loc_bad, reasons_bad = build_structured_location(if_mod, bad, report_captured_at=cur, as_of=cur)
    assert loc_bad is not None
    assert loc_bad.coordinates is None
    assert loc_bad.has_coordinates is False
    assert loc_bad.accuracy_m is None
    assert loc_bad.verified is False
    assert any("Out-of-range or non-finite coordinates" in r for r in reasons_bad)
    assert any("Invalid GPS accuracy" in r for r in reasons_bad)
    assert any("stale" in r.lower() for r in reasons_bad)

    # Null-island (0, 0) with unknown source and no precision is ignored rather than treated as Ocean GPS.
    null_island = SimpleNamespace(
        latitude=0.0,
        longitude=0.0,
        accuracy_m=None,
        source="unknown",
        landmark=None,
        captured_at=None,
    )
    loc_ni, reasons_ni = build_structured_location(if_mod, null_island, report_captured_at=cur)
    assert loc_ni is None
    assert any("(0, 0)" in r for r in reasons_ni)

    # Skewed future location timestamp flags review.
    skewed = SimpleNamespace(
        latitude=12.91,
        longitude=77.52,
        accuracy_m=1.0,
        source="gps",
        landmark=None,
        captured_at=cur + timedelta(hours=1),
    )
    loc_skew, reasons_skew = build_structured_location(
        if_mod, skewed, report_captured_at=cur, as_of=cur
    )
    assert loc_skew is not None and loc_skew.verified is False
    assert any("ahead of report capture" in r for r in reasons_skew)


def test_structured_location_flows_through_worker_and_preserves_verification_boundary(
    engine, settings, monkeypatch
):
    from intelligence import sos

    captured = {}
    extract = sos.extract_sos

    def observe(item):
        captured[item.text] = item.structured_location
        return extract(item)

    monkeypatch.setattr(sos, "extract_sos", observe)
    env = _seed_env(engine, settings)
    c = env["client"]
    cur = now()
    adapter = ArpitIntelligenceAdapter(settings)

    # A: Device GPS only (high accuracy 2m, NO place name in text or landmark) -> device_gps_only, unverified!
    ev_gps = _uid()
    # B: Landmark only -> structured_landmark, unverified.
    ev_landmark = _uid()
    # C: Both GPS and text/landmark + zone_id -> reported_and_device_location.
    ev_both = _uid()
    # D: Legacy / no GPS, no landmark -> unknown.
    ev_none = _uid()

    batch = [
        {
            "schema_version": 1,
            "event_id": ev_gps,
            "text": "Drinking water is exhausted for family.",
            "captured_at": stamp(cur),
            "location": {
                "latitude": 12.9125,
                "longitude": 77.5082,
                "accuracy_m": 2.0,
                "source": "gps",
                "captured_at": stamp(cur),
            },
        },
        {
            "schema_version": 1,
            "event_id": ev_landmark,
            "text": "Water needed urgently.",
            "captured_at": stamp(cur),
            "location": {"source": "manual", "landmark": "North School"},
        },
        {
            "schema_version": 1,
            "event_id": ev_both,
            "text": "Four people trapped upstairs need rescue.",
            "captured_at": stamp(cur),
            "zone_id": env["zone_id"],
            "location": {
                "latitude": 12.915,
                "longitude": 77.511,
                "accuracy_m": 15.0,
                "source": "gps",
                "landmark": "Willow Bend",
                "captured_at": stamp(cur),
            },
        },
        {
            "schema_version": 1,
            "event_id": ev_none,
            "text": "Someone needs medical help urgently.",
            "captured_at": stamp(cur),
        },
    ]
    res_list = sync(c, *batch, headers=env["cit_h"])
    assert all(r["status"] == "accepted" for r in res_list)

    for _ in range(4):
        assert process_one(engine, settings, "w-m1", adapter)
    assert not process_one(engine, settings, "w-m1", adapter)

    assert captured[batch[2]["text"]] == if_mod.StructuredLocation(
        coordinates=(12.915, 77.511),
        has_coordinates=True,
        source="gps",
        accuracy_m=15.0,
        landmark="Willow Bend",
        captured_at=cur,
        verified=False,
    )
    assert not getattr(captured[batch[3]["text"]], "coordinates_present", False)
    by_event = {r.event_id: json.loads(r.output_json) for r in rows(engine, v5.report_intelligence)}
    assert by_event[ev_gps]["location_status"] == "device_gps_only"
    assert by_event[ev_gps]["device_location_present"] is True
    assert by_event[ev_gps]["reported_incident_location_present"] is False
    assert by_event[ev_gps]["verified_location"] is False
    assert all("12.9125" not in r for r in by_event[ev_gps]["reasons"])

    assert by_event[ev_landmark]["location_status"] == "structured_landmark"
    assert by_event[ev_landmark]["reported_incident_location_present"] is True
    assert by_event[ev_landmark]["verified_location"] is False

    assert by_event[ev_both]["location_status"] == "reported_and_device_location"
    assert by_event[ev_both]["verified_location"] is False
    # ev_both had zone_id explicitly passed on SOS -> interval bounds resolve from zone telemetry while priority stays None until demand is confirmed.
    assert by_event[ev_both]["score_min"] is not None and by_event[ev_both]["score_max"] is not None
    assert by_event[ev_both]["priority_score"] is None

    assert by_event[ev_none]["location_status"] == "unknown"
    assert "location" in by_event[ev_none]["unknown_fields"]

    # Corroborated vs conflicting observations on the same incident never overwrite human override.
    inc_id = _uid()
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_both}),
            json=change(inc_id, create=True),
            headers=env["coord_h"],
        ).status_code
        == 200
    )
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_landmark}),
            json=change(inc_id, create=False),
            headers=env["coord_h"],
        ).status_code
        == 200
    )
    # Apply coordinator override first, then add another unverified device GPS observation.
    inc_ver = c.get(f"{BASE}/incidents/{inc_id}/assessment", headers=env["coord_h"]).json()[
        "incident_version"
    ]
    assert (
        c.post(
            f"{BASE}/incidents/{inc_id}/override",
            json={
                "schema_version": 1,
                "request_id": _uid(),
                "expected_version": inc_ver,
                "reason": "Coordinator verified school sector priority",
                "priority_score": 0.91,
                "emergency_review": True,
                "zone_id": env["zone_id"],
            },
            headers=env["coord_h"],
        ).status_code
        == 200
    )
    ev_distant = _uid()
    assert (
        sync(
            c,
            {
                "schema_version": 1,
                "event_id": ev_distant,
                "text": "I am at relief camp, family trapped near distant canal.",
                "captured_at": stamp(now()),
                "location": {
                    "latitude": 12.96,
                    "longitude": 77.59,
                    "accuracy_m": 8.0,
                    "source": "gps",
                    "landmark": "Relief Camp South",
                },
            },
            headers=env["cit_h"],
        )[0]["status"]
        == "accepted"
    )
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_distant}),
            json=change(inc_id, create=False),
            headers=env["coord_h"],
        ).status_code
        == 200
    )
    while process_one(engine, settings, "w-m1", adapter):
        pass

    assess = c.get(f"{BASE}/incidents/{inc_id}/assessment", headers=env["coord_h"]).json()
    assert assess["priority_score"] == 0.91
    assert assess["override_stale"] is True
    latest_distant = next(h for h in assess["history"] if h["event_id"] == ev_distant)
    assert latest_distant["output"]["verified_location"] is False
    assert any("Conflicting landmarks" in r for r in latest_distant["output"]["review_reasons"])
    assert any("distant coordinates" in r for r in latest_distant["output"]["review_reasons"])

    # Live analysis endpoint also respects StructuredLocation.
    live = c.post(
        f"{BASE}/intelligence/analyze",
        json={
            "schema_version": 1,
            "text": "Drinking water exhausted.",
            "location": {
                "latitude": 12.91,
                "longitude": 77.52,
                "accuracy_m": 10.0,
                "source": "gps",
            },
        },
        headers=env["coord_h"],
    )
    assert live.status_code == 200, live.text
    assert live.json()["location_status"] == "device_gps_only"
    assert live.json()["verified_location"] is False

    # Legacy adapter path without valid coordinates ignores bogus data without losing NLP.
    sos_direct = SOS(
        schema_version=1,
        event_id=UUID(_uid()),
        text="Five people trapped on roof need rescue.",
        captured_at=cur,
    )
    res_direct = adapter.analyze_snapshot(AnalysisInput(UUID(SCOPE), 1, sos_direct))
    assert "rescue" in res_direct.needs
    assert res_direct.location_status == "text_reported"
    assert res_direct.device_location_present is False
    assert res_direct.verified_location is False

    sos_no_loc = SOS(
        schema_version=1,
        event_id=UUID(_uid()),
        text="Five people trapped need rescue.",
        captured_at=cur,
    )
    res_no_loc = adapter.analyze_snapshot(AnalysisInput(UUID(SCOPE), 1, sos_no_loc))
    assert "rescue" in res_no_loc.needs
    assert res_no_loc.location_status == "unknown"


def test_coordinator_report_preview_privacy_states_and_authorization(engine, settings):
    env = _seed_env(engine, settings)
    c = env["client"]
    cur = now()
    adapter = ArpitIntelligenceAdapter(settings)

    ev_done = _uid()
    ev_pending = _uid()
    ev_failed = _uid()
    ev_private_addr = _uid()

    # Submit guest & citizen reports containing PII/private residences in text/landmark.
    guest_res = c.post(
        f"{BASE}/sos",
        json={
            "schema_version": 1,
            "event_id": ev_done,
            "text": "Patient name: Ramesh. Call +91 98765 43210. Four people need water and rescue near Canal Bridge.",
            "captured_at": stamp(cur),
            "zone_id": env["zone_id"],
            "location": {
                "latitude": 12.9279,
                "longitude": 77.6271,
                "accuracy_m": 11.0,
                "source": "gps",
                "landmark": "Canal Bridge",
                "captured_at": stamp(cur),
            },
        },
    )
    assert guest_res.status_code == 202
    cap_tok = guest_res.json()["capability_token"]

    assert all(
        r["status"] == "accepted"
        for r in sync(
            c,
            {
                "schema_version": 1,
                "event_id": ev_pending,
                "text": "Need medicine urgently.",
                "captured_at": stamp(cur + timedelta(seconds=1)),
            },
            {
                "schema_version": 1,
                "event_id": ev_failed,
                "text": "Flooded road need shelter.",
                "captured_at": stamp(cur + timedelta(seconds=2)),
            },
            {
                "schema_version": 1,
                "event_id": ev_private_addr,
                "text": "Two people need food urgently. Email test.user@example.com.",
                "captured_at": stamp(cur + timedelta(seconds=3)),
                "zone_id": env["zone_id"],
                "location": {
                    "source": "manual",
                    "landmark": "Flat 204, Sharma Residence, 42 Oak St",
                },
            },
            headers=env["cit_h"],
        )
    )

    # Force ev_failed job to manual_review, run worker only on ev_done & ev_private_addr, leave ev_pending pending.
    with write(engine) as s:
        s.execute(
            update(v1.jobs)
            .where(v1.jobs.c.disaster_id == SCOPE, v1.jobs.c.event_id == ev_failed)
            .values(status="manual_review", last_error_code="engine_failure")
        )
        s.execute(
            update(v1.jobs)
            .where(v1.jobs.c.disaster_id == SCOPE, v1.jobs.c.event_id == ev_pending)
            .values(next_retry_at=stamp(cur + timedelta(hours=1)))
        )

    assert process_one(engine, settings, "w-m2", adapter)
    assert process_one(engine, settings, "w-m2", adapter)

    # Authorization boundaries: unauthenticated / citizen / volunteer / cross-disaster denied.
    assert c.get("/api/dashboard", params={"disaster_id": SCOPE}).status_code == 401
    assert (
        c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=env["cit_h"]).status_code
        == 403
    )
    assert (
        c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=env["vol_h"]).status_code
        == 403
    )
    assert (
        c.get(
            "/api/dashboard", params={"disaster_id": SCOPE}, headers=env["other_coord_h"]
        ).status_code
        == 403
    )
    guest_st = c.get(f"{BASE}/reports/{ev_done}/status", headers={"X-Report-Capability": cap_tok})
    assert guest_st.status_code == 200
    for hidden in ("summary", "needs", "landmark", "text", "location", "98765", "12.9279"):
        assert hidden not in guest_st.text

    dash = c.get("/api/dashboard", params={"disaster_id": SCOPE}, headers=env["coord_h"])
    assert dash.status_code == 200, dash.text
    dash_text = dash.text
    # PII, raw prose, phone numbers, emails, private residence, and precise citizen GPS never appear in preview!
    for forbidden in (
        "98765 43210",
        "Ramesh",
        "test.user@example.com",
        "Flat 204",
        "Sharma Residence",
        "42 Oak St",
        "12.9279",
        "77.6271",
        "original_json",
    ):
        assert forbidden not in dash_text

    by_id = {r["event_id"]: r for r in dash.json()["reports"]}
    done_row = by_id[ev_done]
    assert done_row["assessment_status"] == "available"
    assert set(done_row["needs"]) >= {"water", "rescue"}
    assert done_row["emergency_review"] is True
    assert done_row["requires_review"] is True
    assert done_row["zone_name"] == "Willow Bend"
    assert done_row["landmark"] == "Canal Bridge"
    assert done_row["location_status"] == "reported_and_device_location"
    assert done_row["summary"].startswith("Needs:")

    priv_row = by_id[ev_private_addr]
    assert priv_row["assessment_status"] == "available"
    assert priv_row["zone_name"] == "Willow Bend"
    assert priv_row["landmark"] is None  # private residence landmark withheld cleanly!

    pend_row = by_id[ev_pending]
    assert pend_row["assessment_status"] == "pending"
    assert pend_row["summary"] is None
    assert pend_row["needs"] is None
    assert pend_row["emergency_review"] is None
    assert pend_row["requires_review"] is None

    fail_row = by_id[ev_failed]
    assert fail_row["assessment_status"] == "failed"
    assert fail_row["summary"] is None
    assert fail_row["emergency_review"] is None

    # Superseded / re-linked report (version=2 pending) does not surface stale version=1 assessment.
    assert (
        c.put(
            group_path({"disaster_id": SCOPE, "event_id": ev_done}),
            json=change(_uid(), create=True),
            headers=env["coord_h"],
        ).status_code
        == 200
    )
    dash_after = c.get(
        "/api/dashboard", params={"disaster_id": SCOPE}, headers=env["coord_h"]
    ).json()
    relinked_row = {r["event_id"]: r for r in dash_after["reports"]}[ev_done]
    assert relinked_row["assessment_status"] == "pending"
    assert relinked_row["summary"] is None
    assert relinked_row["emergency_review"] is None

    # Authorized coordinator detail view exposes sanitized assessment preview + zone_name safely.
    coord_detail = c.get(f"{BASE}/reports/{ev_private_addr}", headers=env["coord_h"])
    assert coord_detail.status_code == 200
    cd = coord_detail.json()
    assert cd["assessment_status"] == "available"
    assert cd["zone_name"] == "Willow Bend"
    assert "Needs:" in cd["summary"]
    # Citizen detail view omits internal coordinator review arrays.
    cit_detail = c.get(f"{BASE}/reports/{ev_private_addr}", headers=env["cit_h"]).json()
    assert cit_detail.get("review_reasons") is None


def test_untrusted_preview_strings_and_malformed_metadata():
    from backend.privacy import build_report_preview

    def preview(**data):
        return build_report_preview(
            processing_status="completed",
            active_output_json=json.dumps(data),
            emergency_review_col=None,
            requires_review_col=None,
            landmark="Patient diagnosis: private information",
            has_coords=True,
        )

    row = preview(
        needs=["water"],
        categories=["flood", "private diagnosis", "9876543210"],
        review_reasons=["My address is Pine Boulevard", {"nested": "private"}],
    )
    assert row["landmark"] is None
    assert row["categories"] == ["flood"]
    assert "private" not in json.dumps(row) and "Pine" not in json.dumps(row)
    assert preview(categories=42, location_status={})["assessment_status"] == "failed"
