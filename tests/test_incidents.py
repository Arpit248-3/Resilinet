from backend.persistence import v1, v2, v4
from backend.persistence.db import write
from tests.support import rows
from tests.test_operations import BASE, OBS, field, put, uid
from tests.test_sync import sync

# The shared operation fixture has a dispatched task and an active volunteer.
__all__ = ["field"]


def phase(state, version, reason="assessment", **kwargs):
    return dict(
        schema_version=1,
        request_id=uid(),
        expected_version=version,
        state=state,
        reason=reason,
        **kwargs,
    )


def test_authorized_versioned_transitions(client, field, engine):
    path = BASE + "/incidents/" + field.incident + "/state"
    assert client.get(path).json()["state"] == "reported"
    assess = phase("assessing_needs", 1)
    for name in ("alice", "admin", "citizen"):
        assert client.put(path, json=assess, headers=field.auth[name]).status_code == 403
    assert client.put(path, json=phase("resolved", 1)).status_code == 409
    assert client.put(path, json=assess).json()["version"] == 2
    assert client.put(path, json=assess).json()["version"] == 2
    assert client.put(path, json=phase("manual_review", 1)).status_code == 409
    assert client.put(path, json=phase("manual_review", 2, "uncertain")).status_code == 200
    assert client.put(path, json=phase("cancelled", 3, "false_alarm")).status_code == 200
    assert rows(engine, v1.incidents)[0].status == "closed"
    assert client.put(path, json=phase("response_pending", 4)).status_code == 409
    assert client.put(path, json=phase("assessing_needs", 4, "new_information")).status_code == 200
    assert rows(engine, v1.incidents)[0].status == "open"
    assert len(rows(engine, v4.transitions)) == len(rows(engine, v1.audit)) == 4


def test_partial_needs_resolution_and_reopening(client, field, engine):
    f = field
    path = BASE + "/incidents/" + f.incident + "/state"
    with write(engine) as s:
        medical = uid()
        put(s, v2.resources, resource_id=medical, name="medical kit", unit="piece")
    kit = dict(resource_id=medical, quantity=1, unit="piece")
    water = f.obs["items"][0]
    assert (
        client.put(path, json=phase("response_pending", 1, needs=[water, kit])).status_code == 200
    )
    assert client.put(path, json=phase("response_in_progress", 2, "dispatch")).status_code == 200
    observation = {**f.obs, "event_type": "delivery"}
    first, replay = sync(client, observation, observation, headers=f.auth["alice"])
    assert first["status"] == "accepted" and first["evidence_status"] == "submitted"
    assert replay["status"] == "duplicate" and first["received_at"] == replay["received_at"]
    partial = phase(
        "partially_fulfilled", 3, "field_review", evidence_event_ids=[f.obs["event_id"]]
    )
    assert client.put(path, json=partial).json()["error"]["code"] == "unverified_evidence"
    verify = dict(schema_version=1, decision="verified_evidence", reason="field_records")
    assert client.put(OBS + "/" + f.obs["event_id"] + "/review", json=verify).status_code == 200
    result = client.put(path, json=partial)
    assert result.status_code == 200, result.text
    assert result.json()["state"] == "partially_fulfilled"
    refused = client.put(path, json=phase("resolved", 4, "field_review", needs=[water]))
    assert refused.json()["error"]["code"] == "outstanding_needs"
    assert rows(engine, v1.incidents)[0].status == "open"
    medicine = {**f.obs, "event_id": uid(), "items": [kit]}
    assert client.post(OBS, json=medicine, headers=f.auth["alice"]).status_code == 202
    assert client.put(OBS + "/" + medicine["event_id"] + "/review", json=verify).status_code == 200
    close = phase("resolved", 4, "field_review", evidence_event_ids=[medicine["event_id"]])
    assert client.put(path, json=close).json()["state"] == "resolved"
    assert rows(engine, v1.incidents)[0].status == "closed"
    assert client.put(path, json=phase("assessing_needs", 5, "new_information")).status_code == 200
    assert client.get(path).json()["evidence_event_ids"] == []
    assert (
        client.put(
            path,
            json=phase(
                "resolved",
                6,
                "field_review",
                evidence_event_ids=[medicine["event_id"], f.obs["event_id"]],
            ),
        ).status_code
        == 409
    )
    assert len(rows(engine, v4.transitions)) == 5
    assert not rows(engine, v2.movements)
    assert rows(engine, v1.incidents)[0].status == "open"


def test_direct_assessment_to_resolution_shortcut(client, field, engine):
    from backend.persistence.db import now, stamp

    f = field
    new_incident = uid()
    at = stamp(now())
    with write(engine) as s:
        put(s, v1.incidents, incident_id=new_incident, status="open", updated_at=at)
        assign = uid()
        put(
            s,
            v2.assignments,
            assignment_id=assign,
            plan_id=f.plan,
            incident_id=new_incident,
            user_id=f.ids["alice"],
            status="dispatched",
            updated_at=at,
        )
    path = BASE + "/incidents/" + new_incident + "/state"
    assert client.put(path, json=phase("assessing_needs", 1)).status_code == 200
    obs = {**f.obs, "event_id": uid(), "assignment_id": assign, "event_type": "delivery"}
    assert sync(client, obs, headers=f.auth["alice"])[0]["status"] == "accepted"
    verify = dict(schema_version=1, decision="verified_evidence", reason="field_records")
    assert client.put(OBS + "/" + obs["event_id"] + "/review", json=verify).status_code == 200
    resolved = client.put(
        path,
        json=phase(
            "resolved",
            2,
            "field_review",
            needs=f.obs["items"],
            evidence_event_ids=[obs["event_id"]],
        ),
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "resolved"
