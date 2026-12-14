"""Real temporary Chromium profiles. This is a contract fixture, not the teammate PWA."""

import os
import socket
import time
from pathlib import Path
from threading import Thread

import pytest
import uvicorn
from fastapi.responses import FileResponse
from playwright.sync_api import sync_playwright

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER, seed
from backend.persistence.db import database
from backend.persistence.v1 import jobs, reports
from tests.support import TOKEN, migrate, rows

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        options = {"headless": True}
        chrome = Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"
        if chrome.is_file():
            options["executable_path"] = str(chrome)
        browser = p.chromium.launch(**options)
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def tabs(tmp_path, browser):
    settings = Settings(db_path=tmp_path / "browser.db")
    migrate(settings)
    engine = database(settings)
    seed(engine, TOKEN)
    app = create_app(settings)

    @app.get("/fixture/{scope}")
    def fixture(scope: str):
        return FileResponse(ROOT / "browser_tests/fixture.html", media_type="text/html")

    @app.get("/sync-client.mjs")
    def contract():
        return FileResponse(ROOT / "contracts/sync-client.mjs", media_type="text/javascript")

    context = browser.new_context()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_config=None))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.03)
            assert server.started
            pages = [context.new_page(), context.new_page()]
            for page in pages:
                page.set_default_timeout(7000)
                page.goto(f"http://127.0.0.1:{port}/fixture/{DEMO_DISASTER}")
                page.wait_for_function("!!window.fixture")
            yield *pages, engine
        finally:
            context.close()
            server.should_exit = True
            thread.join(timeout=10)


def test_two_indexeddb_tabs(tabs):
    a, b, engine = tabs
    event_id = a.evaluate("fixture.capture('shared synthetic observation')")
    for page in [a, b]:
        assert (
            page.evaluate(
                "async () => { window.staged = await fixture.snapshot(); return staged.length; }"
            )
            == 1
        )
    # Both tabs already read the same snapshot before either receives its response.
    for page in [a, b]:
        page.evaluate("() => {window.sent = fixture.flush(true, window.staged, false, true);}")
    outcomes = []
    for page in [a, b]:
        page.evaluate("() => window.sent")
        outcomes.append(page.evaluate("outcomes[0].acknowledgement.status"))
        assert page.evaluate("fixture.rows()") == []
    assert sorted(outcomes) == ["accepted", "duplicate"]
    assert len(a.evaluate("fixture.receipts()")) == 1
    assert len(rows(engine, jobs)) == len(rows(engine, reports)) == 1
    assert rows(engine, reports)[0].event_id == event_id


def test_multitab_lock_and_inflight_recovery(tabs):
    a, b, engine = tabs
    event_id = a.evaluate("fixture.capture('tab lock coordination')")
    # While Tab A holds the browser sync lock, Tab B returns 'busy' instead of double-sending.
    a.evaluate(
        """() => {
            window.__releaseLock = null;
            window.__locked = new Promise(r => {
                navigator.locks.request('resilinet-sync-' + location.pathname.split('/').at(-1),
                    () => new Promise(resolve => { window.__releaseLock = resolve; r(); }));
            });
            return window.__locked;
        }"""
    )
    assert b.evaluate("fixture.flush(true)") == "busy"
    assert not rows(engine, reports)
    a.evaluate("() => window.__releaseLock()")

    a.route("**/api/sync", lambda route: route.abort("failed"))
    # First flush acquires Web Lock, persists sync_in_progress, then fails network.
    assert a.evaluate("fixture.flush(true)") is not None
    (after_drop,) = a.evaluate("fixture.rows()")
    assert after_drop["event"]["event_id"] == event_id
    assert after_drop["state"] == "awaiting_sync"
    a.unroute("**/api/sync")

    # Simulate an interrupted sync_in_progress claim with an expired lease on reload.
    a.evaluate(
        """async () => {
            const list = await fixture.rows();
            const req = indexedDB.open('resilinet-contract-' + location.pathname.split('/').at(-1), 1);
            await new Promise((resolve, reject) => {
                req.onsuccess = () => {
                    const tx = req.result.transaction(['outbox'], 'readwrite');
                    tx.objectStore('outbox').put(
                        { ...list[0], state: 'sync_in_progress', claim: 'stale-claim', leaseUntil: 0 },
                        list[0].event.event_id
                    );
                    tx.oncomplete = resolve;
                    tx.onerror = () => reject(tx.error);
                };
            });
        }"""
    )
    assert (
        b.evaluate("fixture.lookupHonestState('" + event_id + "')") == "Synchronization in progress"
    )
    assert b.evaluate("fixture.flush(false)") is None
    assert b.evaluate("fixture.rows()") == []
    assert len(rows(engine, reports)) == 1
    assert len(rows(engine, jobs)) == 1


def test_honest_ten_state_progression(tabs):
    from uuid import uuid4

    from backend.persistence import v1, v2, v3, v4
    from backend.persistence.db import now, stamp, write
    from backend.security import create_identity, digest, hasher
    from backend.worker import process_one
    from tests.support import fixture_analysis

    page, _, engine = tabs
    page.context.set_offline(True)
    event_id = page.evaluate("fixture.capture('honest ten state progression')")
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Saved locally"

    page.evaluate("fixture.flush(false)")
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Awaiting synchronization"

    page.context.set_offline(False)
    page.evaluate("fixture.makeDue()")
    assert page.evaluate("fixture.flush(false)") is None
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Analysis pending"

    # Under assessment (job processing -> completed, incident in assessing_needs)
    from backend.config import DEMO_USER

    incident_id = str(uuid4())
    vol_id, coord_id, res_id, wh_id, zone_id, stock_id, plan_id, assign_id = [
        str(uuid4()) for _ in range(8)
    ]
    at = stamp(now())
    with engine.connect() as conn:
        db_file = Path(
            conn.connection.driver_connection.execute("PRAGMA database_list").fetchone()[2]
        )
    cfg = Settings(db_path=db_file)
    assert process_one(engine, cfg, "w1", fixture_analysis)
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Under assessment"

    with write(engine) as s:
        s.execute(
            v1.incidents.insert().values(
                disaster_id=DEMO_DISASTER, incident_id=incident_id, status="open", updated_at=at
            )
        )
        s.execute(
            v1.links.insert().values(
                disaster_id=DEMO_DISASTER,
                change_id=str(uuid4()),
                event_id=event_id,
                incident_id=incident_id,
                user_id=DEMO_USER,
                version=1,
                created_incident=1,
                changed_at=at,
            )
        )
        s.execute(
            v2.zones.insert().values(
                disaster_id=DEMO_DISASTER, zone_id=zone_id, name="z", geometry_json="{}"
            )
        )
        s.execute(
            v2.warehouses.insert().values(
                disaster_id=DEMO_DISASTER, warehouse_id=wh_id, zone_id=zone_id, name="w"
            )
        )
        s.execute(
            v2.resources.insert().values(
                disaster_id=DEMO_DISASTER, resource_id=res_id, name="water", unit="mL"
            )
        )
        s.execute(
            v2.inventory.insert().values(
                disaster_id=DEMO_DISASTER,
                stock_id=stock_id,
                warehouse_id=wh_id,
                resource_id=res_id,
                on_hand=100,
                reserved=0,
                updated_at=at,
            )
        )
        s.execute(
            v2.plans.insert().values(
                disaster_id=DEMO_DISASTER,
                plan_id=plan_id,
                proposal_json="{}",
                status="approved",
                expires_at=at,
                updated_at=at,
            )
        )
        pw = hasher.hash("volunteer-secret-12345")
        create_identity(s, vol_id, "vol1", pw)
        s.execute(
            v1.memberships.insert().values(
                disaster_id=DEMO_DISASTER, user_id=vol_id, role="reporter", status="active"
            )
        )
        s.execute(
            v3.grants.insert().values(
                disaster_id=DEMO_DISASTER, user_id=vol_id, role="volunteer", inventory_write=0
            )
        )
        create_identity(s, coord_id, "coord2", pw)
        s.execute(
            v1.memberships.insert().values(
                disaster_id=DEMO_DISASTER, user_id=coord_id, role="operator", status="active"
            )
        )
        s.execute(
            v3.grants.insert().values(
                disaster_id=DEMO_DISASTER, user_id=coord_id, role="coordinator", inventory_write=0
            )
        )
        s.execute(
            v2.assignments.insert().values(
                disaster_id=DEMO_DISASTER,
                assignment_id=assign_id,
                plan_id=plan_id,
                incident_id=incident_id,
                user_id=vol_id,
                status="planned",
                updated_at=at,
            )
        )
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Response assigned"

    with write(engine) as s:
        s.execute(
            v2.assignments.update()
            .filter_by(assignment_id=assign_id)
            .values(status="dispatched", version=2)
        )
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Response in progress"

    with write(engine) as s:
        s.execute(
            v4.transitions.insert().values(
                disaster_id=DEMO_DISASTER,
                incident_id=incident_id,
                request_id=str(uuid4()),
                user_id=coord_id,
                previous_state="response_in_progress",
                status="partially_fulfilled",
                version=2,
                needs_json="[]",
                evidence_json="[]",
                reason="field_review",
                recorded_at=at,
                fingerprint=digest("partial"),
            )
        )
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Partially fulfilled"

    with write(engine) as s:
        s.execute(
            v4.transitions.insert().values(
                disaster_id=DEMO_DISASTER,
                incident_id=incident_id,
                request_id=str(uuid4()),
                user_id=coord_id,
                previous_state="partially_fulfilled",
                status="resolved",
                version=3,
                needs_json="[]",
                evidence_json="[]",
                reason="field_review",
                recorded_at=at,
                fingerprint=digest("resolved"),
            )
        )
    assert page.evaluate(f"fixture.lookupHonestState('{event_id}')") == "Resolved"


def test_bounded_retries_pause_until_manual(tabs):
    page, _, engine = tabs
    event_id = page.evaluate("fixture.capture('bounded retry pause')")
    page.route("**/api/sync", lambda route: route.abort("failed"))
    for attempt in range(1, 7):
        page.evaluate("fixture.makeDue()")
        page.evaluate("fixture.flush(false)")
        (row,) = page.evaluate("fixture.rows()")
        assert row["attempts"] == attempt
        assert row["state"] == ("retry_paused" if attempt == 6 else "awaiting_sync")
    # Automatic flush no longer retries once retry_paused.
    assert page.evaluate("fixture.snapshot()").__len__() == 1
    assert page.evaluate("fixture.flush(false)") is None
    (paused,) = page.evaluate("fixture.rows()")
    assert paused["attempts"] == 6 and paused["state"] == "retry_paused"
    page.unroute("**/api/sync")
    # Manual retry succeeds once connectivity recovers.
    assert page.evaluate("fixture.flush(true)") is None
    assert page.evaluate("fixture.rows()") == []
    assert rows(engine, reports)[0].event_id == event_id


def test_offline_and_real_reconnect(tabs):
    page, _, engine = tabs
    page.context.set_offline(True)
    page.wait_for_function("navigator.onLine === false")
    page.evaluate("fixture.capture('synthetic offline')")
    page.evaluate("fixture.flush(false)")
    (queued,) = page.evaluate("fixture.rows()")
    assert queued["state"] == "awaiting_sync" and queued["attempts"] == 1
    assert not rows(engine, jobs)
    page.evaluate("fixture.makeDue()")
    page.evaluate("fixture.connect()")
    page.context.set_offline(False)
    page.wait_for_function("window.outcomes?.[0]?.state === 'received_by_server'")
    assert page.evaluate("fixture.rows()") == []
    assert rows(engine, jobs)[0].event_id == queued["event"]["event_id"]


def test_lost_response_reload_and_permanent_error(tabs):
    page, _, engine = tabs
    uid = page.evaluate("fixture.capture('simulated reply loss')")
    page.evaluate("fixture.flush(true, undefined, true)")
    assert len(rows(engine, reports)) == 1
    page.reload()
    page.wait_for_function("!!window.fixture")
    page.evaluate("fixture.capture('  ')")
    page.evaluate("fixture.connect()")
    page.evaluate("controls.retry()")
    (saved,) = page.evaluate("fixture.receipts()")
    assert saved["event_id"] == uid and saved["status"] == "duplicate"
    (failed,) = page.evaluate("fixture.rows()")
    assert failed["state"] == "invalid"
    assert page.evaluate("fixture.snapshot()") == []
    assert len(rows(engine, jobs)) == 1
