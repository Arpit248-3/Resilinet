"""Production React bundle + real loopback ASGI, workers, IndexedDB and SQLite."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import text

from backend.config import Settings
from backend.exercise import D, prepare
from backend.maintenance import snapshot
from backend.persistence.db import database
from backend.reconciliation import check
from backend.security import reading
from tests.support import migrate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def site(tmp_path):
    password, vol = secrets.token_hex(32), secrets.token_hex(32)
    settings = Settings(db_path=tmp_path / "site.db", signing_key_dir=tmp_path / "keys")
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
    evidence = Path(os.getenv("RESILINET_EVIDENCE", tmp_path))
    evidence.mkdir(exist_ok=True, parents=True)
    proc = None

    def once(module, *args):
        subprocess.run(
            [sys.executable, "-m", module, "--once", *args], env=env, check=True, timeout=45
        )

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
            chrome = Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"
            browser = p.chromium.launch(executable_path=str(chrome) if chrome.is_file() else None)
            try:
                yield browser, url, password, vol, engine, once, restart, evidence, settings
            finally:
                browser.close()
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)


def test_citizen_to_receipt(site, tmp_path):
    browser, url, pw, vol, engine, once, restart, evidence, settings = site
    log = []

    def page_for(screen):
        p = browser.new_context(
            viewport={"width": 1360, "height": 980}, reduced_motion="reduce"
        ).new_page()
        p.set_default_timeout(8000)
        p.on(
            "response",
            lambda r: (
                log.append([r.request.method, r.url.split("?")[0].removeprefix(url), r.status])
                if "/api/" in r.url
                else None
            ),
        )
        p.on("pageerror", lambda error: log.append(["browser", type(error).__name__, 500]))
        p.goto(url + "/#" + screen)
        return p

    def sql(statement):
        with engine.connect() as c:
            return c.scalar(text(statement))

    def click(p, label):
        p.get_by_role("button", name=label, exact=True).first.click()
        if label not in ("Sign in", "Save SOS to device", "Check private status", "Save delivery"):
            expect(p.get_by_role("button", name="Refresh", exact=True)).to_be_enabled()

    def has(p, phrase):
        try:
            expect(p.locator("body")).to_contain_text(phrase, timeout=8500)
        except AssertionError:
            print("Last API requests", log[-6:])
            raise

    def login(name, password):
        p = page_for("operations")
        p.get_by_label("Username").fill(name)
        p.get_by_label("Password").fill(password)
        click(p, "Sign in")
        expect(p.get_by_role("button", name="Sign out")).to_be_visible()
        return p

    def analyze():
        from backend.engine_adapter import ArpitIntelligenceAdapter
        from backend.worker import process_one

        assert process_one(engine, settings, "exercise-worker", ArpitIntelligenceAdapter(settings))

    citizen = page_for("citizen")
    has(citizen, "Synthetic drill")
    citizen.context.set_offline(True)
    has(citizen, "Network offline")

    def submit(message):
        citizen.get_by_label("Where are you?").select_option(label="Willow Bend")
        citizen.get_by_label("What happened?").fill(message)
        click(citizen, "Save SOS to device")
        expect(citizen.get_by_label("What happened?")).to_have_value("")

    submit("Twelve people stranded at Willow Bend. Need rescue and water.")
    has(citizen, "Saved locally")
    read_queue = """async name => new Promise((resolve,reject)=>{
        const open=indexedDB.open(name)
        open.onsuccess=()=>{const db=open.result;const r=db.transaction('outbox').objectStore('outbox').getAll()
          r.onsuccess=()=>{db.close();resolve(r.result)};r.onerror=reject}
        open.onerror=reject})"""
    dbname = "resilinet-operation-" + D
    entries = citizen.evaluate(read_queue, dbname)
    assert (
        len(entries) == 1
        and entries[0]["state"] == "queued"
        and sql("select count(*) from reports") == 0
    )
    citizen.screenshot(path=evidence / "local.png", full_page=True)
    citizen.context.set_offline(False)
    has(citizen, "Received by server")
    assert sql("select count(*) from reports") == 1
    replay = citizen.evaluate(
        """async ([d,event])=>(await fetch('/api/sync',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({schema_version:1,disaster_id:d,batch_id:crypto.randomUUID(),events:[event]})})).json()""",
        [D, entries[0]["submission"]],
    )
    assert replay["results"][0]["status"] == "duplicate" and sql("select count(*) from jobs") == 1
    analyze()
    citizen.locator("summary").first.click()
    click(citizen, "Check private status")
    has(citizen, "Report status · assessed")
    coord = login("demo", pw)
    has(coord, "Report evidence (1)")
    coord.get_by_text("Report evidence (1)").click()
    click(coord, "Create incident")
    has(coord, "Linked to")
    analyze()
    click(coord, "Refresh")
    has(coord, "Confidence")
    citizen.context.set_offline(True)
    submit("Twenty people at Willow Bend need water. No rescue boat needed.")
    submit("Eight people waiting for water at Willow Bend.")
    submit("Controlled invalid queue fixture")
    # Age one synthetic capture and corrupt another before its first send.
    citizen.evaluate(
        """async name=>new Promise((resolve,reject)=>{
      const open=indexedDB.open(name);open.onsuccess=()=>{const db=open.result,tx=db.transaction('outbox','readwrite')
      const store=tx.objectStore('outbox');const r=store.getAll()
      r.onsuccess=()=>{for(const x of r.result){
        if(x.submission.text.startsWith('Eight'))x.submission.captured_at=new Date(Date.now()-90000000).toISOString()
        if(x.submission.text.startsWith('Controlled'))x.submission.text=''
        store.put(x)}}
      tx.oncomplete=()=>{db.close();resolve(true)};tx.onerror=reject}})""",
        dbname,
    )
    second = citizen.context.new_page()
    citizen.context.set_offline(False)
    second.goto(url + "/#citizen")
    has(citizen, "1 awaiting review · 3 received")
    assert sql("select count(*) from reports") == 3
    click(coord, "Refresh")
    has(coord, "Report evidence (3)")
    for n in (2, 3):
        coord.get_by_role("button", name="Link to").first.click()
        has(coord, f"{n} reports")
    analyze()
    analyze()
    assert sql("select count(*) from report_intelligence") == 4
    click(coord, "Refresh")
    has(coord, "3 reports")
    coord.get_by_text("Review needs", exact=True).click()
    coord.get_by_role("combobox", name="Zone").select_option(label="Willow Bend")
    coord.get_by_label("Confirmed Water packs").fill("60")
    coord.get_by_label("Reviewed priority").fill("90")
    coord.get_by_label("Review reason").fill(
        "Conflicting field estimates. Urgent water requirement."
    )
    click(coord, "Confirm needs and priority")
    has(coord, "Confirmed 60")
    click(coord, "Reassess zones")
    has(coord, "Reed Crossing · Investigate")
    click(coord, "Recommend allocation")
    has(coord, "Proposed · No stock reserved yet")
    assert sql("select reserved from inventory") == 0
    other = login("demo", pw)
    click(other, "Recommend allocation")
    click(coord, "Approve plan")
    click(coord, "Reserve and assign")
    has(coord, "Available 0 · Reserved 40")
    click(other, "Approve plan")
    has(other, "HTTP 409")
    assert sql("select reserved from inventory") == 40
    coord.get_by_role("button", name="Calculate route").click()
    has(coord, "feasible · 200 m")
    for index in (1, 2):
        click(coord, "Report flooding on current road")
        has(coord, "Route · stale")
        coord.get_by_role("button", name="Recalculate route").click()
        has(coord, "feasible · 500 m" if index == 1 else "Route · no feasible route")
    coord.evaluate("window.scrollTo(0,0)")
    coord.screenshot(path=evidence / "no-route.png", full_page=True)
    click(coord, "Clear inspected road")
    has(coord, "Route · stale")
    coord.get_by_role("button", name="Recalculate route").click()
    has(coord, "Route · feasible")
    field = login("field", vol)
    click(field, "Pick up supplies")
    click(field, "Dispatch")
    has(field, "in transit")

    def deliver(amount, offline):
        if offline:
            field.context.set_offline(True)
            has(field, "Last known only")
        field.get_by_label("Delivered quantity").fill(str(amount))
        click(field, "Save delivery")
        has(field, "Saved on this device")
        if offline:
            field.context.set_offline(False)
        click(field, "Sync delivery")
        has(field, "Delivered " + str(25 if not offline else 30))

    deliver(25, False)
    click(coord, "Refresh")
    has(coord, "Outstanding 35 · Uncommitted 20")
    has(coord, "1 awaiting signature")
    deliver(5, True)
    click(field, "Retry delivery")
    has(field, "Delivered 30")
    assert sql("select count(*) from delivery_records") == 2
    once("backend.receipt_worker")
    click(coord, "Refresh")
    click(coord, "Verify receipt")
    has(coord, "Signature verified · current · Physical handoff unconfirmed")
    click(coord, "Test altered quantity")
    has(coord, "Signature rejected")
    restart()
    click(coord, "Refresh")
    has(coord, "In transit 10 · Delivered 30")
    click(coord, "Verify receipt")
    has(coord, "Signature verified")
    click(coord, "Check consistency")
    has(coord, "0 discrepancies · 2 receipts checked")
    coord.evaluate("window.scrollTo(0,0)")
    coord.screenshot(path=evidence / "verified.png", full_page=True)
    assert sql("select count(*) from reports") == 3 and sql("select count(*) from incidents") == 1
    assert sql("select delivered_qty from assignment_item_custody") == 30
    assert sql("select sum(delta_delivered) from stock_ledger") == 30
    assert not [r for r in log if r[2] >= 500]
    (evidence / "requests.json").write_text(json.dumps(log, indent=1))
    # A pending job must also survive the online backup and isolated restore.
    submit("Synthetic pending recovery check")
    has(citizen, "1 awaiting review · 4 received")
    snapshot(settings.db_path, tmp_path / "snapshot.db")
    restored = tmp_path / "restored.db"
    snapshot(tmp_path / "snapshot.db", restored)
    restored_engine = database(
        settings.model_copy(
            update={"db_path": restored, "signing_key_dir": tmp_path / "no-private-keys"}
        )
    )
    with reading(engine) as live, reading(restored_engine) as restored_session:
        for table in (
            "reports",
            "jobs",
            "incidents",
            "report_links",
            "inventory",
            "stock_ledger",
            "assignments",
            "delivery_records",
            "receipt_records",
            "signing_key_metadata",
            "audit_events",
        ):
            stmt = text("select * from " + table + " order by 1,2")
            assert live.execute(stmt).all() == restored_session.execute(stmt).all()
        result = check(restored_session, D)
        assert result.total == 0 and result.checked_receipts == 2
        assert (
            restored_session.scalar(text("select count(*) from jobs where status='pending'")) == 1
        )
