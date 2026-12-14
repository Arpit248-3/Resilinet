import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import event

from backend.main import create_app
from backend.maintenance import DEMO_DISASTER as SCOPE
from backend.persistence import v1, v2, v4
from backend.persistence.db import now, stamp, write
from backend.worker import claim, process_one
from tests.support import PATH, change, group_path, rows


def uid():
    return str(uuid4())


def body(*items, scope=SCOPE):
    return dict(schema_version=1, disaster_id=scope, batch_id=uid(), events=list(items))


def sync(client, *items, **kwargs):
    response = client.post("/api/sync", json=body(*items), **kwargs)
    assert response.status_code == 200, response.text
    return response.json()["results"]


def correction(parent, version=1):
    return {
        **parent,
        "event_id": uid(),
        "text": "amended",
        "corrects_event_id": parent["event_id"],
        "expected_version": version,
        "event_type": "correction",
    }


def progress(client, item, **kwargs):
    url = group_path(item).removesuffix("incident") + "status?details=true"
    return client.get(url, **kwargs)


def test_lost_ack_and_canonical_identity(client, engine, item):
    item["location"] = {"latitude": -0.0, "longitude": 72, "accuracy_m": 5.0}
    (first,) = sync(client, item)
    assert first["status"] == "accepted" and first["server_ref"] == item["event_id"]
    # Simulate a dropped acknowledgement, new transport metadata and an equivalent offset.
    replay = {
        **item,
        "captured_at": "2026-12-13T18:15:01Z",
        "location": {"longitude": 72.0, "latitude": 0, "accuracy_m": 5, "source": "unknown"},
        "retry_count": 3,
        "batch_position": 4,
    }
    (again,) = sync(client, replay)
    assert again == {**first, "status": "duplicate"}
    assert client.post(PATH, json=item).json()["job_id"] == first["job_id"]
    for modification in ({"text": "replaced"}, {"location": None}, {"affected_people": 4}):
        (conflict,) = sync(client, {**item, **modification})
        assert conflict["status"] == "conflict" and conflict["received_at"] is None
        assert conflict["job_id"] is None and conflict["server_ref"] is None
    assert (
        len(rows(engine, v1.jobs))
        == len(rows(engine, v1.reports))
        == len(rows(engine, v1.audit))
        == 1
    )
    assert not rows(engine, v1.incidents)
    (stored,) = rows(engine, v4.events)
    assert len(stored.fingerprint) == 64
    assert (
        json.loads(rows(engine, v1.reports)[0].original_json)["captured_at"] == item["captured_at"]
    )


def test_mixed_and_ambiguous_inputs(client, engine, item):
    wrong = {**item, "event_id": uid(), "location": {"latitude": 999, "longitude": 30}}
    last = {**item, "event_id": uid(), "location": None}
    results = sync(client, item, wrong, {"event_id": "bad"}, None, last, item)
    assert [r["status"] for r in results] == [
        "accepted",
        "invalid",
        "invalid",
        "invalid",
        "accepted",
        "duplicate",
    ]
    assert [r["index"] for r in results] == list(range(6))
    assert results[1]["event_id"] == wrong["event_id"] and results[2]["event_id"] is None
    malformed = json.dumps(body({**item, "event_id": uid(), "text": "marker"}, item)).replace(
        '"text": "marker"', '"text":"x","text":"y"'
    )
    for raw in (
        malformed,
        malformed.replace('"text":"x","text":"y"', '"text":"x","location":{"accuracy_m":NaN}'),
    ):
        out = client.post(
            "/api/sync", content=raw, headers={"Content-Type": "application/json"}
        ).json()
        assert [r["status"] for r in out["results"]] == ["invalid", "duplicate"]
    assert client.post("/api/sync", json=body()).status_code == 422
    assert client.post("/api/sync", json=body(*([{}] * 51))).status_code == 422
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 2


def test_independent_commit_failure(client, engine, item):
    bad = uid()
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE batch_guard (missing TEXT REFERENCES users(user_id) DEFERRABLE INITIALLY DEFERRED)"
        )
        conn.exec_driver_sql(
            f"CREATE TRIGGER bad_commit AFTER INSERT ON reports WHEN NEW.event_id='{bad}' "
            "BEGIN INSERT INTO batch_guard VALUES('absent'); END"
        )
    results = sync(client, item, {**item, "event_id": bad}, {**item, "event_id": uid()})
    assert [r["status"] for r in results] == ["accepted", "retryable_error", "accepted"]
    assert results[1]["received_at"] is None and results[1]["retry_after_seconds"] > 0
    for t in (v1.jobs, v1.reports, v4.events):
        assert len(rows(engine, t)) == 2 and bad not in {r.event_id for r in rows(engine, t)}
    assert len(rows(engine, v1.audit)) == 2


def test_concurrent_replay_separate_connections(client, engine, item):
    opened = []
    event.listen(client.app.state.engine, "connect", lambda conn, _: opened.append(conn))
    barrier = Barrier(3)

    def submit(_):
        barrier.wait(timeout=5)
        return sync(client, item)[0]

    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(submit, range(3)))
    assert sorted(r["status"] for r in results) == ["accepted", "duplicate", "duplicate"]
    assert len(set(map(id, opened))) >= 3 and len({r["job_id"] for r in results}) == 1
    assert len(rows(engine, v1.jobs)) == len(rows(engine, v1.reports)) == 1


def test_guest_duplicate_and_correction_isolation(engine, settings, item, client):
    secret = secrets.token_hex(32)
    guest = {**item, "capability_token": secret}
    with TestClient(create_app(settings)) as api:
        (first,) = sync(api, guest)
        assert first["status"] == "accepted" and secret not in str(first)
        assert sync(api, guest)[0]["status"] == "duplicate"
        other = {**guest, "capability_token": secrets.token_hex(32)}
        assert (
            progress(
                api, item, headers={"X-Report-Capability": other["capability_token"]}
            ).status_code
            == 404
        )
        for candidate in (other, correction(other)):
            (denied,) = sync(api, candidate)
            assert denied["status"] == "conflict" and denied["server_ref"] is None
        assert sync(client, item)[0]["status"] == "conflict"
        assert sync(client, correction(item))[0]["status"] == "conflict"
        assert sync(api, correction(guest))[0]["status"] == "accepted"
        assert sync(api, item)[0]["error_code"] == "guest_capability_required"
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 2


def test_dependency_order_and_restart(client, settings, engine, item):
    second = correction(item)
    third = correction(second, 2)
    assert [r["status"] for r in sync(client, third, second)] == ["pending_dependency"] * 2
    assert claim(engine, settings, "w") is None
    assert progress(client, second).json()["processing_status"] == "blocked"
    with TestClient(
        create_app(settings), headers={"Authorization": client.headers["Authorization"]}
    ) as new:
        assert sync(new, item)[0]["status"] == "accepted"
        assert [r["status"] for r in sync(new, second, third)] == ["duplicate", "duplicate"]
    records = {r.event_id: r for r in rows(engine, v4.events)}
    assert len(records) == len(rows(engine, v1.jobs)) == 3
    assert all(e.status == "ready" and e.root_id == item["event_id"] for e in records.values())
    assert records[third["event_id"]].parent_id == second["event_id"]
    assert not rows(engine, v1.incidents)


def test_competing_branches_and_stale_result(client, engine, item, settings):
    from backend.worker import complete
    from tests.support import fixture_analysis

    left, right = correction(item), correction(item)
    assert sync(client, item, left)[1]["status"] == "accepted"
    assert process_one(engine, settings, "root", fixture_analysis)
    ticket = claim(engine, settings, "stale")
    assert sync(client, right)[0]["error_code"] == "competing_corrections"
    assert not complete(engine, ticket, fixture_analysis(ticket.item))
    assert sync(client, left)[0]["status"] == "conflict"
    assert len(rows(engine, v1.reports)) == 3
    assert len([r for r in rows(engine, v4.events) if r.status == "review"]) == 2
    assert len([j for j in rows(engine, v1.jobs) if j.status == "manual_review"]) == 2
    assert len(rows(engine, v1.analyses)) == 1


def test_invalid_correction_graph(client, item, engine):
    child = correction(item)
    other = {**correction(child), "event_id": item["event_id"]}
    assert sync(client, child)[0]["status"] == "pending_dependency"
    assert sync(client, other)[0]["error_code"] == "dependency_cycle"
    assert sync(client, {**child, "corrects_event_id": child["event_id"]})[0]["status"] == "invalid"
    assert sync(client, {**child, "corrects_disaster_id": uid()})[0]["status"] == "invalid"
    assert sync(client, item)[0]["status"] == "accepted"
    assert sync(client, correction(item, 9))[0]["error_code"] == "stale_version"
    # Cross-disaster reference stays isolated in the target disaster and never attaches across scopes.
    other_scope = uid()
    with write(engine) as s:
        s.execute(
            v1.disasters.insert().values(
                disaster_id=other_scope, name="Other", status="active", updated_at=stamp(now())
            )
        )
        from backend.persistence import v3

        s.execute(
            v1.memberships.insert().values(
                disaster_id=other_scope,
                user_id="cd5601cb-79ba-4cc4-91c0-7dcaeeee0002",
                role="operator",
                status="active",
            )
        )
        s.execute(
            v3.grants.insert().values(
                disaster_id=other_scope,
                user_id="cd5601cb-79ba-4cc4-91c0-7dcaeeee0002",
                role="coordinator",
                inventory_write=0,
            )
        )
    cross = client.post("/api/sync", json=body(correction(item), scope=other_scope)).json()[
        "results"
    ][0]
    assert cross["status"] == "pending_dependency"
    assert len(rows(engine, v1.reports)) == 4


def test_foreign_pending_parent_cannot_attach(client, engine, settings, item):
    child = correction(item)
    assert sync(client, child)[0]["status"] == "pending_dependency"
    with TestClient(create_app(settings)) as guest:
        assert guest.post(PATH, json=item).status_code == 202
    denied = next(r for r in rows(engine, v4.events) if r.event_id == child["event_id"])
    assert denied.status == "rejected" and denied.parent_id is None and denied.root_id is None
    assert sync(client, child)[0]["status"] == "conflict"
    assert len(rows(engine, v1.reports)) == 2


def test_late_unlocated_and_processing_failure(client, item, engine, settings):
    old = stamp(now() - timedelta(days=30))
    original = {**item, "captured_at": old, "occurred_at": old, "location": None}
    (result,) = sync(client, original)
    assert result["status"] == "accepted" and result["clock_suspect"]
    (report,) = rows(engine, v1.reports)
    assert report.captured_at == report.occurred_at == old and report.received_at > old
    assert report.latitude is None and report.longitude is None

    def fail(_):
        raise RuntimeError()

    assert process_one(engine, settings, "w", fail)
    status = progress(client, original).json()
    assert status["late"] and status["processing_status"] == "retryable_failure"
    assert "assignment_state" not in status and not rows(engine, v1.incidents)
    assert sync(client, original)[0]["status"] == "duplicate"
    assert len(rows(engine, v1.jobs)) == len(rows(engine, v1.reports)) == 1


def test_reconnect_pressure(settings, engine, item, client):
    limited = settings.model_copy(
        update={"sync_concurrency": 1, "operation_limit": 4, "worker_concurrency": 1}
    )
    with TestClient(
        create_app(limited), headers={"Authorization": client.headers["Authorization"]}
    ) as api:
        with api.app.state.sync_slots:
            blocked = api.post("/api/sync", json=body(item))
            assert blocked.status_code == 429 and blocked.headers["retry-after"] == "60"
        events = [{**item, "event_id": uid()} for _ in range(12)]
        results = sync(api, *events)
        assert [r["status"] for r in results] == ["accepted"] * 4 + ["retryable_error"] * 8
        assert len(rows(engine, v1.jobs)) == len(rows(engine, v1.reports)) == 4
        assert claim(engine, limited, "a") and not claim(engine, limited, "b")
        queue = api.get(f"/api/disasters/{SCOPE}/sync/queue").json()
        assert queue == {"processing": 1, "pending": 3, "pending_dependency": 0}
    with write(engine):
        results = sync(client, item, item)
        assert all(r["error_code"] == "database_busy" and r["job_id"] is None for r in results)


def test_operational_authentication(engine, settings, item):
    with TestClient(create_app(settings)) as api:
        delivery = dict(event_type="delivery", schema_version=1, event_id=uid())
        response = sync(api, delivery, {**item, "capability_token": secrets.token_hex(32)})
        assert [r["status"] for r in response] == ["authentication_required", "accepted"]
        denied = sync(api, item, headers={"Authorization": "Bearer expired"})
        assert denied[0]["status"] == "authentication_required"
    assert not rows(engine, v2.delivery_events) and len(rows(engine, v1.jobs)) == 1


def test_independent_grouping_and_split(client, item, engine, settings):
    with TestClient(create_app(settings)) as guest:
        second = {**item, "event_id": uid(), "capability_token": secrets.token_hex(32)}
        assert sync(guest, second)[0]["status"] == "accepted"
    assert sync(client, item)[0]["status"] == "accepted"
    group = uid()
    assert client.put(group_path(item), json=change(group, create=True)).status_code == 200
    assert client.put(group_path(second), json=change(group)).status_code == 200
    assert (
        client.put(group_path(second), json=change(uid(), create=True, version=1)).status_code
        == 200
    )
    assert len(rows(engine, v1.links)) == 3 and len(rows(engine, v1.incidents)) == 2
    assert len({r.user_id for r in rows(engine, v1.reports)}) == 2
    assert [json.loads(r.original_json)["affected_people"] for r in rows(engine, v1.reports)] == [
        3,
        3,
    ]


def test_server_restart_after_ack(engine, settings, item):
    from tests.support import login_as

    with TestClient(create_app(settings)) as first_api:
        auth = login_as(first_api)
        (first,) = sync(first_api, item, headers=auth)
        assert first["status"] == "accepted"
    # Fresh FastAPI app and limiter state after full server restart.
    with TestClient(create_app(settings)) as restarted_api:
        auth = login_as(restarted_api)
        (replay,) = sync(restarted_api, {**item, "retry_count": 2}, headers=auth)
        assert replay == {**first, "status": "duplicate"}
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 1


def test_authenticated_cross_user_isolation(client, engine, item):
    from backend.security import create_identity, hasher
    from tests.support import login_as

    pw = secrets.token_hex(16)
    encoded = hasher.hash(pw)
    user_a, user_b = uid(), uid()
    with write(engine) as s:
        for username, user_id in (("citizena", user_a), ("citizenb", user_b)):
            create_identity(s, user_id, username, encoded)
            s.execute(
                v1.memberships.insert().values(
                    disaster_id=SCOPE, user_id=user_id, role="reporter", status="active"
                )
            )
    auth_a = login_as(client, "citizena", pw)
    auth_b = login_as(client, "citizenb", pw)
    (accepted,) = sync(client, item, headers=auth_a)
    assert accepted["status"] == "accepted"
    (dup_b,) = sync(client, item, headers=auth_b)
    assert dup_b["status"] == "conflict" and dup_b["server_ref"] is None and dup_b["job_id"] is None
    (corr_b,) = sync(client, correction(item), headers=auth_b)
    assert corr_b["status"] == "conflict" and corr_b["server_ref"] is None
    assert progress(client, item, headers=auth_b).status_code == 404
    assert progress(client, item, headers=auth_a).status_code == 200
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 1


def test_clock_skew_causal_correction_and_non_finite(client, engine, item):
    parent = {**item, "captured_at": "2026-12-14T10:00:00Z"}
    # Correction device clock is earlier than parent, yet valid causal reference succeeds.
    skewed_correction = {
        **correction(parent),
        "captured_at": "2026-12-10T00:00:00Z",
        "occurred_at": "2026-12-10T01:00:00Z",
    }
    res = sync(client, parent, skewed_correction)
    assert [r["status"] for r in res] == ["accepted", "accepted"]
    assert res[1]["clock_suspect"] is True
    for bad_num in ("Infinity", "-Infinity", "NaN"):
        raw = json.dumps(body({**item, "event_id": uid(), "text": "marker"}, parent)).replace(
            '"text": "marker"', f'"text":"x","location":{{"accuracy_m":{bad_num}}}'
        )
        out = client.post(
            "/api/sync", content=raw, headers={"Content-Type": "application/json"}
        ).json()
        assert [r["status"] for r in out["results"]] == ["invalid", "duplicate"]


def test_out_of_order_competing_corrections(client, engine, item):
    left, right = correction(item), correction(item)
    res = sync(client, left, right)
    assert [r["status"] for r in res] == ["pending_dependency", "pending_dependency"]
    (root_ack,) = sync(client, item)
    assert root_ack["status"] == "accepted"
    by_id = {r.event_id: r for r in rows(engine, v4.events)}
    assert by_id[item["event_id"]].status == "ready"
    assert by_id[left["event_id"]].status == "review"
    assert by_id[right["event_id"]].status == "review"
    assert by_id[left["event_id"]].reason == "competing_corrections"
    assert by_id[right["event_id"]].reason == "competing_corrections"
    assert len(rows(engine, v1.reports)) == 3


def test_concurrent_reconnection_surge(settings, engine, item):
    from threading import Lock

    from tests.support import login_as

    limited = settings.model_copy(update={"sync_concurrency": 2, "busy_ms": 1500})
    with TestClient(create_app(limited)) as api:
        auth = login_as(api)
        events = [{**item, "event_id": uid()} for _ in range(6)]
        barrier = Barrier(6)
        responses = []
        guard = Lock()

        def hit(ev):
            barrier.wait(timeout=5)
            resp = api.post("/api/sync", json=body(ev), headers=auth)
            with guard:
                responses.append((ev, resp.status_code, resp.json()))

        with ThreadPoolExecutor(6) as pool:
            list(pool.map(hit, events))
        assert all(code in (200, 429) for _, code, _ in responses)
        for ev, code, payload in responses:
            if code == 429 or payload.get("results", [{}])[0].get("status") == "retryable_error":
                assert sync(api, ev, headers=auth)[0]["status"] == "accepted"
        for ev in events:
            assert sync(api, ev, headers=auth)[0]["status"] == "duplicate"
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 6


def test_delivery_sync_canonical_normalization(client, engine, item):
    from backend.security import create_identity, hasher
    from tests.support import login_as
    from tests.test_operations import uid

    pw = secrets.token_hex(16)
    vol, inc, plan, zone, wh, res, assign = [uid() for _ in range(7)]
    at = stamp(now())
    with write(engine) as s:
        create_identity(s, vol, "vol_sync", hasher.hash(pw))
        s.execute(
            v1.memberships.insert().values(
                disaster_id=SCOPE, user_id=vol, role="reporter", status="active"
            )
        )
        from backend.persistence import v3

        s.execute(
            v3.grants.insert().values(
                disaster_id=SCOPE, user_id=vol, role="volunteer", inventory_write=0
            )
        )
        s.execute(
            v1.incidents.insert().values(
                disaster_id=SCOPE, incident_id=inc, status="open", updated_at=at
            )
        )
        s.execute(
            v2.zones.insert().values(disaster_id=SCOPE, zone_id=zone, name="z", geometry_json="{}")
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=SCOPE, warehouse_id=wh, zone_id=zone, name="w"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=SCOPE, resource_id=res, name="water", unit="mL"
            )
        )
        s.execute(
            v2.plans.insert().values(
                disaster_id=SCOPE,
                plan_id=plan,
                proposal_json="{}",
                status="approved",
                expires_at=at,
                updated_at=at,
            )
        )
        s.execute(
            v2.assignments.insert().values(
                disaster_id=SCOPE,
                assignment_id=assign,
                plan_id=plan,
                incident_id=inc,
                user_id=vol,
                status="dispatched",
                updated_at=at,
            )
        )
    vol_auth = login_as(client, "vol_sync", pw)
    obs = {
        "schema_version": 1,
        "event_id": uid(),
        "assignment_id": assign,
        "expected_version": 1,
        "event_type": "delivery",
        "captured_at": "2026-12-14T00:00:00Z",
        "location": {"latitude": -0.0, "longitude": 10.0, "source": "gps"},
        "items": [{"resource_id": res, "quantity": 5, "unit": "mL"}],
    }
    replay = {
        **obs,
        "captured_at": "2026-12-14T05:30:00+05:30",
        "location": {"latitude": 0, "longitude": 10, "source": "gps"},
        "retry_count": 4,
        "batch_position": 2,
    }
    first, second = sync(client, obs, replay, headers=vol_auth)
    assert first["status"] == "accepted" and second["status"] == "duplicate"
    assert first["received_at"] == second["received_at"]
    assert len(rows(engine, v2.delivery_events)) == 1
