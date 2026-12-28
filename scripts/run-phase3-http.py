#!/usr/bin/env python3
"""Protected HTTP -> native PostgreSQL -> separate loopback synthetic effect acceptance."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import hmac
import http.client
import importlib.util
import json
import os
import secrets
import signal
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("state_contract", ROOT / "scripts/run-phase3-contract.py")
assert spec and spec.loader
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
READ, WRITE = "pin-checker-by-pin", "nil-return-filing"
PREFIX = "/v1/kra/"
FIELDS = ("subject", "branch", "device", "purpose", "value")
BASE = dict(
    zip(
        FIELDS,
        ("fixture-taxpayer", "fixture-branch", "fixture-device", "fixture-purpose", "fixture-value"),
        strict=True,
    )
)


def hash_value(secret: bytes, domain: str, *parts: str) -> str:
    return hmac.new(
        secret, "\0".join(("kra-http-fixture-v1", domain, *parts)).encode(), hashlib.sha256
    ).hexdigest()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class EffectSink:
    """Independent local system; records only kinds and count, never taxpayer or credential data."""

    def __init__(self):
        self.token = secrets.token_hex(32)
        self.events: list[str] = []
        self.attempts = 0
        self.reject = False
        self.pause_mode: str | None = None
        self.arrived = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        instance = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                return

            def do_POST(self):
                code = 400
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if (
                        self.path != "/effect"
                        or not 0 < size <= 128
                        or not hmac.compare_digest(
                            self.headers.get("Authorization", ""), "Bearer " + instance.token
                        )
                    ):
                        raise ValueError
                    value = json.loads(self.rfile.read(size))
                    if (
                        not isinstance(value, dict)
                        or set(value) != {"kind"}
                        or value["kind"] not in {"read", "write"}
                    ):
                        raise ValueError
                    pause = None
                    with instance.lock:
                        instance.attempts += 1
                        if value["kind"] == "write" and instance.pause_mode:
                            pause = instance.pause_mode
                            instance.pause_mode = None
                            if pause == "after":
                                instance.events.append("write")
                                code = 204
                            else:
                                code = 503
                            instance.arrived.set()
                        elif instance.reject:
                            code = 503
                        else:
                            instance.events.append(value["kind"])
                            code = 204
                    if pause:
                        instance.release.wait(timeout=12)
                except (ValueError, TypeError):
                    code = 400
                try:
                    self.send_response(code)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    # Expected when the test runner kills the caller after a confirmed effect.
                    return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    @property
    def port(self):
        return self.server.server_address[1]

    def count(self, kind=None):
        with self.lock:
            return len(self.events) if kind is None else self.events.count(kind)


class HTTPAdapter:
    def __init__(self, name, spec, env):
        self.name = name
        self.port = free_port()
        self.proc = subprocess.Popen(
            spec["argv"],
            cwd=Path(spec["cwd"]).resolve(),
            env={**env, "KRA_PHASE3_HTTP_PORT": str(self.port)},
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def wait(self):
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"{self.name}: fixture HTTP process exited before readiness")
            try:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=0.5)
                try:
                    conn.request("GET", "/phase3-readiness-probe")
                    resp = conn.getresponse()
                    resp.read(4096)
                    return
                finally:
                    conn.close()
            except (OSError, http.client.HTTPException):
                time.sleep(0.05)
        raise RuntimeError(f"{self.name}: fixture HTTP startup timed out")

    def crash(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(timeout=5)

    def close(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=5)

    def call(self, service, key, body, idem=None, *, raw=None, duplicate_key=False, duplicate_idem=False):
        content = raw if raw is not None else json.dumps(body, separators=(",", ":")).encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.putrequest("POST", PREFIX + service)
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(content)))
            if key is not None:
                conn.putheader("X-API-Key", key)
                if duplicate_key:
                    conn.putheader("X-API-Key", key)
            if idem is not None:
                conn.putheader("Idempotency-Key", idem)
                if duplicate_idem:
                    conn.putheader("Idempotency-Key", idem)
            conn.endheaders(content)
            response = conn.getresponse()
            data = response.read(8193)
            if len(data) > 8192:
                raise AssertionError(f"{self.name}: oversized output")
            try:
                result = json.loads(data)
            except ValueError:
                raise AssertionError(
                    f"{self.name}: non-JSON HTTP response, status {response.status}"
                ) from None
            headers = (
                response.getheader("Cache-Control"),
                response.getheader("X-Content-Type-Options"),
                response.getheader("Retry-After"),
            )
            return response.status, result, headers
        finally:
            conn.close()


def provision(db, secret, name, tenant, service, *, quota=1000, consent=True):
    actor = native.digest("http-owner")
    principal = native.digest("http-principal-" + name)
    authority = native.digest("http-authority-" + name)
    key = "fixture-key-" + secrets.token_hex(32)
    cred = hash_value(secret, "credential", key)
    context = hash_value(secret, "context", BASE["subject"], BASE["branch"], BASE["device"])
    purpose = hash_value(secret, "purpose", BASE["purpose"])
    op = "kra:" + service
    db.sql(
        f"""
    SELECT kra_fixture.add_principal('{principal}','{tenant}',{quota},'{actor}');
    SELECT kra_fixture.add_scope('{principal}','{op}','{actor}');
    SELECT kra_fixture.issue_credential('{principal}','{cred}',now()+interval '1 hour','{actor}');
    SELECT kra_fixture.record_authority('{authority}','{principal}','{op}','{context}','{purpose}',
      '{native.digest("fixture-proof")}',now()+interval '1 hour','{actor}');
    """
        + (
            f"""
    SELECT kra_fixture.record_consent('{authority}','{native.digest("fixture-consent")}',
      now()+interval '59 minutes','{actor}');
    """
            if consent
            else ""
        )
    )
    return key, cred, authority


def run(db, specs, sink):
    secret = secrets.token_bytes(32)
    env = {
        **db.driver_env,
        "KRA_PHASE3_HTTP": "1",
        "KRA_PHASE3_HMAC_KEY": secret.hex(),
        "KRA_PHASE3_EFFECT_PORT": str(sink.port),
        "KRA_PHASE3_EFFECT_TOKEN": sink.token,
    }
    tenant, foreign = native.digest("http-tenant"), native.digest("http-foreign")
    db.sql(f"INSERT INTO kra_fixture.operation_catalog VALUES ('kra:{READ}',false),('kra:{WRITE}',true)")
    primary, credential, grant = provision(db, secret, "primary", tenant, WRITE)
    peer, _, _ = provision(db, secret, "peer", tenant, WRITE)
    foreign_key, _, _ = provision(db, secret, "foreign", foreign, WRITE)
    reader, _, _ = provision(db, secret, "reader", tenant, READ, quota=3)
    no_consent, _, _ = provision(db, secret, "no-consent", tenant, WRITE, consent=False)
    wrong_key = "fixture-key-" + secrets.token_hex(32)
    active = []
    checks = 0

    def body(**changes):
        return {"consent": True, "payload": {**BASE, **changes}}

    def expect(driver, service, key, data, idem, code, response, **kwargs):
        nonlocal checks
        status, result, headers = driver.call(service, key, data, idem, **kwargs)
        if status != code or result != response:
            # No response or inputs leaked even on a mismatch.
            observed = result.get("error") or result.get("status") if isinstance(result, dict) else None
            safe = (
                observed
                if observed
                in {
                    "invalid",
                    "unauthenticated",
                    "denied",
                    "not_found",
                    "rate_limited",
                    "conflict",
                    "outcome_unresolved",
                    "outcome_unknown",
                    "unavailable",
                    "fixture_completed",
                    "fixture_replayed",
                    "fixture_read",
                }
                else "other"
            )
            raise AssertionError(f"{driver.name}: expected HTTP {code} {response}, got {status} {safe}")
        if headers[0] != "no-store" or headers[1] != "nosniff" or (code == 429 and headers[2] != "60"):
            raise AssertionError(f"{driver.name}: response security headers missing on {code}")
        checks += 1

    def e(reason):
        return {"error": reason}

    def success(state):
        return {"status": state, "mock": True}

    try:
        for name, cfg in specs.items():
            active.append(HTTPAdapter(name, cfg, env))
        for driver in active:
            driver.wait()
        for driver in active:
            idem = "fixture-idem-" + driver.name + "-0001"
            before = sink.count()
            expect(driver, WRITE, None, body(), idem, 401, e("unauthenticated"))
            expect(driver, WRITE, "not-a-fixture-key", body(), idem, 401, e("unauthenticated"))
            expect(driver, WRITE, primary, body(), idem, 401, e("unauthenticated"), duplicate_key=True)
            expect(driver, WRITE, wrong_key, body(), idem, 401, e("unauthenticated"))
            expect(driver, WRITE, primary, body(subject="fixture-other"), idem, 403, e("denied"))
            expect(driver, WRITE, primary, body(branch="fixture-other-branch"), idem, 403, e("denied"))
            expect(driver, WRITE, primary, body(device="fixture-other-device"), idem, 403, e("denied"))
            expect(driver, WRITE, primary, body(purpose="fixture-other-purpose"), idem, 403, e("denied"))
            expect(driver, WRITE, no_consent, body(), idem, 403, e("denied"))
            expect(driver, WRITE, primary, {"consent": False, "payload": BASE}, idem, 400, e("invalid"))
            expect(driver, WRITE, primary, {"payload": BASE}, idem, 400, e("invalid"))
            expect(driver, WRITE, primary, body(value="not-synthetic"), idem, 422, e("invalid"))
            expect(
                driver,
                WRITE,
                primary,
                body(),
                idem,
                422,
                e("invalid"),
                raw=b'{"consent":true,"consent":true,"payload":{}}',
            )
            raw = json.dumps(body(), separators=(",", ":")).encode()
            expect(
                driver, WRITE, primary, body(), idem, 422, e("invalid"), raw=raw + b" " * (8193 - len(raw))
            )
            expect(driver, WRITE, primary, body(), None, 400, e("invalid"))
            expect(driver, WRITE, primary, body(), "short", 400, e("invalid"))
            expect(driver, WRITE, primary, body(), idem, 400, e("invalid"), duplicate_idem=True)
            expect(driver, "no-such-service", primary, body(), idem, 404, e("not_found"))
            assert sink.count() == before
            checks += 1
            expect(driver, WRITE, primary, body(), idem, 200, success("fixture_completed"))
            expect(driver, WRITE, primary, body(), idem, 200, success("fixture_replayed"))
            expect(driver, WRITE, primary, body(value="fixture-different"), idem, 409, e("conflict"))
            assert sink.count() == before + 1
            checks += 1
            uncertain = idem + "-uncertain"
            expect(
                driver, WRITE, primary, body(value="fixture-uncertain"), uncertain, 502, e("outcome_unknown")
            )
            expect(
                driver,
                WRITE,
                primary,
                body(value="fixture-uncertain"),
                uncertain,
                409,
                e("outcome_unresolved"),
            )
            assert sink.count() == before + 2
            checks += 1
        # All nine public-framework fixture handlers compete on a shared tenant-scoped
        # mutation reservation; no two effects even if multiple responses are successful replays.
        race = "fixture-cross-runtime-idem-0001"
        before = sink.count("write")

        def call(pair):
            i, driver = pair
            return driver.call(WRITE, primary if i % 2 else peer, body(), race)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(active)) as pool:
            responses = list(pool.map(call, enumerate(active)))
        assert sum(r[0] == 200 and r[1] == success("fixture_completed") for r in responses) == 1
        for status, result, headers in responses:
            assert (status, result) in (
                (200, success("fixture_completed")),
                (200, success("fixture_replayed")),
                (409, e("outcome_unresolved")),
            )
            assert headers[:2] == ("no-store", "nosniff")
        assert sink.count("write") == before + 1
        checks += len(active) + 2
        for driver in active:
            expect(driver, WRITE, peer, body(), race, 200, success("fixture_replayed"))
        expect(active[0], WRITE, foreign_key, body(), race, 200, success("fixture_completed"))
        assert sink.count("write") == before + 2
        checks += 1
        # Rate allowance shared over the read key across all runtime processes.
        reads = sink.count("read")
        for i in range(5):
            expect(
                active[i % len(active)],
                READ,
                reader,
                body(),
                None,
                200 if i < 3 else 429,
                success("fixture_read") if i < 3 else e("rate_limited"),
            )
        assert sink.count("read") == reads + 3
        checks += 1
        # Separate synthetic effect sink failure is unknown, not retried.
        failure = "fixture-transport-failure-0001"
        before, tries = sink.count(), sink.attempts
        sink.reject = True
        expect(active[0], WRITE, primary, body(), failure, 502, e("outcome_unknown"))
        sink.reject = False
        for driver in active:
            expect(driver, WRITE, primary, body(), failure, 409, e("outcome_unresolved"))
        assert sink.count() == before and sink.attempts == tries + 1
        checks += 1
        db.stop()
        for driver in active:
            expect(driver, WRITE, primary, body(), race, 503, e("unavailable"))
        assert sink.count() == before
        checks += 1
        db.start()
        for driver in active:
            expect(driver, WRITE, primary, body(), failure, 409, e("outcome_unresolved"))
        # Independently interrupt every actual HTTP runtime after a confirmed
        # reservation and recorded mock effect, before its response/finalization.
        # A separate first case discards the paused effect before recording it.
        for crash_number, (idx, mode) in enumerate(
            [(0, "before")] + [(i, "after") for i in range(len(active))]
        ):
            victim = active[idx]
            idem = f"fixture-http-crash-{victim.name}-{mode}-{crash_number:04d}"
            hashed_idem = hash_value(secret, "idem", idem)
            count_before = sink.count("write")
            sink.arrived.clear()
            sink.release.clear()
            with sink.lock:
                sink.pause_mode = mode
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(victim.call, WRITE, primary, body(), idem)
                try:
                    if not sink.arrived.wait(timeout=15):
                        raise AssertionError(f"{victim.name}: crash probe never reached synthetic sink")
                    victim.crash()
                finally:
                    sink.release.set()
                try:
                    request.result(timeout=8)
                except (OSError, http.client.HTTPException):
                    pass
                else:
                    raise AssertionError(f"{victim.name}: interrupted request returned a result")
            # Confirm pending, and no new reservations or effect calls.
            query = f"tenant='{tenant}' AND operation='kra:{WRITE}' AND idem_key='{hashed_idem}'"
            assert db.sql(f"SELECT state FROM kra_fixture.reservation WHERE {query}") == "pending"
            checks += 1
            active[idx] = HTTPAdapter(victim.name, specs[victim.name], env)
            active[idx].wait()
            observer = active[(idx + 1) % len(active)]
            expect(observer, WRITE, peer, body(), idem, 409, e("outcome_unresolved"))
            assert sink.count("write") == count_before + (mode == "after")
            checks += 1
            actor, evidence = native.digest("http-reviewer"), native.digest("fixture-stopped-proof")
            assert (
                db.sql(
                    f"SELECT kra_fixture.abandon_pending('{tenant}','kra:{WRITE}','{hashed_idem}',"
                    f"true,'{actor}','{evidence}')"
                )
                == "t"
            )
            expect(active[idx], WRITE, primary, body(), idem, 409, e("outcome_unresolved"))
            applied = "true" if mode == "after" else "false"
            assert (
                db.sql(
                    f"SELECT kra_fixture.reconcile('{tenant}','kra:{WRITE}','{hashed_idem}',"
                    f"{applied},'{actor}','{native.digest('synthetic-outcome-proof')}')"
                )
                == "t"
            )
            expect(
                observer,
                WRITE,
                peer,
                body(),
                idem,
                200 if mode == "after" else 409,
                success("fixture_replayed") if mode == "after" else e("outcome_unresolved"),
            )
            assert sink.count("write") == count_before + (mode == "after")
            checks += 3
        assert (
            int(db.sql("SELECT count(*) FROM kra_fixture.audit WHERE event='reservation.abandoned-pending'"))
            == len(active) + 1
        )
        checks += 1
        before = sink.count()

        new_key = "fixture-key-" + secrets.token_hex(32)
        new_digest = hash_value(secret, "credential", new_key)
        db.sql(
            f"SELECT kra_fixture.rotate_credential('{credential}','{new_digest}',"
            f"now()+interval '1 hour','{native.digest('owner')}')"
        )
        for driver in active:
            expect(driver, WRITE, primary, body(), race, 401, e("unauthenticated"))
            expect(driver, WRITE, new_key, body(), race, 200, success("fixture_replayed"))
        db.sql(f"SELECT kra_fixture.revoke_consent('{grant}','{native.digest('owner')}')")
        for driver in active:
            expect(driver, WRITE, new_key, body(), race, 403, e("denied"))
        assert sink.count() == before
        checks += 1
        # No raw API key, fixture subject, or idempotency key is stored.
        row = db.sql("SELECT count(*) FROM kra_fixture.credential WHERE id !~ '^[a-f0-9]{64}$'")
        assert row == "0"
        checks += 1
        return checks
    finally:
        for driver in active:
            driver.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path)
    args = parser.parse_args()
    specs = json.loads(args.config.read_text())
    if not isinstance(specs, dict) or not specs or not set(specs) <= native.NAMES:
        parser.error("Config must map supported runtime names to cwd/argv")
    with tempfile.TemporaryDirectory(prefix="kra-phase3-http-", dir=args.work_dir) as path:
        db = native.Fixture(Path(path), args.pg_bin)
        sink = EffectSink()
        try:
            db.initialize()
            sink.start()
            checks = run(db, specs, sink)
            print(
                f"PASS: {len(specs)} actual HTTP runtime(s), {checks} HTTP/DB/effect assertions; "
                "zero provider calls."
            )
        finally:
            db.stop()
            if sink.thread.is_alive():
                sink.close()


if __name__ == "__main__":
    main()
