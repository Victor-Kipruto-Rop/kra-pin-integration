#!/usr/bin/env python3
"""Exercise the actual local Prometheus rules/scrape engine with synthetic metrics.

The monitor snapshot is generated in memory; all listeners bind loopback,
Prometheus uses a temporary TSDB and no remote write or Alertmanager.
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
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "local_monitor", ROOT / "scripts/phase6-monitor.py"
)
assert spec and spec.loader
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)

ALERTS = {
    ("KraLocalMockObservationMissing", "ruby"),
    ("KraLocalMockObservationUnusable", "dotnet"),
    ("KraLocalMockObservationStale", "java"),
    ("KraLocalMockProbeFailed", "python"),
}


def fixture_metrics(faults=False):
    now = int(time.time())
    samples = {
        n: {"observed_at": now, "ok": True, "reason": "ok", "elapsed_ms": 1}
        for n in monitor.RUNTIMES
    }
    if faults:
        samples.pop("dotnet")
        samples["python"].update(ok=False, reason="unreachable")
    emitted = monitor.prometheus(
        monitor.report({"version": 1, "samples": samples}, now=now)
    )
    if not faults:
        return emitted
    # Freeze one timestamp behind otherwise healthy metrics. Remove one
    # runtime's series completely to rehearse missing-series alert distinct
    # from explicit no-data. This is scripted evidence only, not real health.
    lines = []
    for line in emitted.splitlines():
        if 'runtime="ruby"' in line:
            continue
        if line.startswith('kra_mock_probe_observed_at_seconds{runtime="java"}'):
            line = f'kra_mock_probe_observed_at_seconds{{runtime="java"}} {now - 121}'
        lines.append(line)
    return "\n".join(lines) + "\n"


def read_json(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        raw = response.read(262145)
        if response.status != 200 or len(raw) > 262144:
            raise RuntimeError("Prometheus local API rejected request")
        body = json.loads(raw)
        if body.get("status") != "success":
            raise RuntimeError("Prometheus local API failure")
        return body["data"]
    finally:
        conn.close()


def await_condition(predicate, proc, message, limit=20):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Local Prometheus exited")
        try:
            if predicate():
                return
        except (OSError, http.client.HTTPException, KeyError, ValueError, RuntimeError):
            pass
        time.sleep(0.2)
    raise AssertionError(message)


def run(binary, work):
    state = {"faults": False}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            with lock:
                text = fixture_metrics(state["faults"])
            data = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    sink = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    sink.daemon_threads = True
    thread = threading.Thread(target=sink.serve_forever, daemon=True)
    thread.start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = {
        "global": {"scrape_interval": "1s", "evaluation_interval": "1s"},
        "rule_files": [str(ROOT / "ops/prometheus/phase6-local-alerts.yml")],
        "scrape_configs": [
            {
                "job_name": "kra-local-mock-monitor",
                "scrape_timeout": "1s",
                "static_configs": [
                    {"targets": [f"127.0.0.1:{sink.server_address[1]}"]}
                ],
            }
        ],
    }
    path = work / "prometheus.json"
    path.write_text(json.dumps(config))
    safe = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "TMP",
            "TMPDIR",
            "LD_LIBRARY_PATH",
        }
    }
    proc = None
    try:
        proc = subprocess.Popen(
            [
                binary,
                "--config.file=" + str(path),
                "--storage.tsdb.path=" + str(work / "tsdb"),
                "--web.listen-address=127.0.0.1:" + str(port),
                "--storage.tsdb.retention.time=1h",
                "--log.level=error",
            ],
            env=safe,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        def alert_set():
            alerts = read_json(port, "/api/v1/alerts")["alerts"]
            return {
                (a["labels"]["alertname"], a["labels"].get("runtime"))
                for a in alerts
                if a["state"] == "firing"
            }

        def all_series():
            result = read_json(
                port,
                "/api/v1/query?query=count%28kra_mock_probe_observed_at_seconds%29",
            )["result"]
            return len(result) == 1 and result[0]["value"][1] == "9"

        await_condition(
            lambda: all_series() and alert_set() == set(),
            proc,
            "all-nine fresh local observation not healthy",
        )
        with lock:
            state["faults"] = True
        await_condition(
            lambda: alert_set() == ALERTS,
            proc,
            "four local fault rules did not fire",
            limit=25,
        )
        with lock:
            state["faults"] = False
        await_condition(
            lambda: all_series() and alert_set() == set(),
            proc,
            "local fault rule recovery failed",
            limit=25,
        )
        print(
            "PASS: actual private Prometheus scrape and rule evaluation; four scripted failed/stale/missing/no-data alerts fired then cleared; no external alert delivery or provider calls."
        )
    finally:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        sink.shutdown()
        sink.server_close()
        thread.join(timeout=3)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prometheus", required=True, type=Path)
    p.add_argument("--work-dir", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="kra-phase6-prom-", dir=args.work_dir
    ) as path:
        run(str(args.prometheus.resolve()), Path(path))


if __name__ == "__main__":
    main()
