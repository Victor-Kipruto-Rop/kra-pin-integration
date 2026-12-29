#!/usr/bin/env python3
"""Test synthetic per-bundle key isolation/rotation via real local Python HTTP.

No persistent secret store, no provider traffic, no user credential rotation.
All three private mock bundles/processes are temporary and independently keyed.
"""

from __future__ import annotations

import argparse
import http.client
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "phase6_render", ROOT / "scripts/render-phase6-sandbox.py"
)
assert spec and spec.loader
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)
SAFE = {
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMP",
    "TMPDIR",
    "LD_LIBRARY_PATH",
}


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def ports():
    # Choose ephemeral ports in the renderer's allowed private range.
    sockets = []
    try:
        attempts = 0
        while len(sockets) < 3 and attempts < 50:
            attempts += 1
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            p = sock.getsockname()[1]
            if 20000 <= p <= 59999:
                sockets.append(sock)
            else:
                sock.close()
            if len(sockets) < 3 and len(sockets) == 0:
                time.sleep(0.001)
        check(len(sockets) == 3, "isolated port allocation exhausted")
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:
            s.close()


class Mock:
    def __init__(self, python, bundle, port):
        check(render.verify(bundle) == 1, "fixture bundle validation")
        self.key = None
        values = dict(
            line.split("=", 1)
            for line in (bundle / "python.env").read_text().splitlines()
        )
        self.key = values["PROXY_API_KEYS"]
        self.port = port
        safe_env = {k: v for k, v in os.environ.items() if k in SAFE}
        self.proc = subprocess.Popen(
            [
                python,
                "-m",
                "uvicorn",
                "app.asgi:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ],
            cwd=ROOT / "server",
            env={**safe_env, **values, "PYTHONDONTWRITEBYTECODE": "1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def request(self, key=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            if key is None:
                conn.request("GET", "/health")
            else:
                # Existing synthetic PIN accepted only by local MockKraClient.
                conn.request(
                    "POST",
                    "/v1/pin/verify",
                    body=json.dumps({"pin": "A000000000B", "consent": True}),
                    headers={"X-API-Key": key, "Content-Type": "application/json"},
                )
            res = conn.getresponse()
            raw = res.read(4097)
            check(len(raw) <= 4096, "fixture response oversized")
            return res.status, json.loads(raw)
        finally:
            conn.close()

    def wait(self):
        for _ in range(120):
            if self.proc.poll() is not None:
                raise RuntimeError("mock process exited")
            try:
                if self.request() == (
                    200,
                    {"status": "ok", "environment": "sandbox", "mock": True},
                ):
                    return
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.05)
        raise RuntimeError("mock startup timeout")

    def close(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait(timeout=5)


def run(python, work):
    a, b, c = ports()
    revision = "1" * 40  # Disposable fixture identity, not an invented Git release.
    dirs = [
        render.render(work / name, name, revision, p, ["python"])
        for name, p in zip(("mock-one", "mock-two", "mock-next"), (a, b, c))
    ]
    instances = []
    try:
        x = Mock(python, dirs[0], a)
        instances.append(x)
        y = Mock(python, dirs[1], b)
        instances.append(y)
        x.wait()
        y.wait()
        count = 0

        def expect(instance, key, status):
            nonlocal count
            actual, body = instance.request(key)
            check(actual == status, "wrong fixture key authorization result")
            if status == 200:
                check(
                    body.get("mock") is True and body.get("found") is True,
                    "non-mock PIN response",
                )
            else:
                check(key not in json.dumps(body), "fixture key leaked in error")
            count += 1

        expect(x, x.key, 200)
        expect(y, y.key, 200)
        expect(x, y.key, 401)
        expect(y, x.key, 401)
        prior = x.key
        x.close()
        # Use a new independently generated bundle on the next local port;
        # this rehearsal does not re-enable or reuse the old credentials.
        z = Mock(python, dirs[2], c)
        instances.append(z)
        z.wait()
        check(len({prior, y.key, z.key}) == 3, "keys reused")
        expect(z, z.key, 200)
        expect(z, prior, 401)
        expect(z, y.key, 401)
        expect(y, y.key, 200)
        expect(y, z.key, 401)
        print(
            f"PASS: {count} local mock credential isolation/rotation checks, no provider calls."
        )
    finally:
        for instance in instances:
            instance.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--work-dir", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="kra-phase6-keys-", dir=args.work_dir
    ) as path:
        run(args.python, Path(path))


if __name__ == "__main__":
    main()
