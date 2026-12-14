"""Exercise Uvicorn on a kernel-assigned loopback port with an isolated DB."""

import json
import socket
import time
from http.client import HTTPConnection
from threading import Thread

import uvicorn

from backend.main import create_app
from backend.persistence.v1 import jobs, reports
from tests.support import PATH, rows


def test_uvicorn_loopback(engine, settings, item, client):
    config = uvicorn.Config(
        create_app(settings),
        host="127.0.0.1",
        port=0,
        access_log=False,
        log_config=None,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            conn = HTTPConnection(host, port, timeout=5)
            try:
                conn.request("GET", "/api/health")
                response = conn.getresponse()
                assert response.status == 200 and json.load(response)["ready"]
                conn.request("GET", "/openapi.json")
                paths = json.load(conn.getresponse())["paths"]
                assert len(paths) == 129
                assert "get" in paths["/api/health/dependencies"]
                assert "post" in paths["/api/disasters/{disaster_id}/simulation/runs"]
                conn.request(
                    "POST",
                    PATH,
                    body=json.dumps(item),
                    headers={
                        "Authorization": client.headers["Authorization"],
                        "Content-Type": "application/json",
                    },
                )
                response = conn.getresponse()
                assert response.status == 202
                receipt = json.load(response)
                assert rows(engine, reports)[0].event_id == receipt["event_id"]
                assert rows(engine, jobs)[0].job_id == receipt["job_id"]
            finally:
                conn.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()
