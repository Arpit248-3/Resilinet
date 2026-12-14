"""Phase 7 connected E2E verification: unseen AI SOS, Citizen GPS, OperationsMap, overrides, and DB restart durability."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import text

from backend.config import Settings
from backend.engine_adapter import ArpitIntelligenceAdapter
from backend.exercise import prepare
from backend.worker import process_one
from tests.support import migrate


@pytest.fixture
def live_env(tmp_path):
    password, vol = secrets.token_hex(32), secrets.token_hex(32)
    settings = Settings(db_path=tmp_path / "phase7.db", signing_key_dir=tmp_path / "keys")
    migrate(settings)
    engine = prepare(settings, password, vol, base_only=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        RESILINET_DB_PATH=str(settings.db_path),
        RESILINET_SIGNING_KEY_DIR=str(settings.signing_key_dir),
        RESILINET_JWT_KEY=secrets.token_hex(32),
    )
    proc = None

    def restart():
        nonlocal proc
        if proc:
            proc.terminate()
            proc.wait(timeout=8)
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.exercise:build",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ],
            env=env,
        )
        for _ in range(150):
            if proc.poll() is not None:
                pytest.fail("Server failed to start")
            try:
                with urlopen(url + "/api/health/ready", timeout=2) as res:
                    assert json.load(res)["ready"]
                return
            except OSError:
                time.sleep(0.1)
        pytest.fail("Readiness deadline")

    try:
        restart()
        with sync_playwright() as p:
            # Match the pinned frontend runner and keep the network assertion unfiltered.
            browser = p.chromium.launch()
            try:
                yield browser, url, password, engine, settings, restart
            finally:
                browser.close()
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)


def test_phase7_gps_unseen_ai_map_and_restart_durability(live_env):
    browser, url, pw, engine, settings, restart = live_env
    adapter = ArpitIntelligenceAdapter(settings)

    def sql_one(query, **params):
        with engine.connect() as conn:
            return conn.execute(text(query), params).first()

    def sql_scalar(query, **params):
        with engine.connect() as conn:
            return conn.scalar(text(query), params)

    def has(page, phrase):
        expect(page.locator("body")).to_contain_text(phrase, timeout=9000)

    # 1. Citizen browser with granted geolocation submits all 3 Phase 7F unseen SOS texts offline->online
    citizen_ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, reduced_motion="reduce"
    )
    citizen_ctx.grant_permissions(["geolocation"])
    citizen_ctx.set_geolocation({"latitude": 12.9125, "longitude": 77.5082, "accuracy": 14})
    citizen = citizen_ctx.new_page()
    citizen.set_default_timeout(9000)
    citizen.goto(url + "/#citizen")
    expect(citizen.get_by_text("Synthetic drill", exact=True)).to_be_visible()

    citizen_ctx.set_offline(True)
    has(citizen, "Network offline")

    # Submit Example 1 with GPS capture + auto-attached precise GPS fix
    unseen_1 = "Floodwater is rising near the school. Four people are trapped upstairs and two children need drinking water."
    unseen_2 = "We have sufficient food, but an elderly person requires medical assistance. Nobody is injured."
    unseen_3 = "The main road is blocked. We may have twenty affected people, but the exact number is unknown."

    citizen.get_by_label("Where are you?").select_option(label="Willow Bend")
    citizen.get_by_label("What happened?").fill(unseen_1)
    citizen.get_by_role("button", name="Capture device GPS").click()
    has(citizen, "12.91250° N, 77.50820° E")
    expect(citizen.get_by_label("Send this precise GPS fix with the report")).to_be_checked()
    citizen.get_by_role("button", name="Save SOS to device").click()
    has(citizen, "Saved locally")

    # Submit Example 2 and Example 3 offline without fabricating missing numbers
    for text_msg in (unseen_2, unseen_3):
        citizen.get_by_label("Where are you?").select_option(label="Willow Bend")
        citizen.get_by_label("What happened?").fill(text_msg)
        citizen.get_by_role("button", name="Save SOS to device").click()

    assert sql_scalar("SELECT count(*) FROM reports") == 0

    # Reconnect and verify durable sync + stored GPS metadata in SQLite
    citizen_ctx.set_offline(False)
    has(citizen, "3 received")
    assert sql_scalar("SELECT count(*) FROM reports") == 3
    gps_row = sql_one(
        "SELECT latitude, longitude, accuracy_m, original_json FROM reports ORDER BY received_at ASC LIMIT 1"
    )
    assert gps_row is not None
    orig = json.loads(gps_row.original_json)
    assert orig["location"]["source"] == "gps"
    assert abs(gps_row.latitude - 12.9125) < 1e-6
    assert abs(gps_row.longitude - 77.5082) < 1e-6
    assert gps_row.accuracy_m == 14

    # 2. Run actual Python intelligence worker for all 3 unseen SOS reports
    processed = 0
    while process_one(engine, settings, "phase7-worker", adapter):
        processed += 1
    assert processed == 3
    assert sql_scalar("SELECT count(*) FROM report_intelligence") == 3

    # 3. Coordinator logs in, sees Operational Map, links report into incident, inspects live AI explanations
    coord_ctx = browser.new_context(
        viewport={"width": 1366, "height": 768}, reduced_motion="reduce"
    )
    coord = coord_ctx.new_page()
    coord.set_default_timeout(9000)
    external_urls = []
    coord.on(
        "request",
        lambda r: (
            external_urls.append(r.url)
            if r.url.startswith(("http://", "https://")) and not r.url.startswith(url)
            else None
        ),
    )
    coord.goto(url + "/#operations")
    coord.get_by_label("Username").fill("demo")
    coord.get_by_label("Password").fill(pw)
    coord.get_by_role("button", name="Sign in", exact=True).click()
    expect(coord.get_by_role("button", name="Sign out")).to_be_visible()

    # OperationsMap renders WGS84 graph + ODbL attribution without calling external tile servers
    has(coord, "© OpenStreetMap contributors (ODbL)")
    expect(coord.locator(".ops-map")).to_be_visible()
    coord.get_by_role("button", name="Switch to schematic").click()
    has(coord, "Schematic topology view")
    coord.get_by_role("button", name="Switch to WGS84 view").click()
    assert external_urls == []

    # Link all 3 unseen reports into a new incident and run worker analysis on the grouped incident
    coord.get_by_text("Report evidence (3)").click()
    has(coord, "Processing: completed")
    has(coord, "Emergency review cue")
    has(coord, "Received ")
    has(coord, "Summary: Needs:")
    has(coord, "Area: Willow Bend")
    body_text = coord.locator("body").inner_text()
    assert "Four people are trapped upstairs" not in body_text
    assert "12.9125" not in body_text
    coord.get_by_role("button", name="Create incident").first.click()
    has(coord, "1 reports")
    for target_count in (2, 3):
        coord.get_by_role("button", name="Link to").first.click()
        has(coord, f"{target_count} reports")
    reprocessed = 0
    while process_one(engine, settings, "phase7-worker", adapter):
        reprocessed += 1
    assert reprocessed == 3

    coord.get_by_role("button", name="Refresh", exact=True).click()
    coord.get_by_role("button", name="Inspect AI intelligence").first.click()
    has(coord, "Provenance: sos-en-v2 / source-decay-v1")
    has(coord, "Need: rescue")
    has(coord, "Need: water")
    has(coord, "Need: medical")

    # Coordinator updates incident needs + tests dynamic priority override + silent zone reassessment
    coord.get_by_text("Review needs", exact=True).click()
    coord.get_by_role("combobox", name="Zone").select_option(label="Willow Bend")
    coord.get_by_label("Confirmed Water packs").fill("30")
    coord.get_by_label("Reviewed priority").fill("88")
    coord.get_by_label("Review reason").fill("Grouped unseen school flood reports validated")
    coord.get_by_role("button", name="Confirm needs and priority", exact=True).click()
    has(coord, "Priority 88%")

    coord.get_by_role("button", name="Reassess zones", exact=True).click()
    has(coord, "Reed Crossing · Investigate")

    # Check Simulation route preserves coordinator in-memory session across tabs cleanly
    coord.get_by_role("link", name="Simulation").click()
    has(coord, "Isolated simulation sandbox")
    coord.get_by_role("link", name="Operations").click()
    expect(coord.get_by_role("button", name="Sign out")).to_be_visible()

    coord.get_by_text("Willow Bend exercise", exact=True).click()

    def drill(button):
        coord.get_by_role("button", name=button, exact=True).click()

    drill("Start drill")
    expect(coord.get_by_text("Drill running · 0/11", exact=False)).to_be_visible(timeout=30000)
    drill("Next event")
    has(coord, "3 exercise reports")
    drill("Pause drill")
    has(coord, "Drill paused · 1/11")

    # 4. Restart backend and confirm SQLite records & AI assessments survive process restart
    restart()
    coord.get_by_role("button", name="Refresh", exact=True).click()
    has(coord, "Priority 88%")
    has(coord, "3 reports")

    drill("Load last drill")
    drill("Resume drill")
    drill("Finish drill")
    has(coord, "Drill completed · 11/11")
    has(coord, "Exercise receipt verified")
    has(coord, "26 in transit · 0 reconciliation errors")
    drill("Reset drill")
    has(coord, "Drill running · 0/11")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM reports")) == 3
        assert conn.scalar(text("SELECT count(*) FROM deliveries")) == 0
        assert conn.scalar(text("SELECT step_index FROM simulation_runs")) == 0

    # 5. Honest offline failure in Operations (no fake fallback)
    coord_ctx.set_offline(True)
    has(coord, "Offline · Last known only")
    expect(coord.get_by_role("button", name="Refresh", exact=True)).to_be_disabled()

    citizen_ctx.close()
    coord_ctx.close()
