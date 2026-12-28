#!/usr/bin/env python3
"""Bounded, isolated, nine-runtime HTTP acceptance; never contacts KRA.

No target URL or real credentials are accepted. Uses the Phase 3 fixture
launchers, a new local PostgreSQL cluster and independent synthetic sink.
Latency is local fixture latency, not provider capacity or production SLA.
"""

from __future__ import annotations

import argparse
import concurrent.futures
from collections import Counter
import importlib.util
import json
import math
from pathlib import Path
import platform
import secrets
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "phase3_http_fixture", ROOT / "scripts/run-phase3-http.py"
)
assert spec and spec.loader
http = importlib.util.module_from_spec(spec)
spec.loader.exec_module(http)
native = http.native
READ, WRITE = http.READ, http.WRITE


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def ok(status):
    return {"status": status, "mock": True}


def err(reason):
    return {"error": reason}


def quantile(samples, pct):
    ordered = sorted(samples)
    return round(ordered[max(0, math.ceil(len(ordered) * pct) - 1)], 3)


def run(db, specs, sink):
    secret = secrets.token_bytes(32)
    env = {
        **db.driver_env,
        "KRA_PHASE3_HTTP": "1",
        "KRA_PHASE3_HMAC_KEY": secret.hex(),
        "KRA_PHASE3_EFFECT_PORT": str(sink.port),
        "KRA_PHASE3_EFFECT_TOKEN": sink.token,
    }
    db.sql(
        f"INSERT INTO kra_fixture.operation_catalog VALUES ('kra:{READ}',false),('kra:{WRITE}',true)"
    )
    tenant, other = native.digest("phase5-tenant"), native.digest("phase5-other-tenant")
    readers = [
        http.provision(db, secret, f"p5-read-{i}", tenant, READ)[0] for i in range(9)
    ]
    writers = [
        http.provision(db, secret, f"p5-write-{i}", tenant, WRITE)[0] for i in range(9)
    ]
    outsiders = [
        http.provision(db, secret, f"p5-other-{i}", other, WRITE)[0] for i in range(9)
    ]
    limited = http.provision(db, secret, "p5-quota", tenant, READ, quota=9)[0]
    expired_credential, credential, _ = http.provision(
        db, secret, "p5-expired-key", tenant, READ
    )
    expired_authority, _, grant = http.provision(
        db, secret, "p5-expired-grant", tenant, READ
    )
    expired_consent, _, consent = http.provision(
        db, secret, "p5-expired-consent", tenant, READ
    )
    # Age only dedicated, synthetic records. No host clock changes or external database.
    db.sql(
        f"UPDATE kra_fixture.credential SET expires_at=now()-interval '1 second' WHERE id='{credential}';"
        f"UPDATE kra_fixture.authority SET expires_at=now()-interval '1 second' WHERE id='{grant}';"
        f"UPDATE kra_fixture.consent SET expires_at=now()-interval '1 second' WHERE authority='{consent}'"
    )
    active = []
    stages = []
    total = 0
    by_runtime = Counter()

    def body(value="fixture-value"):
        return {"consent": True, "payload": {**http.BASE, "value": value}}

    def batch(label, workers, commands, expected, counts, delta, kind):
        """Every command binds an individual runtime, fixed local service and synthetic context."""
        nonlocal total
        before = sink.count(kind)
        attempts_before = sink.attempts
        started = time.monotonic()

        def request(command):
            driver, service, key, data, idem = command
            mark = time.perf_counter()
            status, response, headers = driver.call(service, key, data, idem)
            elapsed = (time.perf_counter() - mark) * 1000
            check(
                headers[:2] == ("no-store", "nosniff"), f"{label}: missing safe headers"
            )
            if status == 429:
                check(headers[2] == "60", f"{label}: missing retry-after")
            check(
                (status, response) in expected,
                f"{label}: unexpected response status {status}",
            )
            return driver.name, status, response, elapsed

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(request, commands))
        duration = time.monotonic() - started
        # The quota uses a rolling 60s window. No run crossing it may claim exact quota parity.
        check(duration < 50, f"{label}: stage exceeded 50s acceptance watchdog")
        got = Counter(r[2].get("status", r[2].get("error")) for r in results)
        check(
            all(got[name] == n for name, n in counts.items()),
            f"{label}: incorrect outcome counts",
        )
        check(sink.count(kind) - before == delta, f"{label}: effect count mismatch")
        check(
            sink.attempts - attempts_before == delta, f"{label}: extra upstream attempt"
        )
        by_runtime.update(r[0] for r in results)
        total += len(results)
        stages.append(
            {
                "stage": label,
                "workers": workers,
                "requests": len(results),
                "outcomes": dict(sorted(got.items())),
                "effect_count": delta,
                "duration_seconds": round(duration, 3),
                "requests_per_second": round(len(results) / max(duration, 0.000001), 2),
                "p50_ms": quantile([r[3] for r in results], 0.50),
                "p95_ms": quantile([r[3] for r in results], 0.95),
                "max_ms": round(max(r[3] for r in results), 3),
            }
        )
        print(
            f"PASS {label}: {len(results)} calls, {delta} confirmed synthetic effects, p95={stages[-1]['p95_ms']}ms",
            flush=True,
        )

    def read_cmds(n, key=None):
        return [
            (active[i % 9], READ, key or readers[i % 9], body(), None) for i in range(n)
        ]

    try:
        for name, cfg in specs.items():
            active.append(http.HTTPAdapter(name, cfg, env))
        for driver in active:
            driver.wait()
        check(len(active) == 9, "exact nine fixture processes required")
        # Warm-up is explicit, no unrecorded real traffic, and each runtime participates.
        reads = [(200, ok("fixture_read"))]
        batch("warmup", 1, read_cmds(9), reads, {"fixture_read": 9}, 9, "read")
        for workers in (1, 4, 8, 16):
            batch(
                f"read-concurrency-{workers}",
                workers,
                read_cmds(36),
                reads,
                {"fixture_read": 36},
                36,
                "read",
            )
        # Unique mutation keys across all runtimes/authorized principals, one commit per effect.
        unique = [
            (
                active[i % 9],
                WRITE,
                writers[i % 9],
                body(f"fixture-value-{i}"),
                f"fixture-p5-unique-{i:04}",
            )
            for i in range(36)
        ]
        completed = [(200, ok("fixture_completed"))]
        batch(
            "unique-writes",
            12,
            unique,
            completed,
            {"fixture_completed": 36},
            36,
            "write",
        )
        # Three concurrent requests per runtime for the same effect; independent tenants
        # must be permitted one effect each even when the literal idempotency key is shared.
        race = "fixture-p5-shared-race-0001"
        common = [
            (
                active[i % 9],
                WRITE,
                writers[i % 9] if i < 27 else outsiders[i % 9],
                body(),
                race,
            )
            for i in range(54)
        ]
        batch(
            "two-tenant-idempotency-race",
            16,
            common,
            [
                (200, ok("fixture_completed")),
                (200, ok("fixture_replayed")),
                (409, err("outcome_unresolved")),
            ],
            {"fixture_completed": 2},
            2,
            "write",
        )
        # After all workers complete, every replay returns exactly the committed response.
        batch(
            "cross-runtime-replay",
            9,
            common[:9] + common[27:36],
            [(200, ok("fixture_replayed"))],
            {"fixture_replayed": 18},
            0,
            "write",
        )
        # Conflict is distinct from unknown and cannot create another effect.
        conflicts = [
            (active[i], WRITE, writers[i], body("fixture-changed"), race)
            for i in range(9)
        ]
        batch(
            "payload-conflict",
            9,
            conflicts,
            [(409, err("conflict"))],
            {"conflict": 9},
            0,
            "write",
        )
        batch(
            "distributed-quota",
            16,
            read_cmds(27, limited),
            [(200, ok("fixture_read")), (429, err("rate_limited"))],
            {"fixture_read": 9, "rate_limited": 18},
            9,
            "read",
        )
        for label, key, code, state in (
            ("expired-credential", expired_credential, 401, "unauthenticated"),
            ("expired-authority", expired_authority, 403, "denied"),
            ("expired-consent", expired_consent, 403, "denied"),
        ):
            batch(
                label, 9, read_cmds(9, key), [(code, err(state))], {state: 9}, 0, "read"
            )
        # An external HTTP effect error is not success or permission to retry.
        # Deliberately reject all 9 operations at the independent local sink.
        rejected = [
            (active[i], WRITE, writers[i], body(), f"fixture-p5-rejected-{i:04}")
            for i in range(9)
        ]
        before = sink.count("write")
        attempts = sink.attempts
        sink.reject = True
        try:
            for driver, service, key, data, idem in rejected:
                code, result, hdr = driver.call(service, key, data, idem)
                check(
                    (code, result, hdr[:2])
                    == (502, err("outcome_unknown"), ("no-store", "nosniff")),
                    "failure not unknown",
                )
                by_runtime[driver.name] += 1
                total += 1
        finally:
            sink.reject = False
        check(
            sink.count("write") == before and sink.attempts - attempts == 9,
            "rejected effect was retried",
        )
        stages.append(
            {
                "stage": "effect-rejection",
                "requests": 9,
                "outcomes": {"outcome_unknown": 9},
                "effect_count": 0,
                "attempt_count": 9,
            }
        )
        batch(
            "unknown-mutation-recovery-no-replay",
            9,
            rejected,
            [(409, err("outcome_unresolved"))],
            {"outcome_unresolved": 9},
            0,
            "write",
        )
        # Reconcile durable database state against independent effect counts.
        completed_db = int(
            db.sql(
                "SELECT count(*) FROM kra_fixture.reservation WHERE state='completed'"
            )
        )
        unknown_db = int(
            db.sql("SELECT count(*) FROM kra_fixture.reservation WHERE state='unknown'")
        )
        check(
            completed_db == sink.count("write") == 38 and unknown_db == 9,
            "reservation/effect disagreement",
        )
        check(set(by_runtime) == set(specs), "runtime coverage missing")
        return {
            "scope": "disposable-local-fixture-only",
            "provider_calls": 0,
            "actual_provider_acceptance": False,
            "runtimes": sorted(specs),
            "requests": total,
            "requests_by_runtime": dict(sorted(by_runtime.items())),
            "effects": {"read": sink.count("read"), "write": sink.count("write")},
            "reservations": {"completed": completed_db, "unknown": unknown_db},
            "stages": stages,
        }
    finally:
        sink.release.set()
        for driver in active:
            driver.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    specs = json.loads(args.config.read_text())
    if not isinstance(specs, dict) or set(specs) != native.NAMES:
        parser.error("Exactly the nine known synthetic fixture launchers are required")
    if any(
        not isinstance(cfg, dict)
        or set(cfg) != {"argv", "cwd"}
        or not isinstance(cfg["argv"], list)
        or not cfg["argv"]
        or not all(isinstance(x, str) and x for x in cfg["argv"])
        for cfg in specs.values()
    ):
        parser.error("Invalid fixture launcher config")
    if args.report.exists():
        parser.error("Use a new report path; never overwrite earlier evidence")
    with tempfile.TemporaryDirectory(prefix="kra-phase5-", dir=args.work_dir) as path:
        db = native.Fixture(Path(path), args.pg_bin)
        sink = http.EffectSink()
        try:
            db.initialize()
            sink.start()
            report = run(db, specs, sink)
            report["checked_at_utc"] = datetime.now(timezone.utc).isoformat()
            report["runner"] = {
                "system": platform.system(),
                "machine": platform.machine(),
                "python": platform.python_version(),
            }
            with args.report.open("x") as output:
                json.dump(report, output, indent=2)
                output.write("\n")
            print(
                f"PASS: {report['requests']} actual loopback HTTP requests across nine runtimes; zero provider calls."
            )
        finally:
            db.stop()
            if sink.thread.is_alive():
                sink.close()
            else:
                sink.server.server_close()


if __name__ == "__main__":
    main()
