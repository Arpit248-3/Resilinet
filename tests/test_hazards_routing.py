"""Mandatory hazard authorization, freshness, graph routing, and dispatch safety gate tests."""

import secrets
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update

from backend.integrations import PermanentFailure
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.persistence import v1, v2, v3, v7
from backend.persistence.db import now, stamp, write
from backend.routing_ops import (
    commit_route_result,
    compute_route_plan,
    prepare_route_snapshot,
)
from backend.security import Identity, create_identity, hasher
from decision_engine.interfaces import Route
from decision_engine.routing import PathDetails, RouteReview
from tests.support import PATH, change, group_path, login_as, rows

BASE = f"/api/disasters/{SCOPE}"


def uid():
    return str(uuid4())


@pytest.fixture
def net(client, engine):
    """Provision scoped users, warehouse/inventory, incident, assignment, and two-route road graph."""
    zone = uid()
    wh = uid()
    res = uid()
    stock = uid()
    inc = uid()
    nodes = {k: uid() for k in ("A", "B", "C", "D", "E")}
    edges = {k: uid() for k in ("e1", "e2", "e3", "e4")}
    pw = secrets.token_hex(16)
    enc = hasher.hash(pw)
    ids = {}
    auth = {}
    at = stamp(now())

    with write(engine) as s:
        for name, role, inv in [
            ("hz_coord", "coordinator", 1),
            ("hz_vol", "volunteer", 0),
            ("hz_vol2", "volunteer", 0),
            ("hz_cit", "citizen", 0),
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
            v2.zones.insert().values(disaster_id=SCOPE, zone_id=zone, name="Z1", geometry_json="{}")
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh, zone_id=zone, name="Depot"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res, name="Water", unit="piece"
            )
        )
        s.execute(
            v2.inventory.insert().values(
                disaster_id=SCOPE,
                stock_id=stock,
                warehouse_id=wh,
                resource_id=res,
                on_hand=100,
                reserved=0,
                updated_at=at,
            )
        )

    for name in ids:
        auth[name] = login_as(client, name, pw)

    # Seed SOS + confirmed need + reserve + pickup so assignment is ready for routing/dispatch.
    ev = uid()
    assert (
        client.post(
            PATH,
            json={"schema_version": 1, "event_id": ev, "text": "Need water", "captured_at": at},
        ).status_code
        == 202
    )
    assert (
        client.put(group_path({"event_id": ev}), json=change(inc, create=True)).status_code == 200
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
                "needs": [{"resource_id": res, "quantity": 50, "unit": "piece"}],
            },
        ).status_code
        == 200
    )
    res_resp = client.post(
        f"{BASE}/allocations/reserve",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "incident_id": inc,
            "volunteer_id": ids["hz_vol"],
            "items": [{"warehouse_id": wh, "resource_id": res, "quantity": 20, "unit": "piece"}],
        },
        headers=auth["hz_coord"],
    )
    assert res_resp.status_code == 200
    aid = res_resp.json()["assignment_ids"][0]
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/pickup",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 1},
            headers=auth["hz_vol"],
        ).status_code
        == 200
    )

    # Create 5 nodes (E is disconnected) and two routes A->B->D (200m) and A->C->D (500m).
    coords = {
        "A": (12.90, 77.50),
        "B": (12.91, 77.51),
        "C": (12.92, 77.52),
        "D": (12.93, 77.53),
        "E": (12.95, 77.55),
    }
    for k, nid in nodes.items():
        lat, lon = coords[k]
        assert (
            client.put(
                f"{BASE}/roads/nodes/{nid}",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 0,
                    "name": f"Node-{k}",
                    "kind": "depot" if k == "A" else ("village" if k == "D" else "junction"),
                    "zone_id": zone,
                    "location": {"latitude": lat, "longitude": lon, "source": "gps"},
                },
                headers=auth["hz_coord"],
            ).status_code
            == 200
        )

    edge_specs = [
        (
            edges["e1"],
            nodes["A"],
            nodes["B"],
            100,
            0.0,
            ["walking", "motorcycle", "car", "truck"],
            None,
        ),
        (
            edges["e2"],
            nodes["B"],
            nodes["D"],
            100,
            0.0,
            ["walking", "motorcycle", "car", "truck"],
            None,
        ),
        (
            edges["e3"],
            nodes["A"],
            nodes["C"],
            250,
            0.1,
            ["walking", "motorcycle", "car", "truck"],
            None,
        ),
        (
            edges["e4"],
            nodes["C"],
            nodes["D"],
            250,
            0.1,
            ["walking", "motorcycle", "car", "truck"],
            None,
        ),
    ]
    for eid, src, dst, dist, sev, modes, mass_lim in edge_specs:
        assert (
            client.put(
                f"{BASE}/roads/edges/{eid}",
                json={
                    "schema_version": 1,
                    "request_id": uid(),
                    "expected_version": 0,
                    "source_node_id": src,
                    "destination_node_id": dst,
                    "distance_m": dist,
                    "baseline_hazard_severity": sev,
                    "allowed_modes": modes,
                    "mass_limit_kg": mass_lim,
                },
                headers=auth["hz_coord"],
            ).status_code
            == 200
        )

    assert (
        client.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 2,
                "from_node_id": nodes["A"],
                "to_node_id": nodes["D"],
                "transport_mode": "car",
            },
            headers=auth["hz_coord"],
        ).status_code
        == 200
    )
    return dict(
        zone=zone,
        wh=wh,
        res=res,
        stock=stock,
        inc=inc,
        aid=aid,
        nodes=nodes,
        edges=edges,
        ids=ids,
        auth=auth,
    )


def test_hazard_observation_auth_replay_contradiction_precaution_clearance(client, engine, net):
    e1 = net["edges"]["e1"]
    at = stamp(now())

    # 1. Citizen observation starts unverified (cannot close road automatically when mild).
    obs1 = {
        "schema_version": 1,
        "event_id": uid(),
        "road_id": e1,
        "hazard_type": "debris",
        "reported_severity": 0.2,
        "affected_modes": [],
        "location": {
            "geojson": {"type": "Point", "coordinates": [77.505, 12.905]},
            "accuracy_m": 15,
            "source": "gps",
        },
        "observed_at": at,
        "description": "Minor branches on shoulder",
    }
    r1 = client.post(f"{BASE}/hazards/observations", json=obs1, headers=net["auth"]["hz_cit"])
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["operational_state"] == "unverified" and d1["verification_status"] == "unverified"
    hid = d1["hazard_id"]

    # Exact replay of event_id creates zero duplicates; altered payload returns 409.
    r1_dup = client.post(f"{BASE}/hazards/observations", json=obs1, headers=net["auth"]["hz_cit"])
    assert r1_dup.status_code == 200 and r1_dup.json()["hazard_id"] == hid
    assert len(rows(engine, v7.hazard_reports)) == 1
    assert (
        client.post(
            f"{BASE}/hazards/observations",
            json={**obs1, "reported_severity": 0.3},
            headers=net["auth"]["hz_cit"],
        ).status_code
        == 409
    )

    # 2. Unauthorized citizen & volunteer cannot confirm block or clear hazard.
    dec_req = {
        "schema_version": 1,
        "request_id": uid(),
        "expected_version": 1,
        "decision": "confirmed_blocked",
        "effective_severity": 1.0,
        "blocked_modes": ["all"],
        "reason": "Confirmed collapse",
    }
    for actor in ("hz_cit", "hz_vol"):
        assert (
            client.post(
                f"{BASE}/hazards/{hid}/decision", json=dec_req, headers=net["auth"][actor]
            ).status_code
            == 403
        )

    # 3. Contradictory high-severity observation triggers under_review + preserves both reports!
    obs2 = {
        "schema_version": 1,
        "event_id": uid(),
        "road_id": e1,
        "hazard_type": "landslide",
        "reported_severity": 0.72,
        "affected_modes": ["car", "truck"],
        "observed_at": at,
        "description": "Half the lane slipped away",
    }
    r2 = client.post(f"{BASE}/hazards/observations", json=obs2, headers=net["auth"]["hz_vol"])
    assert r2.status_code == 200
    assert r2.json()["operational_state"] == "under_review" and r2.json()["conflict_flag"] is True
    assert len(rows(engine, v7.hazard_reports)) == 2

    # 4. Life-threatening unverified report triggers precautionary temporary restriction (never permanent closure).
    obs3 = {
        "schema_version": 1,
        "event_id": uid(),
        "road_id": net["edges"]["e2"],
        "hazard_type": "bridge_collapse",
        "reported_severity": 0.92,
        "affected_modes": ["car", "truck", "motorcycle", "walking"],
        "observed_at": at,
        "description": "Bridge deck cracked and sinking",
    }
    r3 = client.post(f"{BASE}/hazards/observations", json=obs3, headers=net["auth"]["hz_cit"])
    assert r3.status_code == 200
    assert r3.json()["operational_state"] == "temporarily_restricted"
    assert r3.json()["precautionary"] is True
    hid_bridge = r3.json()["hazard_id"]

    # A low-severity contradicting citizen report does NOT remove the precautionary restriction!
    obs4 = {
        "schema_version": 1,
        "event_id": uid(),
        "road_id": net["edges"]["e2"],
        "hazard_type": "other",
        "reported_severity": 0.1,
        "affected_modes": [],
        "observed_at": at,
        "description": "Traffic is moving normally",
    }
    r4 = client.post(f"{BASE}/hazards/observations", json=obs4, headers=net["auth"]["hz_cit"])
    assert r4.status_code == 200
    assert r4.json()["operational_state"] == "temporarily_restricted"
    assert r4.json()["conflict_flag"] is True

    # Coordinator confirms road closure, then later clears cleanly with evidence IDs.
    conf = client.post(
        f"{BASE}/hazards/{hid_bridge}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": r4.json()["hazard_version"],
            "decision": "confirmed_blocked",
            "effective_severity": 1.0,
            "blocked_modes": ["all"],
            "source_event_ids": [obs3["event_id"]],
            "reason": "Structural engineer confirmed bridge unsafe",
        },
        headers=net["auth"]["hz_coord"],
    )
    assert conf.status_code == 200 and conf.json()["operational_state"] == "confirmed_blocked"
    clr = client.post(
        f"{BASE}/hazards/{hid_bridge}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": conf.json()["version"],
            "decision": "cleared",
            "effective_severity": 0.0,
            "reason": "Bailey bridge installed and opened",
        },
        headers=net["auth"]["hz_coord"],
    )
    assert clr.status_code == 200 and clr.json()["operational_state"] == "cleared"


def test_stale_hazard_unknown_location_and_coordinate_ordering(client, engine, net):
    at = stamp(now())
    # 1. Unknown location & unlocated road edge allowed without inventing (0, 0) or road_id.
    unk = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "hazard_type": "flooding",
            "reported_severity": 0.65,
            "observed_at": at,
            "description": "Flooding heard near low pasture without GPS fix",
        },
        headers=net["auth"]["hz_vol"],
    )
    assert unk.status_code == 200
    rep = rows(engine, v7.hazard_reports)[0]
    assert rep.latitude is None and rep.longitude is None and rep.road_id is None

    # 2. Invalid / swapped GeoJSON coordinates rejected cleanly (422).
    for bad_loc in [
        {"geojson": {"type": "Point", "coordinates": [12.9, 120.5]}},  # swapped [lat, lon] > 90
        {"latitude": 12.9},  # unpaired longitude
        {"latitude": 95.0, "longitude": 77.5},  # out of range
        {
            "latitude": 12.9,
            "longitude": 77.5,
            "geojson": {"type": "Point", "coordinates": [12.9, 77.5]},
        },
    ]:
        bad = client.post(
            f"{BASE}/hazards/observations",
            json={
                "schema_version": 1,
                "event_id": uid(),
                "hazard_type": "debris",
                "reported_severity": 0.4,
                "location": bad_loc,
                "observed_at": at,
                "description": "Invalid coordinates",
            },
            headers=net["auth"]["hz_vol"],
        )
        assert bad.status_code == 422

    # 3. Stale hazard freshness: stale cleared becomes stale_unknown; stale blocked stays blocked!
    old_ts = stamp(now() - timedelta(hours=8))
    h_clear = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": net["edges"]["e1"],
            "hazard_type": "debris",
            "reported_severity": 0.3,
            "observed_at": at,
            "description": "Debris earlier",
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    client.post(
        f"{BASE}/hazards/{h_clear['hazard_id']}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "decision": "cleared",
            "effective_severity": 0.0,
            "reason": "Cleared temporarily",
        },
        headers=net["auth"]["hz_coord"],
    )
    h_blk = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": net["edges"]["e3"],
            "hazard_type": "flooding",
            "reported_severity": 0.9,
            "observed_at": at,
            "description": "Deep flood",
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    client.post(
        f"{BASE}/hazards/{h_blk['hazard_id']}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 1,
            "decision": "confirmed_blocked",
            "effective_severity": 1.0,
            "reason": "Water over road",
        },
        headers=net["auth"]["hz_coord"],
    )
    # Age timestamps beyond staleness_hours (6h).
    with write(engine) as s:
        s.execute(
            update(v7.authoritative_hazards).values(
                last_observed_at=old_ts, last_verified_at=old_ts
            )
        )
    exp = client.post(f"{BASE}/hazards/expire-stale", headers=net["auth"]["hz_coord"])
    assert exp.status_code == 200
    assert h_clear["hazard_id"] in exp.json()["expired_hazard_ids"]
    hazards_now = {
        h["hazard_id"]: h
        for h in client.get(f"{BASE}/hazards", headers=net["auth"]["hz_coord"]).json()
    }
    # Expired 'cleared' transitions to 'stale_unknown'; expired 'confirmed_blocked' stays blocked & stale!
    assert hazards_now[h_clear["hazard_id"]]["operational_state"] == "stale_unknown"
    assert hazards_now[h_blk["hazard_id"]]["operational_state"] == "confirmed_blocked"
    assert hazards_now[h_blk["hazard_id"]]["stale"] is True


def test_two_route_graph_closure_alternative_and_no_feasible_route(client, engine, net):
    aid = net["aid"]
    e1, e2, e3, e4 = (net["edges"][k] for k in ("e1", "e2", "e3", "e4"))

    # 1. Initial calculation selects A->B->D (200m) with A->C->D (500m) as alternative.
    r1 = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1, "request_id": uid()},
        headers=net["auth"]["hz_coord"],
    )
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["status"] == "feasible" and b1["distance_m"] == 200
    assert b1["road_ids"] == [e1, e2]
    assert b1["alternative"]["road_ids"] == [e3, e4] and b1["alternative"]["distance_m"] == 500
    # Calculating a route never marks an assignment dispatched!
    assert (
        client.get(f"{BASE}/assignments/{aid}", headers=net["auth"]["hz_coord"]).json()[
            "lifecycle_status"
        ]
        == "picked_up"
    )

    # 2. Confirm closure on e1 -> active route automatically becomes stale and queues recalculation!
    obs1 = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e1,
            "hazard_type": "landslide",
            "reported_severity": 0.9,
            "observed_at": stamp(now()),
            "description": "Road buried",
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    assert obs1["invalidated_routes"] == 1
    assert (
        client.post(
            f"{BASE}/hazards/{obs1['hazard_id']}/decision",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": obs1["hazard_version"],
                "decision": "confirmed_blocked",
                "effective_severity": 1.0,
                "blocked_modes": ["all"],
                "reason": "Blocked by boulder slide",
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 200
    )
    stale_view = client.get(
        f"{BASE}/assignments/{aid}/route", headers=net["auth"]["hz_coord"]
    ).json()
    assert stale_view["status"] == "stale" and stale_view["reason_code"] == "HAZARD_UPDATED"

    # 3. Dynamic recalculation chooses alternative [e3, e4] cleanly via Arpit's NetworkX planner!
    recalc = client.post(f"{BASE}/routes/recalculate", headers=net["auth"]["hz_coord"])
    assert recalc.status_code == 200
    alt_view = client.get(f"{BASE}/assignments/{aid}/route", headers=net["auth"]["hz_coord"]).json()
    assert alt_view["status"] == "feasible" and alt_view["distance_m"] == 500
    assert alt_view["road_ids"] == [e3, e4]
    assert alt_view["route_version"] == 2

    # 4. Now block the alternative route edge e3 as well -> BOTH routes closed -> no_feasible_route!
    obs2 = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e3,
            "hazard_type": "flooding",
            "reported_severity": 0.95,
            "observed_at": stamp(now()),
            "description": "Alternative flooded",
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    client.post(
        f"{BASE}/hazards/{obs2['hazard_id']}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": obs2["hazard_version"],
            "decision": "confirmed_blocked",
            "effective_severity": 1.0,
            "blocked_modes": ["all"],
            "reason": "Both routes closed",
        },
        headers=net["auth"]["hz_coord"],
    )
    none_res = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1},
        headers=net["auth"]["hz_coord"],
    )
    assert none_res.status_code == 200
    nb = none_res.json()
    assert nb["status"] == "no_feasible_route"
    assert nb["reason_code"] == "KNOWN_ROAD_CLOSURES"
    assert nb["requires_manual_review"] is True
    assert nb["distance_m"] is None and not nb["road_ids"] and not nb["geometry"]
    # Stock reservation remains preserved while assignment stays held.
    assert (
        client.get(f"{BASE}/assignments/{aid}", headers=net["auth"]["hz_coord"]).json()["items"][0][
            "in_transit_qty"
        ]
        == 20
    )
    assert len(nb["history"]) == 3


def test_disconnected_graph_modes_mass_limits_and_malformed_engine_output(
    client, engine, settings, net
):
    aid = net["aid"]
    # 1. Unsupported travel mode rejected cleanly (422).
    assert (
        client.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "from_node_id": net["nodes"]["A"],
                "to_node_id": net["nodes"]["D"],
                "transport_mode": "helicopter",
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 422
    )

    # 2. Disconnected destination node E produces DISCONNECTED_GRAPH without fabricated path.
    assert (
        client.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "from_node_id": net["nodes"]["A"],
                "to_node_id": net["nodes"]["E"],
                "transport_mode": "car",
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 200
    )
    disc = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1},
        headers=net["auth"]["hz_coord"],
    ).json()
    assert disc["status"] == "no_feasible_route" and disc["reason_code"] == "DISCONNECTED_GRAPH"

    # 3. Vehicle weight/mode restrictions: point A->D with truck (mass_limit=1500 on e1, walking-only on e3).
    assert (
        client.put(
            f"{BASE}/roads/edges/{net['edges']['e1']}",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "source_node_id": net["nodes"]["A"],
                "destination_node_id": net["nodes"]["B"],
                "distance_m": 100,
                "mass_limit_kg": 1500,
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/roads/edges/{net['edges']['e3']}",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 1,
                "source_node_id": net["nodes"]["A"],
                "destination_node_id": net["nodes"]["C"],
                "distance_m": 250,
                "allowed_modes": ["walking"],
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/assignments/{aid}/route-target",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 4,
                "from_node_id": net["nodes"]["A"],
                "to_node_id": net["nodes"]["D"],
                "transport_mode": "truck",
                "vehicle_mass_kg": 2500,
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 200
    )
    heavy = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1},
        headers=net["auth"]["hz_coord"],
    ).json()
    assert heavy["status"] == "no_feasible_route" and heavy["reason_code"] == "VEHICLE_RESTRICTED"

    # 4. Malformed / unsafe engine output violating mass limit or traversing hazard-blocked edge MUST be rejected!
    with write(engine) as s:
        sh = s.scalar(
            v3.sessions.select()
            .with_only_columns(v3.sessions.c.session_hash)
            .where(v3.sessions.c.user_id == net["ids"]["hz_coord"])
        )
    coord_ident = Identity(user=net["ids"]["hz_coord"], session_hash=sh)
    snap = prepare_route_snapshot(engine, settings, SCOPE, UUID(aid), coord_ident)
    # Stub illegally returns overweight/blocked edge e1 in a "found" route!
    bad_review = RouteReview(
        as_of=snap.as_of,
        primary=PathDetails(
            route=Route(
                "found",
                (UUID(net["edges"]["e1"]), UUID(net["edges"]["e2"])),
                200,
                ("rogue route",),
            ),
            node_ids=(UUID(net["nodes"]["A"]), UUID(net["nodes"]["B"]), UUID(net["nodes"]["D"])),
            geometry=None,
            weighted_cost=200.0,
            warnings=(),
        ),
        alternative=None,
        excluded=(),
    )
    with pytest.raises(PermanentFailure, match="mass limit"):
        compute_route_plan(settings, snap, engine_fn=lambda: bad_review)

    # Adding a confirmed hazard block on e1 rejects the same rogue output as traversing a blocked edge.
    hz_obs = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": net["edges"]["e1"],
            "hazard_type": "flooding",
            "reported_severity": 0.95,
            "observed_at": stamp(now()),
            "description": "Bridge washed out",
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    client.post(
        f"{BASE}/hazards/{hz_obs['hazard_id']}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": hz_obs["hazard_version"],
            "decision": "confirmed_blocked",
            "effective_severity": 1.0,
            "blocked_modes": ["all"],
            "reason": "Confirmed washed out",
        },
        headers=net["auth"]["hz_coord"],
    )
    snap_blocked = prepare_route_snapshot(engine, settings, SCOPE, UUID(aid), coord_ident)
    with pytest.raises(PermanentFailure, match="blocked edge"):
        compute_route_plan(settings, snap_blocked, engine_fn=lambda: bad_review)


def test_stale_late_route_finish_and_destination_mode_invalidation(client, engine, settings, net):
    aid = net["aid"]
    with write(engine) as s:
        sh = s.scalar(
            v3.sessions.select()
            .with_only_columns(v3.sessions.c.session_hash)
            .where(v3.sessions.c.user_id == net["ids"]["hz_coord"])
        )
    coord_ident = Identity(user=net["ids"]["hz_coord"], session_hash=sh)

    # Worker A snapshots before Worker B; Worker B finishes first!
    snap_old = prepare_route_snapshot(engine, settings, SCOPE, UUID(aid), coord_ident)
    snap_new = prepare_route_snapshot(engine, settings, SCOPE, UUID(aid), coord_ident)
    out_new = compute_route_plan(settings, snap_new)
    res_new = commit_route_result(engine, SCOPE, coord_ident, snap_new, out_new, uuid4())
    assert res_new.superseded is False and res_new.route_version == 1

    out_old = compute_route_plan(settings, snap_old)
    res_old = commit_route_result(engine, SCOPE, coord_ident, snap_old, out_old, uuid4())
    # Late finish must NOT overwrite newer route!
    assert res_old.superseded is True and res_old.route_id == res_new.route_id
    recs = {r.route_id: r for r in rows(engine, v7.route_records)}
    assert sum(1 for r in recs.values() if r.status == "superseded") == 1

    # Destination change invalidates current route immediately.
    chg = client.put(
        f"{BASE}/assignments/{aid}/route-target",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 3,
            "from_node_id": net["nodes"]["A"],
            "to_node_id": net["nodes"]["C"],
            "transport_mode": "car",
        },
        headers=net["auth"]["hz_coord"],
    )
    assert chg.status_code == 200 and chg.json()["status"] == "stale"
    assert chg.json()["reason_code"] == "DESTINATION_CHANGED"


def test_atomic_dispatch_gate_after_hazard_change_and_offline_volunteer(client, engine, net):
    aid = net["aid"]
    e1 = net["edges"]["e1"]

    # 1. Calculate valid route first.
    calc = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1},
        headers=net["auth"]["hz_coord"],
    )
    assert calc.status_code == 200 and calc.json()["status"] == "feasible"
    route1_id = calc.json()["route_id"]

    # 2. Hazard changes AFTER route calculation -> dispatch gate MUST refuse (409 route_stale)!
    obs = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e1,
            "hazard_type": "flooding",
            "reported_severity": 0.95,
            "observed_at": stamp(now()),
            "description": "Sudden flash flood",
        },
        headers=net["auth"]["hz_cit"],
    ).json()
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/dispatch",
            json={
                "schema_version": 1,
                "request_id": uid(),
                "expected_version": 3,
                "override_reason": "Trying to bypass closed flood road",
            },
            headers=net["auth"]["hz_coord"],
        ).status_code
        == 409
    )

    # Even if volunteer tries dispatching against stale route without coordinator, refused and held at picked_up!
    assert (
        client.post(
            f"{BASE}/assignments/{aid}/dispatch",
            json={"schema_version": 1, "request_id": uid(), "expected_version": 3},
            headers=net["auth"]["hz_vol"],
        ).status_code
        == 409
    )
    assert (
        client.get(f"{BASE}/assignments/{aid}", headers=net["auth"]["hz_vol"]).json()[
            "lifecycle_status"
        ]
        == "picked_up"
    )

    # 3. Confirm block on e1, recalculate alternative [e3, e4], volunteer acknowledges offline route, and dispatch succeeds!
    client.post(
        f"{BASE}/hazards/{obs['hazard_id']}/decision",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": obs["hazard_version"],
            "decision": "confirmed_blocked",
            "effective_severity": 1.0,
            "blocked_modes": ["all"],
            "reason": "Confirmed submerged",
        },
        headers=net["auth"]["hz_coord"],
    )
    calc2 = client.post(
        f"{BASE}/assignments/{aid}/route/calculate",
        json={"schema_version": 1},
        headers=net["auth"]["hz_vol"],
    ).json()
    assert calc2["status"] == "feasible" and calc2["route_id"] != route1_id
    ack = client.post(
        f"{BASE}/assignments/{aid}/route/ack",
        json={
            "schema_version": 1,
            "request_id": uid(),
            "expected_version": 3,
            "route_id": calc2["route_id"],
        },
        headers=net["auth"]["hz_vol"],
    ).json()
    assert (
        ack["requires_acknowledgement"] is False
        and ack["volunteer_ack_route_id"] == calc2["route_id"]
    )
    assert "offline_caveat" in ack and ack["map_tiles_status"] == "unavailable_degraded"

    disp = client.post(
        f"{BASE}/assignments/{aid}/dispatch",
        json={"schema_version": 1, "request_id": uid(), "expected_version": 3},
        headers=net["auth"]["hz_vol"],
    )
    assert disp.status_code == 200 and disp.json()["lifecycle_status"] == "in_transit"

    # 4. Subsequent hazard update on an already dispatched volunteer's route marks route stale + requires_acknowledgement!
    e3 = net["edges"]["e3"]
    obs_live = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e3,
            "hazard_type": "landslide",
            "reported_severity": 0.9,
            "observed_at": stamp(now()),
            "description": "Rockfall while volunteer in transit",
        },
        headers=net["auth"]["hz_cit"],
    )
    assert obs_live.status_code == 200
    rt_after = client.get(f"{BASE}/assignments/{aid}/route", headers=net["auth"]["hz_vol"]).json()
    assert rt_after["status"] == "stale" and rt_after["requires_acknowledgement"] is True
    assert rt_after["freshness_status"] == "stale"

    # 5. Simulation data cannot contaminate a live (simulation_mode=False) disaster graph!
    sim_bad = client.post(
        f"{BASE}/hazards/observations",
        json={
            "schema_version": 1,
            "event_id": uid(),
            "road_id": e1,
            "hazard_type": "flooding",
            "reported_severity": 0.9,
            "observed_at": stamp(now()),
            "description": "Synthetic sim hazard leaked to real disaster",
            "simulation_mode": True,
            "scenario_id": "flood-v1",
        },
        headers=net["auth"]["hz_coord"],
    )
    assert (
        sim_bad.status_code == 409
        and sim_bad.json()["error"]["code"] == "simulation_contamination_blocked"
    )
