import json
import sqlite3
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import DEMO_DISASTER, review
from backend.persistence.db import write
from backend.persistence.v1 import jobs, memberships, reports
from backend.security import create_identity, hasher
from backend.worker import process_one
from tests.support import PATH, fixture_analysis, login_as, rows


def test_storage_guards(tmp_path, settings, monkeypatch):
    for path in [
        tmp_path / "OneDrive" / "synced.db",
        "//example.invalid/share/file.db",
        "relative.db",
    ]:
        with pytest.raises(ValidationError):
            Settings(db_path=path)
    with pytest.raises(ValidationError):
        Settings(db_path=settings.db_path, cors_origins=["*"])
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 50, 4))
    with TestClient(create_app(settings)) as api:
        assert api.get("/api/health/live").status_code == 200
        assert api.get("/api/health/ready").status_code == 503


def test_different_author_cannot_replay(engine, client, accepted, item):
    token = uuid4().hex
    user = str(uuid4())
    encoded = hasher.hash(token)
    with write(engine) as session:
        create_identity(session, user, "other-author", encoded)
        session.execute(
            memberships.insert().values(
                disaster_id=DEMO_DISASTER, user_id=user, role="reporter", status="active"
            )
        )
    response = client.post(PATH, json=item, headers=login_as(client, "other-author", token))
    assert response.status_code == 409 and accepted["job_id"] not in response.text
    assert len(rows(engine, jobs)) == 1


def test_review_is_scoped_and_redacted(engine, settings, item, accepted, capsys):
    def malformed(event):
        return fixture_analysis(event).model_copy(update={"priority": -1})

    assert process_one(engine, settings, "review", malformed)
    review(engine, uuid4())
    assert not capsys.readouterr().out
    review(engine, UUID(DEMO_DISASTER))
    text = capsys.readouterr().out
    assert item["text"] not in text and item["event_id"] not in text
    assert json.loads(text)["last_error_code"] == "invalid_analysis"


def test_real_zero_is_preserved(client, item, engine):
    item["location"] = dict(
        latitude=0,
        longitude=0,
        accuracy_m=15.5,
        source="gps",
        captured_at="2080-01-01T01:10:00.123456Z",
    )
    response = client.post(PATH, json=item)
    assert response.status_code == 202 and response.json()["clock_suspect"]
    (report,) = rows(engine, reports)
    assert report.latitude == report.longitude == 0 and report.accuracy_m == 15.5
    assert (
        json.loads(report.original_json)["location"]["captured_at"]
        == item["location"]["captured_at"]
    )
