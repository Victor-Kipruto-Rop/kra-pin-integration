#!/usr/bin/env python3
"""Shared integration harness: independent native drivers, one disposable PostgreSQL.

Pass --config a JSON object of runtime -> {"cwd": "...", "argv": [...]}; no
credentials in this file. The harness itself creates a temporary SCRAM cluster
and grants dispatch/finish ONLY to the child login. It never reads external DSNs.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import secrets
import select
import socket
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "database/migrations/001_fixture_control_plane.sql"
NAMES = {"python", "javascript", "typescript", "go", "java", "php", "ruby", "rust", "dotnet"}
WRITE, READ = "oscu:save-item", "oscu:branch-list"


def digest(value: str) -> str:
    return hashlib.sha256(("synthetic-phase3:" + value).encode("ascii")).hexdigest()


class Fixture:
    def __init__(self, directory: Path, binary: Path):
        self.dir, self.binary = directory, binary.resolve()
        for executable in ("initdb", "postgres", "pg_ctl", "psql", "createdb"):
            if not (self.binary / executable).is_file():
                raise RuntimeError("Required PostgreSQL fixture executable unavailable")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.password, self.dispatch_password = secrets.token_hex(32), secrets.token_hex(32)
        self.data = directory / "data"
        safe_names = {
            "PATH",
            "HOME",
            "USER",
            "LOGNAME",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "TMP",
            "TMPDIR",
            "TEMP",
            "LD_LIBRARY_PATH",
            "JAVA_HOME",
            "DOTNET_ROOT",
            "MAVEN_REPO",
            "BUNDLE_USER_HOME",
            "BUNDLE_PATH",
            "BUNDLE_FROZEN",
            "BUNDLE_GEMFILE",
            "GOCACHE",
            "GOTMPDIR",
            "CARGO_HOME",
            "RUSTUP_HOME",
        }
        self.safe_env = {k: v for k, v in os.environ.items() if k in safe_names}
        self.owner_env = {
            **self.safe_env,
            "PGHOST": "127.0.0.1",
            "PGPORT": str(self.port),
            "PGUSER": "fixture_owner",
            "PGPASSWORD": self.password,
            "PGDATABASE": "kra_phase3_fixture",
            "PGSSLMODE": "disable",
        }
        self.driver_env = {
            **self.safe_env,
            "KRA_PHASE3_FIXTURE": "1",
            "KRA_PHASE3_HOST": "127.0.0.1",
            "KRA_PHASE3_PORT": str(self.port),
            "KRA_PHASE3_DATABASE": "kra_phase3_fixture",
            "KRA_PHASE3_USER": "fixture_dispatch_login",
            "KRA_PHASE3_PASSWORD": self.dispatch_password,
        }
        self.running = False

    def _run(self, command, *, env=None, stdin=None):
        process = subprocess.run(
            command, env=env or self.safe_env, input=stdin, text=True, capture_output=True, timeout=45
        )
        if process.returncode:
            # Neither SQL statements nor command output are echoed; setup may contain credentials.
            raise RuntimeError(f"Isolated PostgreSQL fixture operation failed: {Path(command[0]).name}")
        return process.stdout.strip()

    def initialize(self):
        pwfile = self.dir / "pw"
        pwfile.write_text(self.password)
        pwfile.chmod(0o600)
        try:
            self._run(
                [
                    str(self.binary / "initdb"),
                    "-D",
                    str(self.data),
                    "-U",
                    "fixture_owner",
                    "-A",
                    "scram-sha-256",
                    "--pwfile",
                    str(pwfile),
                    "--no-locale",
                    "--encoding=UTF8",
                ]
            )
        finally:
            pwfile.unlink(missing_ok=True)
        self.start()
        self._run(
            [str(self.binary / "createdb"), "--maintenance-db=postgres", "kra_phase3_fixture"],
            env=self.owner_env,
        )
        self.sql(MIGRATION.read_text(encoding="utf-8"))
        self.sql(f"""
        CREATE ROLE fixture_dispatch_login LOGIN PASSWORD '{self.dispatch_password}'
          NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
        GRANT CONNECT ON DATABASE kra_phase3_fixture TO fixture_dispatch_login;
        GRANT USAGE ON SCHEMA kra_fixture TO fixture_dispatch_login;
        GRANT EXECUTE ON FUNCTION kra_fixture.dispatch(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,
          kra_fixture.digest,kra_fixture.digest,kra_fixture.digest) TO fixture_dispatch_login;
        GRANT EXECUTE ON FUNCTION kra_fixture.finish(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,text)
          TO fixture_dispatch_login;
        INSERT INTO kra_fixture.operation_catalog VALUES ('{WRITE}',true),('{READ}',false);
        """)

    def start(self):
        self._run(
            [
                str(self.binary / "pg_ctl"),
                "-D",
                str(self.data),
                "-l",
                str(self.dir / "postgres.log"),
                "-o",
                f"-c listen_addresses=127.0.0.1 -c unix_socket_directories='' -p {self.port}",
                "-w",
                "start",
            ]
        )
        self.running = True

    def stop(self):
        if self.running:
            self._run([str(self.binary / "pg_ctl"), "-D", str(self.data), "-m", "fast", "-w", "stop"])
            self.running = False

    def sql(self, sql: str):
        return self._run(
            [str(self.binary / "psql"), "-X", "-qAt", "-v", "ON_ERROR_STOP=1"],
            env=self.owner_env,
            stdin=sql,
        )

    def provision(self, name: str, tenant: str, op: str, *, quota: int = 100, consent: bool = True):
        actor, p, key, g = digest("owner"), digest("p:" + name), digest("key:" + name), digest("g:" + name)
        ctx, purpose = digest("context"), digest("purpose")
        self.sql(
            f"""
        SELECT kra_fixture.add_principal('{p}','{tenant}',{quota},'{actor}');
        SELECT kra_fixture.add_scope('{p}','{op}','{actor}');
        SELECT kra_fixture.issue_credential('{p}','{key}',now()+interval '1 hour','{actor}');
        SELECT kra_fixture.record_authority('{g}','{p}','{op}','{ctx}','{purpose}',
          '{digest("proof")}',now()+interval '1 hour','{actor}');
        """
            + (
                f"""
        SELECT kra_fixture.record_consent('{g}','{digest("consent")}',now()+interval '59 minutes','{actor}');
        """
                if consent
                else ""
            )
        )
        return key, g


class Adapter:
    def __init__(self, name: str, spec: dict, env: dict):
        if name not in NAMES or not isinstance(spec, dict) or set(spec) != {"cwd", "argv"}:
            raise ValueError("Invalid adapter configuration")
        self.name = name
        argv = spec["argv"]
        if not isinstance(argv, list) or not argv or not all(isinstance(s, str) for s in argv):
            raise ValueError("Adapter requires argv array")
        self.process = subprocess.Popen(
            argv,
            cwd=Path(spec["cwd"]).resolve(),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )

    def call(self, value):
        return self.raw(json.dumps(value, separators=(",", ":")))

    def raw(self, value):
        p = self.process
        if p.poll() is not None:
            raise RuntimeError(f"{self.name}: adapter exited")
        assert p.stdin and p.stdout
        p.stdin.write(value + "\n")
        p.stdin.flush()
        ready, _, _ = select.select([p.stdout], [], [], 30)
        if not ready:
            raise RuntimeError(f"{self.name}: adapter response timed out")
        line = p.stdout.readline()
        try:
            result = json.loads(line)
        except ValueError:
            raise RuntimeError(f"{self.name}: adapter did not return NDJSON") from None
        if not isinstance(result, dict):
            raise RuntimeError(f"{self.name}: non-object response")
        return result

    def crash(self):
        # Kill only this disposable CLI process to exercise committed pending recovery.
        self.process.kill()
        self.process.wait(timeout=5)
        if self.process.stdin:
            self.process.stdin.close()
        if self.process.stdout:
            self.process.stdout.close()

    def close(self):
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=7)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        if self.process.stdout:
            self.process.stdout.close()


def run(fixture: Fixture, specs: dict):
    checks = 0
    active: list[Adapter] = []

    def expect(driver, req, want):
        nonlocal checks
        result = driver.call(req)
        if result != want:
            # Do not echo potentially sensitive unexpected output.
            raise AssertionError(f"{driver.name}: unexpected response for {req.get('action')}")
        checks += 1

    def dispatch(key, *, operation=WRITE, idem=None, finger=None, ticket=None, context=None, purpose=None):
        return {
            "action": "dispatch",
            "credential": key,
            "operation": operation,
            "context": context or digest("context"),
            "purpose": purpose or digest("purpose"),
            "idem_key": idem,
            "fingerprint": finger,
            "ticket": ticket,
        }

    def finish(tenant, idem, ticket, state):
        return {
            "action": "finish",
            "tenant": tenant,
            "operation": WRITE,
            "idem_key": idem,
            "ticket": ticket,
            "state": state,
        }

    def decision(name, tenant=None):
        return {"decision": name, "tenant": tenant}

    def open_all():
        for name, spec in specs.items():
            active.append(Adapter(name, spec, fixture.driver_env))

    def close_all():
        for adapter in active:
            adapter.close()
        active.clear()

    tenant, foreign = digest("tenant"), digest("foreign")
    key, grant = fixture.provision("primary", tenant, WRITE, quota=1000)
    other, _ = fixture.provision("peer", tenant, WRITE, quota=1000)
    foreign_key, _ = fixture.provision("foreign", foreign, WRITE)
    no_consent, _ = fixture.provision("no-consent", tenant, WRITE, consent=False)
    reader, _ = fixture.provision("reader", tenant, READ, quota=3)
    common_idem, finger = digest("reservation"), digest("payload")
    tickets = [digest("ticket:" + name) for name in specs]
    try:
        open_all()
        for driver in active:
            # Explicit malformed and duplicate-key framing must fail before SQL.
            for malformed in (
                "{",
                '{"action":"dispatch","actio\\u006e":"finish"}',
                '{"action":"dispatch","action":"finish"}',
                "null",
                "[" + "0" * 8300 + "]",
            ):
                if driver.raw(malformed) != {"error": "invalid"}:
                    raise AssertionError(f"{driver.name}: malformed NDJSON accepted")
                checks += 1
            invalid = dispatch(key, operation="illegal")
            expect(driver, invalid, {"error": "invalid"})
            expect(driver, dispatch(key, operation=WRITE + "\n"), {"error": "invalid"})
            expect(driver, finish(tenant, common_idem, digest("ticket"), "pending"), {"error": "invalid"})
            expect(driver, {**dispatch(key), "unexpected": True}, {"error": "invalid"})
            expect(driver, {**dispatch(key), "credential": "bad"}, {"error": "invalid"})
            expect(driver, dispatch(key, idem=digest("mixed-triad")), {"error": "invalid"})
            invalid_key_frame = json.dumps(dispatch(digest("invalid-key")), separators=(",", ":"))
            exact_frame = invalid_key_frame + " " * (8192 - len(invalid_key_frame))
            if driver.raw(exact_frame) != decision("unauthenticated"):
                raise AssertionError(f"{driver.name}: exact frame rejected")
            if driver.raw(exact_frame + " ") != {"error": "invalid"}:
                raise AssertionError(f"{driver.name}: oversized valid frame accepted")
            checks += 2
            expect(driver, dispatch(digest("invalid-key")), decision("unauthenticated"))
            # Guard a fresh CLI process with malicious ambient PostgreSQL defaults and
            # incomplete framing. Never probe the supplied ambient host.
            spec = specs[driver.name]
            for frame, env in (
                (invalid_key_frame + "\n", {**fixture.driver_env, "PGHOST": "untrusted.invalid"}),
                (invalid_key_frame, fixture.driver_env),
            ):
                result = subprocess.run(
                    spec["argv"],
                    cwd=Path(spec["cwd"]).resolve(),
                    env=env,
                    input=frame,
                    text=True,
                    capture_output=True,
                    timeout=30,
                )
                if result.stdout.strip() != '{"error":"invalid"}':
                    # Whitespace in JSON encoders is immaterial, but exactly one result is mandatory.
                    try:
                        valid = json.loads(result.stdout) == {"error": "invalid"}
                    except ValueError:
                        valid = False
                    if not valid:
                        raise AssertionError(f"{driver.name}: environment or EOF guard failed")
                checks += 1
            expect(driver, dispatch(key, context=digest("different-context")), decision("denied"))
            expect(driver, dispatch(key, purpose=digest("different-purpose")), decision("denied"))
            expect(driver, dispatch(no_consent), decision("denied"))
            expect(driver, dispatch(key), decision("invalid-idempotency"))
            # Every driver wins its own reservation then records its own outcome.
            idem, ticket = digest("owned:" + driver.name), digest("own-ticket:" + driver.name)
            req = dispatch(key, idem=idem, finger=finger, ticket=ticket)
            expect(driver, req, decision("reserved", tenant))
            expect(driver, finish(tenant, idem, digest("wrong-ticket"), "completed"), {"finished": False})
            expect(driver, finish(tenant, idem, ticket, "completed"), {"finished": True})
            expect(driver, req, decision("completed", tenant))
            expect(driver, {**req, "fingerprint": digest("different-payload")}, decision("conflict", tenant))
            expect(driver, finish(tenant, idem, ticket, "unknown"), {"finished": False})
        # All native runtimes compete for one reservation with two distinct
        # credentials/principals in the same tenant. Exactly one may dispatch.
        requests = [
            dispatch(key if i % 2 else other, idem=common_idem, finger=finger, ticket=tickets[i])
            for i in range(len(active))
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(active)) as pool:
            outcomes = list(pool.map(lambda pair: pair[0].call(pair[1]), zip(active, requests, strict=True)))
        if (
            outcomes.count(decision("reserved", tenant)) != 1
            or outcomes.count(decision("pending", tenant)) != len(active) - 1
        ):
            raise AssertionError("Cross-runtime atomic reservation failed")
        checks += len(active)
        winner = outcomes.index(decision("reserved", tenant))
        expect(active[winner], finish(tenant, common_idem, tickets[winner], "unknown"), {"finished": True})
        for driver in active:
            expect(
                driver,
                dispatch(key, idem=common_idem, finger=finger, ticket=digest("retry")),
                decision("unknown", tenant),
            )
        expect(
            active[0],
            dispatch(foreign_key, idem=common_idem, finger=finger, ticket=digest("foreign-ticket")),
            decision("reserved", foreign),
        )
        for driver in active:
            expect(driver, finish(tenant, common_idem, tickets[winner], "completed"), {"finished": False})

        # Crash after a committed reservation, before and after a synthetic
        # effect marker. The harness is deliberately not an upstream transport.
        # No driver may dispatch a second effect, even with a new ticket.
        effect_markers = []
        for after_effect in (False, True):
            crash_idem = digest("crash-after-effect" if after_effect else "crash-before-effect")
            crash_ticket = digest("crash-ticket:" + str(after_effect))
            req = dispatch(key, idem=crash_idem, finger=finger, ticket=crash_ticket)
            expect(active[0], req, decision("reserved", tenant))
            if after_effect:
                effect_markers.append(crash_idem)
            marker_count = len(effect_markers)
            name = active[0].name
            active[0].crash()
            active[0] = Adapter(name, specs[name], fixture.driver_env)
            for driver in active:
                expect(
                    driver,
                    dispatch(other, idem=crash_idem, finger=finger, ticket=digest("new-ticket")),
                    decision("pending", tenant),
                )
            # Dispatcher lacks the review function grant; the controlled owner
            # simulates a separately authorized, confirmed-abandoned reviewer.
            recovery_sql = (
                f"SELECT kra_fixture.abandon_pending('{tenant}','{WRITE}','{crash_idem}',"
                f"true,'{digest('reviewer')}','{digest('worker-stopped')}');"
            )
            denied = subprocess.run(
                [str(fixture.binary / "psql"), "-X", "-qAt", "-v", "ON_ERROR_STOP=1"],
                env={
                    **fixture.owner_env,
                    "PGUSER": "fixture_dispatch_login",
                    "PGPASSWORD": fixture.dispatch_password,
                },
                input=recovery_sql,
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert denied.returncode != 0 and "permission denied" in denied.stderr
            assert fixture.sql(recovery_sql) == "t"
            assert fixture.sql(recovery_sql) == "f"
            checks += 3
            for driver in active:
                expect(driver, req, decision("unknown", tenant))
            expect(active[0], finish(tenant, crash_idem, crash_ticket, "completed"), {"finished": False})
            applied = "true" if after_effect else "false"
            assert (
                fixture.sql(
                    f"SELECT kra_fixture.reconcile('{tenant}','{WRITE}','{crash_idem}',{applied},"
                    f"'{digest('reviewer')}','{digest('fixture-outcome-proof')}')"
                )
                == "t"
            )
            checks += 1
            for driver in active:
                expect(
                    driver,
                    req,
                    decision("reconciled-applied" if after_effect else "reconciled-not-applied", tenant),
                )
            assert len(effect_markers) == marker_count
            checks += 1
        assert len(effect_markers) == 1
        assert (
            fixture.sql("SELECT count(*) FROM kra_fixture.audit WHERE event='reservation.abandoned-pending'")
            == "2"
        )
        checks += 2

        # Persistent quota is shared by independent native runtime clients.
        for i in range(5):
            expect(
                active[i % len(active)],
                dispatch(reader, operation=READ),
                decision("authorized", tenant) if i < 3 else decision("rate-limited"),
            )

        # While database is unavailable, the adapter must deny dispatch.
        fixture.stop()
        for driver in active:
            expect(driver, dispatch(key), {"error": "unavailable"})
        close_all()
        fixture.start()
        open_all()
        for driver in active:
            expect(
                driver,
                dispatch(key, idem=common_idem, finger=finger, ticket=digest("after-restart")),
                decision("unknown", tenant),
            )
        replacement = digest("replacement")
        fixture.sql(
            f"SELECT kra_fixture.rotate_credential('{key}','{replacement}',"
            f"now()+interval '1 hour','{digest('owner')}')"
        )
        for driver in active:
            expect(driver, dispatch(key), decision("unauthenticated"))
            expect(
                driver,
                dispatch(replacement, idem=common_idem, finger=finger, ticket=digest("new-key-ticket")),
                decision("unknown", tenant),
            )
        fixture.sql(
            f"SELECT kra_fixture.reconcile('{tenant}','{WRITE}','{common_idem}',false,"
            f"'{digest('reviewer')}','{digest('evidence')}')"
        )
        for driver in active:
            expect(
                driver,
                dispatch(replacement, idem=common_idem, finger=finger, ticket=digest("reconcile")),
                decision("reconciled-not-applied", tenant),
            )
        fixture.sql(f"SELECT kra_fixture.revoke_consent('{grant}','{digest('owner')}')")
        for driver in active:
            expect(driver, dispatch(replacement), decision("denied"))
        # Dispatch login cannot independently reconcile or bypass the functions.
        denied = subprocess.run(
            [str(fixture.binary / "psql"), "-X", "-qAt", "-v", "ON_ERROR_STOP=1"],
            env={
                **fixture.owner_env,
                "PGUSER": "fixture_dispatch_login",
                "PGPASSWORD": fixture.dispatch_password,
            },
            input="SELECT count(*) FROM kra_fixture.credential;",
            text=True,
            capture_output=True,
            timeout=10,
        )
        assert denied.returncode != 0 and "permission denied" in denied.stderr
        checks += 1
        return checks
    finally:
        close_all()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--work-dir", type=Path, default=None)
    args = parser.parse_args()
    specs = json.loads(args.config.read_text(encoding="utf-8"))
    if not isinstance(specs, dict) or not specs or not set(specs) <= NAMES:
        parser.error("Config must map supported runtime names to cwd/argv")
    with tempfile.TemporaryDirectory(prefix="kra-phase3-", dir=args.work_dir) as path:
        fixture = Fixture(Path(path), args.pg_bin)
        try:
            fixture.initialize()
            checks = run(fixture, specs)
            print(
                f"PASS: {len(specs)} native runtime(s), {checks} real PostgreSQL assertions; "
                "zero provider calls."
            )
        finally:
            fixture.stop()


if __name__ == "__main__":
    main()
