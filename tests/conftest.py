from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.maintenance import seed
from backend.persistence.db import database
from tests.support import PATH, TOKEN, login_as, migrate


@pytest.fixture
def settings(tmp_path):
    return Settings(
        db_path=tmp_path / "test db.sqlite3",
        busy_ms=500,
        lease_seconds=30,
        max_attempts=3,
        body_bytes=32768,
        request_seconds=5,
    )


@pytest.fixture
def engine(settings):
    migrate(settings)
    db = database(settings)
    seed(db, TOKEN)
    return db


@pytest.fixture
def client(settings, engine):
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_as(client))
        yield client


@pytest.fixture
def item():
    return dict(
        schema_version=1,
        event_id=str(uuid4()),
        text="synthetic-medical-marker",
        captured_at="2026-12-13T23:45:01+05:30",
        affected_people=3,
        location={"source": "manual", "landmark": "synthetic-address-marker"},
    )


@pytest.fixture
def accepted(client, item):
    response = client.post(PATH, json=item)
    assert response.status_code == 202, response.text
    return response.json()
