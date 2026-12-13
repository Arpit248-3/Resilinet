"""Explicit local seed, online backup and isolated restore operations."""

import argparse
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert

from backend.config import DEMO_USER, Settings, local_path
from backend.persistence.db import database, now, stamp, write
from backend.persistence.v1 import disasters, jobs, memberships, users
from backend.persistence.v3 import capabilities, credentials, sessions
from backend.security import hasher, verify_password

DEMO_DISASTER = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001"


def seed(engine: Engine, token: str):
    if not (32 <= len(token) <= 256 and token.isascii() and token.isalnum()):
        raise ValueError("Set RESILINET_DEMO_TOKEN to 32–256 random ASCII letters/digits")
    with engine.connect() as conn:
        previous = conn.scalar(select(credentials.c.password_hash).filter_by(user_id=DEMO_USER))
    if previous and not verify_password(previous, token):
        raise ValueError("Demo user exists with another credential")
    encoded = previous or hasher.hash(token)
    with write(engine) as session:
        session.execute(
            insert(disasters)
            .values(
                disaster_id=DEMO_DISASTER,
                name="Local exercise",
                status="active",
                updated_at=stamp(now()),
            )
            .on_conflict_do_nothing(index_elements=["disaster_id"])
        )
        session.execute(
            insert(users)
            .values(user_id=DEMO_USER, token_hash=uuid4().hex + uuid4().hex, status="active")
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        session.execute(
            insert(credentials)
            .values(user_id=DEMO_USER, username="demo", password_hash=encoded)
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        if (
            session.scalar(select(credentials.c.password_hash).filter_by(user_id=DEMO_USER))
            != encoded
        ):
            raise ValueError("Concurrent seed conflict")
        session.execute(
            insert(memberships)
            .values(disaster_id=DEMO_DISASTER, user_id=DEMO_USER, role="operator", status="active")
            .on_conflict_do_nothing()
        )


def snapshot(source: Path, target: Path):
    source, target = local_path(source), local_path(target)
    deadline = time.monotonic() + 60

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("Snapshot deadline reached")

    if not source.is_file():
        raise FileNotFoundError("Missing snapshot source")
    if any(Path(str(target) + extra).exists() for extra in ("-wal", "-shm", "-journal")):
        raise FileExistsError("Destination has sidecar files")
    # Reserve the filename exclusively. A failed copy must never replace an old snapshot.
    os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=2)) as src,
            closing(sqlite3.connect(target, timeout=2)) as dest,
        ):
            for conn in (src, dest):
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA synchronous=FULL")
            src.execute("SELECT version_num FROM alembic_version").fetchone()
            src.backup(dest, pages=128, progress=progress, sleep=0.05)
            if (
                dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or dest.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError("Invalid snapshot")
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def review(engine: Engine, disaster_id: UUID):
    statement = (
        select(jobs.c.job_id, jobs.c.attempt_count, jobs.c.last_error_code, jobs.c.created_at)
        .where(jobs.c.disaster_id == str(disaster_id), jobs.c.status == "manual_review")
        .order_by(jobs.c.created_at)
    )
    with engine.connect() as connection:
        for row in connection.execute(statement).mappings():
            print(json.dumps(dict(row)))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed")
    sub.add_parser("prune-access")
    setup = sub.add_parser("bootstrap")
    setup.add_argument("disaster_id", type=UUID)
    setup.add_argument("username")
    sub.add_parser("review").add_argument("disaster_id", type=UUID)
    sub.add_parser("backup").add_argument("target", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("source", type=Path)
    restore.add_argument("target", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.command == "prune-access":
        with write(database(settings)) as s:
            cutoff = stamp(now())
            for table in (sessions, capabilities):
                s.execute(table.delete().where(table.c.expires_at <= cutoff))
    elif args.command == "bootstrap":
        from pydantic import ValidationError

        from backend.accounts import bootstrap
        from backend.errors import Problem

        try:
            result = bootstrap(
                database(settings),
                str(args.disaster_id),
                args.username,
                os.environ.get("RESILINET_BOOTSTRAP_PASSWORD", ""),
            )
        except (ValidationError, Problem):
            parser.error("Invalid bootstrap input or existing administrator")
        print("Created administrator", result["entity_id"])
    elif args.command == "seed":
        if settings.environment == "production":
            parser.error("Demo seed disabled in production")
        seed(database(settings), os.getenv("RESILINET_DEMO_TOKEN", ""))
        print(f"Demo operation {DEMO_DISASTER}")
    elif args.command == "review":
        review(database(settings), args.disaster_id)
    elif args.command == "backup":
        snapshot(settings.db_path, args.target)
    else:
        snapshot(args.source, args.target)


if __name__ == "__main__":
    main()
