import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from datasets.seed import CONTRACTS, load_flood, seed


@pytest.fixture(scope="session")
def spec():
    return yaml.safe_load((CONTRACTS / "openapi.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def operations(spec):
    return {op["operationId"]: op for path in spec["paths"].values() for op in path.values()}


@pytest.fixture(scope="session")
def check_schema(spec):
    def validate(schema, value):
        if isinstance(schema, str):
            schema = {"$ref": f"#/components/schemas/{schema}"}
        root = {"components": spec["components"], **schema}
        Draft202012Validator(root, format_checker=FormatChecker()).validate(value)

    return validate


@pytest.fixture(scope="session")
def flood():
    return load_flood()


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as connection:
        seed(connection)
        yield connection


@pytest.fixture
def db_path():
    """Seed once, then let each FastAPI worker open its own SQLite connection."""
    with TemporaryDirectory(prefix="resilinet-test-") as folder:
        path = Path(folder) / "flood.db"
        with closing(sqlite3.connect(path)) as connection:
            seed(connection)
        yield path


@pytest.fixture(scope="session")
def sync_examples(operations):
    media = operations["syncEvents"]["requestBody"]["content"]["application/json"]
    return {name: item["value"]["events"][0] for name, item in media["examples"].items()}
