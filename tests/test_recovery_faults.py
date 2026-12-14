"""Kill the submitting or analysing process at transaction boundaries."""

import json
import os
import secrets
import subprocess
import sys
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend.engine_adapter import ArpitIntelligenceAdapter
from backend.main import create_app
from backend.persistence import v1
from backend.persistence.db import now, stamp
from backend.worker import claim, complete
from tests.support import PATH, rows

CRASH = """
import json,os
from sqlalchemy import event
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.config import Settings
from backend.engine_adapter import ArpitIntelligenceAdapter
from backend.persistence.db import database
from backend.worker import claim,complete

point=os.environ['TEST_POINT']
settings=Settings()
engine=database(settings)
def die(*args):
    os._exit(77)
if point=='intake':
    event.listen(Session,'after_commit',die)
    with TestClient(create_app(settings)) as c:
        c.post(os.environ['TEST_URL'],json=json.loads(os.environ['TEST_EVENT']),
           headers={"X-Report-Capability": os.environ['TEST_PROOF']})
    raise AssertionError("No transaction")
if point=='before_claim':
    die()
ticket=claim(engine,settings,'killed')
assert ticket
if point=='claimed':
    die()
adapter=ArpitIntelligenceAdapter(settings)
if point=='computing':
    import intelligence.sos
    intelligence.sos.extract_sos=die
result=adapter.analyze_snapshot(ticket.item,ticket.snapshot)
if point=='computed':
    die()
if point=='saving':
    @event.listens_for(engine,'after_cursor_execute')
    def during_insert(conn,cursor,statement,parameters,context,executemany):
        if 'INSERT INTO report_analyses' in statement:
            die()
if point=='committed':
    event.listen(Session,'after_commit',die)
complete(engine,ticket,result.to_assessment(),rich=result)
raise AssertionError("Interruption point missed")
"""


@pytest.mark.parametrize(
    "point", ["intake", "before_claim", "claimed", "computing", "computed", "saving", "committed"]
)
def test_abrupt_exit(point, engine, settings, item):
    item["captured_at"] = stamp(now())
    secret = secrets.token_hex(32)
    with TestClient(create_app(settings)) as c:
        headers = {"X-Report-Capability": secret}
        if point != "intake":
            assert c.post(PATH, json=item, headers=headers).status_code == 202
        result = subprocess.run(
            [sys.executable, "-c", CRASH],
            env={
                **os.environ,
                "TEST_POINT": point,
                "TEST_URL": PATH,
                "TEST_EVENT": json.dumps(item),
                "TEST_PROOF": secret,
                "RESILINET_DB_PATH": str(settings.db_path),
                "RESILINET_LEASE_SECONDS": "30",
            },
            timeout=30,
        )
        assert result.returncode == 77
        assert c.post(PATH, json=item, headers=headers).json()["status"] == "duplicate"
    assert len(rows(engine, v1.reports)) == len(rows(engine, v1.jobs)) == 1
    assert len(rows(engine, v1.analyses)) == int(point == "committed")
    later = now() + timedelta(seconds=35)
    recovered = claim(engine, settings, "new", clock=lambda: later)
    if point == "committed":
        assert recovered is None
    else:
        assert recovered
        output = ArpitIntelligenceAdapter(settings).analyze_snapshot(
            recovered.item, recovered.snapshot
        )
        assert complete(engine, recovered, output.to_assessment(), rich=output, clock=lambda: later)
    assert len(rows(engine, v1.analyses)) == 1 and rows(engine, v1.jobs)[0].status == "completed"
