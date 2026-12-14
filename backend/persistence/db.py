import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from backend.config import Settings
from backend.persistence import v1, v2, v3, v4, v5, v6, v7, v8, v9, v10

HEAD = "0010"
TABLES = (
    v1.TABLES
    + v2.TABLES
    + v3.TABLES
    + v4.TABLES
    + v5.TABLES
    + v6.TABLES
    + v7.TABLES
    + v8.TABLES
    + v9.TABLES
    + v10.TABLES
)


def now() -> datetime:
    return datetime.now(UTC)


def stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def database(settings: Settings, *, create: bool = False) -> Engine:
    path = settings.db_path
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    def connect():
        version = sqlite3.sqlite_version_info
        # Reject builds without SQLite's WAL-reset fix on the multi-connection path.
        if version < (3, 51, 3) and not (
            (3, 50, 7) <= version < (3, 51) or (3, 44, 6) <= version < (3, 45)
        ):
            raise sqlite3.OperationalError("SQLite WAL update required")
        if create and not path.exists():
            path.touch(mode=0o600, exist_ok=True)
        mode = "rw"
        return sqlite3.connect(
            f"{path.as_uri()}?mode={mode}",
            uri=True,
            timeout=settings.busy_ms / 1000,
            check_same_thread=False,
        )

    engine = create_engine("sqlite://", creator=connect, poolclass=NullPool, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def configure(conn, _):
        conn.execute(f"PRAGMA busy_timeout={settings.busy_ms}")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA recursive_triggers=ON")
        if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise sqlite3.OperationalError("WAL unavailable")
        conn.execute("PRAGMA synchronous=FULL")

    return engine


def worker_heartbeat(engine: Engine, kind: str) -> None:
    seen = stamp(now())
    with write(engine) as session:
        session.execute(
            insert(v10.worker_heartbeats)
            .values(kind=kind, seen_at=seen)
            .on_conflict_do_update(index_elements=["kind"], set_={"seen_at": seen})
        )


def locked(exc: DBAPIError) -> bool:
    code = getattr(exc.orig, "sqlite_errorcode", 0)
    return (code & 255) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}


def ready(session: Session) -> str:
    if (
        session.scalar(
            text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='alembic_version'")
        )
        != 1
    ):
        return "schema_missing"
    if session.scalar(text("SELECT version_num FROM alembic_version")) != HEAD:
        return "schema_missing"
    rows = session.execute(
        text(
            "SELECT m.name, p.name FROM sqlite_master m JOIN pragma_table_info(m.name) p "
            "WHERE m.type='table'"
        )
    )
    columns = set(rows.tuples())
    if any((table.name, col.name) not in columns for table in TABLES for col in table.columns):
        return "schema_missing"
    return "ready"


@contextmanager
def write(engine: Engine) -> Iterator[Session]:
    # Acquire the single writer BEFORE reading versions. No model calls or network I/O here.
    with Session(engine) as session, session.begin():
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        if session.scalar(text("SELECT version_num FROM alembic_version")) != HEAD:
            raise sqlite3.OperationalError("Incomplete migration")
        yield session
    # The caller can return an acknowledgement only after Session.begin committed.
