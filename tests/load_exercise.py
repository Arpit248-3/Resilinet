"""Loopback-only, temporary file-backed recovery and throughput drill."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

import httpx
import psutil
from sqlalchemy import text

from backend.config import Settings
from backend.exercise import D
from backend.maintenance import seed
from backend.persistence.db import database, now, stamp
from backend.reconciliation import check
from backend.security import reading
from tests.support import migrate


def event():
    return dict(
        schema_version=1,
        event_id=str(uuid4()),
        captured_at=stamp(now()),
        capability_token=secrets.token_hex(32),
        text="Exercise. Water needed at Willow Bend.",
    )


async def drill(path, seconds):
    settings = Settings(db_path=path)
    migrate(settings)
    engine = database(settings)
    seed(engine, secrets.token_hex(32))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, RESILINET_DB_PATH=str(path), RESILINET_LEASE_SECONDS="5")
    procs = []

    def start(*args):
        p = subprocess.Popen(
            [sys.executable, "-m", *args],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(p)
        return p

    def stop():
        for p in procs:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=8)
        procs.clear()

    def counts():
        with engine.connect() as c:
            return dict(c.execute(text("select status,count(*) from jobs group by status")).all())

    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        timeout=12,
        trust_env=False,
        limits=httpx.Limits(max_connections=110, max_keepalive_connections=110),
    ) as client:

        async def launch():
            p = start(
                "uvicorn",
                "backend.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            )
            for _ in range(160):
                if p.poll() is not None:
                    raise RuntimeError("Uvicorn failed")
                try:
                    if (await client.get("/api/health/ready")).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError("Server not ready")
            start("backend.worker", "--adapter", "backend.engine_adapter:analyze")
            wrapper = psutil.Process(p.pid)
            # On Windows the venv launcher owns a child running the actual interpreter.
            return max(
                [wrapper, *wrapper.children(recursive=True)],
                key=lambda proc: proc.memory_info().rss,
            )

        try:
            server = await launch()
            expected = set()

            async def phase(name, concurrency, batches, *, restart=False, sustain=False):
                nonlocal server
                durations = []
                codes = Counter()
                peak = 0
                start_at = time.monotonic()
                server.cpu_percent()
                for items in batches:
                    expected.update(e["event_id"] for e in items)

                async def send(items):
                    nonlocal peak
                    t = time.monotonic()
                    try:
                        if items:
                            response = await client.post(
                                "/api/sync",
                                json=dict(
                                    schema_version=1,
                                    batch_id=str(uuid4()),
                                    disaster_id=D,
                                    events=items,
                                ),
                            )
                        else:
                            response = await client.get("/api/health/ready")
                        result = response.json()
                        if response.status_code != 200:
                            codes[
                                result.get("error", {}).get("code", str(response.status_code))
                            ] += 1
                            return items
                        if not items:
                            codes["health"] += 1
                            return []
                        retry = []
                        assert len(items) == len(result["results"])
                        for row, ack in zip(items, result["results"], strict=True):
                            assert row["event_id"] == ack["event_id"]
                            codes[ack.get("error_code") or ack["status"]] += 1
                            if ack["status"] not in ("accepted", "duplicate"):
                                assert ack["status"] == "retryable_error"
                                retry.append(row)
                        return retry
                    except httpx.TransportError:
                        codes["transport"] += 1
                        return items
                    finally:
                        durations.append(round((time.monotonic() - t) * 1000, 2))
                        try:
                            peak = max(peak, server.memory_info().rss)
                        except psutil.NoSuchProcess:
                            if not restart:
                                raise

                if restart:
                    active = [asyncio.create_task(send(b)) for b in batches[:concurrency]]
                    await asyncio.sleep(0.18)
                    stop()
                    await asyncio.gather(*active)
                    server = await launch()
                    server.cpu_percent()
                if sustain:
                    while time.monotonic() - start_at < seconds:
                        rows = [event()]
                        expected.add(rows[0]["event_id"])
                        retry, *_ = await asyncio.gather(send(rows), send([]), send([]))
                        if retry:
                            batches.append(retry)
                        await asyncio.sleep(1)
                rounds = 0
                failures = 0
                while batches:
                    retry = []
                    for i in range(0, len(batches), concurrency):
                        group = batches[i : i + concurrency]
                        results = await asyncio.gather(*(send(b) for b in group))
                        retry.extend(r for r in results if r)
                    failures += len(retry)
                    batches = retry
                    rounds += 1
                    if rounds > 100:
                        raise RuntimeError("Retry limit")
                    if batches:
                        await asyncio.sleep(min(0.1 * rounds, 1))
                elapsed = time.monotonic() - start_at
                durations.sort()
                print(
                    json.dumps(
                        dict(
                            phase=name,
                            clients=concurrency,
                            requests=len(durations),
                            seconds=round(elapsed, 2),
                            requests_per_second=round(len(durations) / elapsed, 2),
                            latency_ms=[
                                durations[round((len(durations) - 1) * q)]
                                for q in (0.5, 0.95, 0.99)
                            ],
                            retries=failures,
                            outcomes=dict(codes),
                            jobs=counts(),
                            api_cpu_percent=server.cpu_percent(),
                            peak_sampled_mib=round(peak / 1048576, 1),
                        )
                    ),
                    flush=True,
                )

            for n in [10, 50, 100]:
                await phase("surge", n, [[event()] for _ in range(n)])
            await phase(
                "reconnect_restart",
                20,
                [[event() for _ in range(10)] for _ in range(50)],
                restart=True,
            )
            if seconds:
                await phase("sustained", 3, [], sustain=True)
            for _ in range(240):
                if counts().get("completed", 0) == len(expected):
                    break
                await asyncio.sleep(1)
            with reading(engine) as s:
                actual = set(s.scalars(text("select event_id from reports")))
                assert actual == expected
                assert counts() == {"completed": len(expected)}, counts()
                report = check(s, D)
                assert report.total == 0, report
                print(
                    json.dumps(
                        dict(persisted=len(actual), jobs=counts(), discrepancies=report.total)
                    ),
                    flush=True,
                )
        finally:
            stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(drill(Path(folder) / "load.db", args.seconds))
