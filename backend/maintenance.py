"""Explicit local seed, online backup and isolated restore operations."""

import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.dialects.sqlite import insert

from backend.config import Settings, local_path
from backend.persistence.db import database, now, stamp, write
from backend.persistence.v1 import disasters, jobs, memberships, users

DEMO_DISASTER = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0001"
DEMO_USER = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0002"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def seed(engine: Engine, token: str):
    if not (32 <= len(token) <= 256 and token.isascii() and token.isalnum()):
        raise ValueError("Set RESILINET_DEMO_TOKEN to 32–256 random ASCII letters/digits")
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
            .values(user_id=DEMO_USER, token_hash=digest(token), status="active")
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        if session.scalar(select(users.c.token_hash).where(users.c.user_id == DEMO_USER)) != digest(
            token
        ):
            raise ValueError("Demo user exists with another credential")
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
    sub.add_parser("review").add_argument("disaster_id", type=UUID)
    sub.add_parser("backup").add_argument("target", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("source", type=Path)
    restore.add_argument("target", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.command == "seed":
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
