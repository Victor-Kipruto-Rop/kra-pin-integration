#!/usr/bin/env python3
"""Local mock liveness only. Never probes or describes a live provider or dependency."""

from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

RUNTIMES = (
    "python",
    "javascript",
    "typescript",
    "go",
    "java",
    "php",
    "ruby",
    "rust",
    "dotnet",
)
STATES = ("healthy", "failed", "stale", "no_data")
REASONS = (
    "ok",
    "timeout",
    "unreachable",
    "invalid_http",
    "redirect",
    "http_status",
    "invalid_response",
    "identity_mismatch",
)
MAX_JSON = 8192
MAX_STATE = 16_384
PROBE_TIMEOUT = 2.0
STALE_SECONDS = 120


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def reject_constant(_value):
    raise ValueError("invalid JSON")


def strict_json(raw: bytes, limit: int):
    if not 0 < len(raw) <= limit:
        raise ValueError("invalid size")
    return json.loads(
        raw.decode("utf-8", errors="strict"),
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
    )


def read_bounded(path: Path, limit: int):
    with path.open("rb") as stream:
        return strict_json(stream.read(limit + 1), limit)


def validate_ports(value):
    """Operator supplies a complete explicit trusted port map, not URLs."""
    if type(value) is not dict or set(value) != set(RUNTIMES):
        raise ValueError("invalid port map")
    if any(type(port) is not int or not 1 <= port <= 65535 for port in value.values()):
        raise ValueError("invalid port map")
    if len(set(value.values())) != len(RUNTIMES):
        raise ValueError("duplicate ports")
    return dict(value)


def is_mock_identity(body):
    if type(body) is not dict:
        return False
    # Only known non-sensitive mock health fields. Reject unexpected fields
    # instead of accidentally interpreting unsupported dependency status.
    if set(body) - {"status", "environment", "mock", "services", "writes_enabled"}:
        return False
    return (
        body.get("status") == "ok"
        and body.get("environment") == "sandbox"
        and body.get("mock") is True
        and (
            "services" not in body
            or (type(body["services"]) is int and body["services"] == 22)
        )
        and ("writes_enabled" not in body or body["writes_enabled"] is False)
    )


def probe(port: int, timeout: float = PROBE_TIMEOUT):
    """One bounded HTTP request; absolute timeout includes a trickling body."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid port")
    deadline = time.monotonic() + timeout
    started = time.monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    timer = None
    expired = threading.Event()
    reason = "invalid_http"
    try:
        conn.connect()
        sock = conn.sock
        if sock is None:
            raise OSError("connection absent")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError

        def terminate():
            expired.set()
            # The HTTP response may already own a socket file, even when
            # HTTPConnection.sock is None following Connection: close.
            # shutdown unblocks its reads as well.
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = threading.Timer(remaining, terminate)
        timer.daemon = True
        timer.start()
        conn.request(
            "GET",
            "/health",
            headers={"Accept": "application/json", "Connection": "close"},
        )
        with conn.getresponse() as response:
            if 300 <= response.status < 400:
                reason = "redirect"
            elif response.status != 200:
                reason = "http_status"
            else:
                reason = "invalid_response"
                types = response.headers.get_all("Content-Type", [])
                lengths = response.headers.get_all("Content-Length", [])
                codings = response.headers.get_all("Content-Encoding", [])
                transfer = response.headers.get_all("Transfer-Encoding", [])
                declared = None
                if (
                    len(types) != 1
                    or types[0].split(";", 1)[0].strip().lower() != "application/json"
                    or len(lengths) > 1
                    or (codings and codings != ["identity"])
                    or (transfer and transfer != ["chunked"])
                    or (lengths and transfer)
                ):
                    raise ValueError("invalid content framing")
                if lengths:
                    if (
                        not lengths[0].isascii()
                        or not lengths[0].isdigit()
                        or len(lengths[0]) > 5
                    ):
                        raise ValueError("invalid content length")
                    declared = int(lengths[0])
                    if not 0 < declared <= MAX_JSON:
                        raise ValueError("invalid content length")
                raw = response.read(MAX_JSON + 1)
                if declared is not None and len(raw) != declared:
                    raise ValueError("incomplete body")
                data = strict_json(raw, MAX_JSON)
                reason = "ok" if is_mock_identity(data) else "identity_mismatch"
    except TimeoutError:
        reason = "timeout"
    except OSError:
        reason = "unreachable"
    except (http.client.HTTPException, UnicodeError, ValueError, RecursionError):
        pass
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()
    if expired.is_set() or time.monotonic() >= deadline:
        reason = "timeout"
    elapsed_ms = min(60_000, max(0, round((time.monotonic() - started) * 1000)))
    return {
        "observed_at": int(time.time()),
        "ok": reason == "ok",
        "reason": reason,
        "elapsed_ms": elapsed_ms,
    }


def collect(ports):
    ports = validate_ports(ports)
    # Independent probes; one unavailable runtime cannot delay all others
    # serially by nine timeouts.
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(RUNTIMES)) as pool:
        pending = {runtime: pool.submit(probe, ports[runtime]) for runtime in RUNTIMES}
        samples = {runtime: pending[runtime].result() for runtime in RUNTIMES}
    return {"version": 1, "samples": samples}


def validate_snapshot(value):
    if (
        type(value) is not dict
        or set(value) != {"version", "samples"}
        or type(value["version"]) is not int
        or value["version"] != 1
        or type(value["samples"]) is not dict
        or set(value["samples"]) - set(RUNTIMES)
    ):
        raise ValueError("invalid snapshot")
    for sample in value["samples"].values():
        if (
            type(sample) is not dict
            or set(sample) != {"observed_at", "ok", "reason", "elapsed_ms"}
            or type(sample["observed_at"]) is not int
            or not 0 <= sample["observed_at"] <= 2**63 - 1
            or type(sample["elapsed_ms"]) is not int
            or not 0 <= sample["elapsed_ms"] <= 60_000
            or type(sample["ok"]) is not bool
            or type(sample["reason"]) is not str
            or sample["reason"] not in REASONS
            or sample["ok"] != (sample["reason"] == "ok")
        ):
            raise ValueError("invalid snapshot")
    return value["samples"]


def write_snapshot(path: Path, snapshot):
    validate_snapshot(snapshot)
    # Atomic replace in a trusted operator-controlled directory; mode 0600.
    name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=path.parent,
            prefix=".mock-health-",
            delete=False,
            encoding="utf-8",
        ) as stream:
            name = stream.name
            json.dump(snapshot, stream, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name is not None and os.path.exists(name):
            os.unlink(name)


def report(snapshot=None, now=None, snapshot_error=False):
    now = int(time.time()) if now is None else now
    if type(now) is not int or now < 0:
        raise ValueError("invalid clock")
    samples = {}
    if snapshot is not None:
        try:
            samples = validate_snapshot(snapshot)
        except ValueError:
            snapshot_error = True
    results = []
    for runtime in RUNTIMES:
        sample = samples.get(runtime)
        age = None
        observed_at = None
        elapsed_ms = None
        if sample is None:
            state, reason = (
                "no_data",
                "invalid_snapshot" if snapshot_error else "no_sample",
            )
        elif sample["observed_at"] > now:
            state, reason = "no_data", "clock_skew"
        else:
            observed_at = sample["observed_at"]
            age = now - observed_at
            if age >= STALE_SECONDS:
                state, reason = "stale", "sample_expired"
            else:
                state = "healthy" if sample["ok"] else "failed"
                reason = sample["reason"]
                elapsed_ms = sample["elapsed_ms"]
        results.append(
            {
                "runtime": runtime,
                "state": state,
                "reason": reason,
                "observed_at_unix_seconds": observed_at,
                "sample_age_seconds": age,
                "probe_duration_ms": elapsed_ms,
                "alert": state != "healthy",
            }
        )
    return {
        "scope": "local_mock_http_liveness_only",
        "provider_health": "unknown",
        "dependency_health": "unknown",
        "stale_after_seconds": STALE_SECONDS,
        "runtimes": results,
        "alert_count": sum(item["alert"] for item in results),
    }


def prometheus(value):
    lines = [
        "# HELP kra_mock_probe_state One-hot local mock HTTP liveness state; not provider or dependency readiness.",
        "# TYPE kra_mock_probe_state gauge",
    ]
    for item in value["runtimes"]:
        runtime = item["runtime"]
        for state in STATES:
            lines.append(
                f'kra_mock_probe_state{{runtime="{runtime}",state="{state}"}} {int(state == item["state"])}'
            )
    lines.extend(
        [
            "# HELP kra_mock_probe_alert Local observation alert, including missing or stale samples.",
            "# TYPE kra_mock_probe_alert gauge",
        ]
    )
    for item in value["runtimes"]:
        lines.append(
            f'kra_mock_probe_alert{{runtime="{item["runtime"]}"}} {int(item["alert"])}'
        )
    lines.extend(
        [
            "# HELP kra_mock_probe_sample_age_seconds Age of last accepted observation; -1 means unavailable.",
            "# TYPE kra_mock_probe_sample_age_seconds gauge",
        ]
    )
    for item in value["runtimes"]:
        age = item["sample_age_seconds"]
        lines.append(
            f'kra_mock_probe_sample_age_seconds{{runtime="{item["runtime"]}"}} {-1 if age is None else age}'
        )
    lines.extend(
        [
            "# HELP kra_mock_probe_observed_at_seconds Unix timestamp of last accepted local observation; -1 means unavailable.",
            "# TYPE kra_mock_probe_observed_at_seconds gauge",
        ]
    )
    for item in value["runtimes"]:
        observed_at = item["observed_at_unix_seconds"]
        lines.append(
            f'kra_mock_probe_observed_at_seconds{{runtime="{item["runtime"]}"}} {-1 if observed_at is None else observed_at}'
        )
    lines.extend(
        [
            "# HELP kra_mock_probe_duration_seconds Last fresh probe duration; -1 means unavailable.",
            "# TYPE kra_mock_probe_duration_seconds gauge",
        ]
    )
    for item in value["runtimes"]:
        duration = item["probe_duration_ms"]
        lines.append(
            f'kra_mock_probe_duration_seconds{{runtime="{item["runtime"]}"}} {-1 if duration is None else duration / 1000:.3f}'
        )
    return "\n".join(lines) + "\n"


class RedactedParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Invalid monitor arguments. See --help.\n")


def main(argv=None):
    parser = RedactedParser(description=__doc__)
    parser.add_argument("mode", choices=["collect", "report"])
    parser.add_argument(
        "--ports",
        type=Path,
        help="Trusted JSON file: exact nine runtime names to distinct loopback ports",
    )
    parser.add_argument(
        "--state", type=Path, required=True, help="Local redacted snapshot"
    )
    parser.add_argument("--format", choices=["json", "prometheus"], default="json")
    args = parser.parse_args(argv)
    if (args.mode == "collect") != (args.ports is not None):
        parser.error("invalid arguments")
    try:
        if args.mode == "collect":
            snapshot = collect(validate_ports(read_bounded(args.ports, MAX_JSON)))
            write_snapshot(args.state, snapshot)
            value = report(snapshot)
        else:
            try:
                snapshot = read_bounded(args.state, MAX_STATE)
            except FileNotFoundError:
                value = report()
            except (OSError, ValueError, RecursionError):
                value = report(snapshot_error=True)
            else:
                value = report(snapshot, snapshot_error=snapshot is None)
    except (OSError, ValueError, RecursionError, RuntimeError):
        print("Monitor configuration or collection failed.", file=sys.stderr)
        return 2
    print(
        json.dumps(value, separators=(",", ":"))
        if args.format == "json"
        else prometheus(value),
        end="\n" if args.format == "json" else "",
    )
    return int(value["alert_count"] != 0)


if __name__ == "__main__":
    sys.exit(main())
