import importlib.util
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "monitor", Path(__file__).with_name("phase6-monitor.py")
)
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)

HEALTHY = b'{"status":"ok","environment":"sandbox","mock":true}'
SECRET = "fixture-secret-do-not-output"


@contextmanager
def server(
    body=HEALTHY, status=200, headers=(), drip=False, content_type="application/json"
):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                if drip:
                    for byte in body:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(0.04)
                else:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    instance = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    instance.daemon_threads = True
    thread = threading.Thread(
        target=instance.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield instance.server_address[1], requests
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=2)


class MonitorTest(unittest.TestCase):
    def test_real_http_healthy(self):
        with server() as (port, requests):
            sample = monitor.probe(port)
        self.assertTrue(sample["ok"])
        self.assertEqual("ok", sample["reason"])
        self.assertEqual([("/health", None)], requests)

    def test_identity_and_strict_json(self):
        cases = (
            (
                b'{"status":"ok","environment":"sandbox","mock":false}',
                "identity_mismatch",
            ),
            (
                b'{"status":"ok","environment":"production","mock":true}',
                "identity_mismatch",
            ),
            (b'{"status":"ok","environment":"sandbox","mock":1}', "identity_mismatch"),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"provider":"healthy"}',
                "identity_mismatch",
            ),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"services":22.0}',
                "identity_mismatch",
            ),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"writes_enabled":true}',
                "identity_mismatch",
            ),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"mock":true}',
                "invalid_response",
            ),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"moc\\u006b":true}',
                "invalid_response",
            ),
            (HEALTHY + b"{}", "invalid_response"),
            (b"not json", "invalid_response"),
            (b"\xff", "invalid_response"),
            (HEALTHY + b" " * 8192, "invalid_response"),
            (
                b'{"status":"ok","environment":"sandbox","mock":true,"extra":NaN}',
                "invalid_response",
            ),
            (HEALTHY[:-1] + b',"services":22,"writes_enabled":false}', "ok"),
        )
        for body, expected in cases:
            with self.subTest(expected=expected), server(body=body) as (port, _):
                self.assertEqual(expected, monitor.probe(port)["reason"])

    def test_non_200_redirect_and_unreachable(self):
        with (
            server() as (target, destination),
            server(
                status=302, headers=(("Location", f"http://127.0.0.1:{target}/secret"),)
            ) as (port, origin),
        ):
            self.assertEqual("redirect", monitor.probe(port)["reason"])
            self.assertEqual([], destination)
            self.assertEqual([("/health", None)], origin)
        with server(status=503) as (port, _):
            self.assertEqual("http_status", monitor.probe(port)["reason"])
        # Bound-but-not-listening socket reliably refuses a connection.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.assertEqual(
                "unreachable", monitor.probe(sock.getsockname()[1])["reason"]
            )

    def test_absolute_timeout_trickling_body(self):
        with server(drip=True) as (port, _):
            started = time.monotonic()
            self.assertEqual("timeout", monitor.probe(port, timeout=0.2)["reason"])
            self.assertLess(time.monotonic() - started, 1.0)

    def test_ambiguous_framing_rejected(self):
        with server(headers=(("Content-Length", str(len(HEALTHY))),)) as (port, _):
            self.assertEqual("invalid_response", monitor.probe(port)["reason"])
        with server(content_type="text/plain") as (port, _):
            self.assertEqual("invalid_response", monitor.probe(port)["reason"])

    def test_report_fresh_failed_stale_no_data_future(self):
        base = {"observed_at": 100, "ok": True, "reason": "ok", "elapsed_ms": 10}
        assert monitor.STALE_SECONDS == 120
        snapshot = {
            "version": 1,
            "samples": {
                "java": base,
                "go": {**base, "ok": False, "reason": "timeout"},
                "python": {**base, "observed_at": 0},
                "rust": {**base, "observed_at": 200},
            },
        }
        value = monitor.report(snapshot, now=150)
        by_id = {row["runtime"]: row for row in value["runtimes"]}
        self.assertEqual("healthy", by_id["java"]["state"])
        self.assertEqual("failed", by_id["go"]["state"])
        self.assertEqual("stale", by_id["python"]["state"])
        self.assertEqual("no_data", by_id["rust"]["state"])
        self.assertEqual("no_data", by_id["dotnet"]["state"])
        self.assertEqual(8, value["alert_count"])
        self.assertEqual("unknown", value["provider_health"])
        self.assertEqual("unknown", value["dependency_health"])
        self.assertEqual(
            "stale", monitor.report(snapshot, now=220)["runtimes"][4]["state"]
        )
        metric = monitor.prometheus(value)
        self.assertEqual(
            36,
            sum(
                line.startswith("kra_mock_probe_state{") for line in metric.splitlines()
            ),
        )
        for row in value["runtimes"]:
            self.assertEqual(
                4,
                sum(
                    line.startswith(
                        f'kra_mock_probe_state{{runtime="{row["runtime"]}",'
                    )
                    for line in metric.splitlines()
                ),
            )

    def test_observation_timestamp_is_invariant_when_report_ages(self):
        snapshot = {
            "version": 1,
            "samples": {
                "java": {
                    "observed_at": 100,
                    "ok": True,
                    "reason": "ok",
                    "elapsed_ms": 10,
                },
                "go": {
                    "observed_at": 100,
                    "ok": False,
                    "reason": "timeout",
                    "elapsed_ms": 10,
                },
                "rust": {
                    "observed_at": 200,
                    "ok": True,
                    "reason": "ok",
                    "elapsed_ms": 10,
                },
            },
        }
        fresh = monitor.report(snapshot, now=150)
        stale = monitor.report(snapshot, now=220)
        by_runtime = {row["runtime"]: row for row in fresh["runtimes"]}
        self.assertEqual(100, by_runtime["java"]["observed_at_unix_seconds"])
        self.assertEqual(100, by_runtime["go"]["observed_at_unix_seconds"])
        self.assertIsNone(by_runtime["rust"]["observed_at_unix_seconds"])
        self.assertIsNone(by_runtime["dotnet"]["observed_at_unix_seconds"])
        fresh_metrics = monitor.prometheus(fresh)
        stale_metrics = monitor.prometheus(stale)
        for metrics in (fresh_metrics, stale_metrics):
            self.assertIn(
                'kra_mock_probe_observed_at_seconds{runtime="java"} 100\n', metrics
            )
            self.assertIn(
                'kra_mock_probe_observed_at_seconds{runtime="go"} 100\n', metrics
            )
            self.assertIn(
                'kra_mock_probe_observed_at_seconds{runtime="dotnet"} -1\n', metrics
            )
            self.assertEqual(
                9,
                sum(
                    line.startswith("kra_mock_probe_observed_at_seconds{")
                    for line in metrics.splitlines()
                ),
            )
        self.assertIn(
            'kra_mock_probe_observed_at_seconds{runtime="rust"} -1\n', fresh_metrics
        )
        self.assertIn(
            'kra_mock_probe_state{runtime="java",state="stale"} 1\n', stale_metrics
        )
        invalid = monitor.report(
            {"version": 1, "samples": {"java": {"observed_at": SECRET}}}
        )
        invalid_metrics = monitor.prometheus(invalid)
        self.assertNotIn(SECRET, invalid_metrics)
        self.assertIn(
            'kra_mock_probe_observed_at_seconds{runtime="java"} -1\n', invalid_metrics
        )

    def test_redaction_guard(self):
        data = HEALTHY[:-1] + b',"extra":"' + SECRET.encode() + b'"}'
        with server(body=data, headers=(("X-Secret", SECRET),)) as (port, _):
            sample = monitor.probe(port)
        report = monitor.report({"version": 1, "samples": {"java": sample}})
        for output in (
            json.dumps(report),
            monitor.prometheus(report),
            json.dumps(sample),
        ):
            self.assertNotIn(SECRET, output)
            self.assertNotIn("127.0.0.1", output)
        corrupted = {"version": 1, "samples": {"java": {**sample, "reason": SECRET}}}
        value = monitor.report(corrupted)
        self.assertEqual(9, value["alert_count"])
        self.assertNotIn(SECRET, json.dumps(value))

    def test_explicit_map_and_state_validation(self):
        ports = {runtime: idx + 10000 for idx, runtime in enumerate(monitor.RUNTIMES)}
        self.assertEqual(ports, monitor.validate_ports(ports))
        for bad in (
            {},
            {**ports, "java": "http://evil"},
            {**ports, "java": True},
            {**ports, "java": 65536},
            {**ports, "java": ports["python"]},
            {**ports, "other": 1234},
        ):
            with self.assertRaises(ValueError):
                monitor.validate_ports(bad)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            snapshot = {"version": 1, "samples": {}}
            monitor.write_snapshot(path, snapshot)
            self.assertEqual(snapshot, monitor.read_bounded(path, monitor.MAX_STATE))
            self.assertEqual(0o600, os.stat(path).st_mode & 0o777)
            path.unlink()
            stream = StringIO()
            with redirect_stdout(stream):
                self.assertEqual(1, monitor.main(["report", "--state", str(path)]))
            self.assertEqual(9, json.loads(stream.getvalue())["alert_count"])
            path.write_text(
                '{"version":1,"samples":{"java":{"reason":"' + SECRET + '"}}}'
            )
            stream = StringIO()
            with redirect_stdout(stream):
                self.assertEqual(1, monitor.main(["report", "--state", str(path)]))
            self.assertNotIn(SECRET, stream.getvalue())
            self.assertIn("invalid_snapshot", stream.getvalue())

    def test_collect_nine_real_loopback_listeners(self):
        from contextlib import ExitStack

        with ExitStack() as stack:
            listeners = [stack.enter_context(server()) for _ in monitor.RUNTIMES]
            ports = dict(
                zip(monitor.RUNTIMES, [entry[0] for entry in listeners], strict=True)
            )
            value = monitor.report(monitor.collect(ports))
            self.assertEqual(0, value["alert_count"])
            self.assertTrue(
                all(requests == [("/health", None)] for _, requests in listeners)
            )

    def test_cli_collection_and_prometheus_snapshot(self):
        from contextlib import ExitStack

        with ExitStack() as stack, tempfile.TemporaryDirectory() as directory:
            listeners = [stack.enter_context(server()) for _ in monitor.RUNTIMES]
            ports = dict(
                zip(monitor.RUNTIMES, [entry[0] for entry in listeners], strict=True)
            )
            config = Path(directory) / "ports.json"
            state = Path(directory) / "state.json"
            config.write_text(json.dumps(ports), encoding="utf-8")
            stream = StringIO()
            with redirect_stdout(stream):
                code = monitor.main(
                    ["collect", "--ports", str(config), "--state", str(state)]
                )
            self.assertEqual(0, code)
            self.assertEqual(0, json.loads(stream.getvalue())["alert_count"])
            stream = StringIO()
            with redirect_stdout(stream):
                code = monitor.main(
                    ["report", "--state", str(state), "--format", "prometheus"]
                )
            self.assertEqual(0, code)
            self.assertEqual(
                36,
                sum(
                    line.startswith("kra_mock_probe_state{")
                    for line in stream.getvalue().splitlines()
                ),
            )
            # Every collect writes new observations; a failed probe cannot reuse old success.
            listeners[0][1].clear()
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                ports["python"] = sock.getsockname()[1]
                config.write_text(json.dumps(ports), encoding="utf-8")
                stream = StringIO()
                with redirect_stdout(stream):
                    code = monitor.main(
                        ["collect", "--ports", str(config), "--state", str(state)]
                    )
                self.assertEqual(1, code)
                observed = json.loads(stream.getvalue())
                self.assertEqual(1, observed["alert_count"])
                self.assertEqual("failed", observed["runtimes"][0]["state"])


if __name__ == "__main__":
    unittest.main()
