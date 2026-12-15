from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from backend.maintenance import DEMO_DISASTER
from backend.schemas import Assessment

PATH = f"/api/disasters/{DEMO_DISASTER}/sos"
TOKEN = "testOnly" + uuid4().hex


def login_as(client, username="demo", password=TOKEN):
    result = client.post("/api/auth/login", json={"username": username, "password": password})
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def migrate(settings, revision="head"):
    config = Config("alembic.ini")
    config.attributes["settings"] = settings
    command.upgrade(config, revision)


def rows(engine, table):
    with engine.connect() as connection:
        return connection.execute(select(table)).all()


def fixture_analysis(item):
    return Assessment(
        schema_version=1, category="fixture", summary="synthetic only", priority=95, confidence=0.2
    )


def group_path(item):
    return PATH.removesuffix("sos") + "reports/" + item["event_id"] + "/incident"


def change(incident=None, *, create=False, version=0):
    return dict(
        schema_version=1,
        change_id=str(uuid4()),
        incident_id=incident,
        expected_version=version,
        create_incident=create,
    )
