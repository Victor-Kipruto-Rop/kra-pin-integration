"""Native PostgreSQL fixture-only client. No public HTTP route or real KRA traffic."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Mapping

import psycopg

MAX_LINE = 8192
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
OPERATION = re.compile(r"(?:kra|oscu):[a-z0-9-]{1,96}\Z")
DECISIONS_NULL = {"unauthenticated", "denied", "invalid-idempotency", "rate-limited"}
DECISIONS_TENANT = {
    "authorized",
    "reserved",
    "pending",
    "completed",
    "unknown",
    "conflict",
    "reconciled-applied",
    "reconciled-not-applied",
}
DISPATCH_KEYS = {
    "action",
    "credential",
    "operation",
    "context",
    "purpose",
    "idem_key",
    "fingerprint",
    "ticket",
}
FINISH_KEYS = {"action", "tenant", "operation", "idem_key", "ticket", "state"}


def digest_ok(value):
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def validate(value):
    if not isinstance(value, dict) or not isinstance(value.get("operation"), str):
        raise ValueError("invalid")
    if not OPERATION.fullmatch(value["operation"]):
        raise ValueError("invalid")
    if value.get("action") == "dispatch" and set(value) == DISPATCH_KEYS:
        if not all(digest_ok(value[name]) for name in ("credential", "context", "purpose")):
            raise ValueError("invalid")
        triad = [value[name] for name in ("idem_key", "fingerprint", "ticket")]
        if not (all(v is None for v in triad) or all(digest_ok(v) for v in triad)):
            raise ValueError("invalid")
    elif value.get("action") == "finish" and set(value) == FINISH_KEYS:
        if not all(digest_ok(value[name]) for name in ("tenant", "idem_key", "ticket")):
            raise ValueError("invalid")
        if value["state"] not in ("completed", "unknown"):
            raise ValueError("invalid")
    else:
        raise ValueError("invalid")
    return value


def strict_json(raw):
    def object_pairs(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("invalid")
            result[k] = v
        return result

    def reject(_constant):
        raise ValueError("invalid")

    if not 0 < len(raw) <= MAX_LINE:
        raise ValueError("invalid")
    return validate(json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs, parse_constant=reject))


class PostgresFixtureDriver:
    """Uses explicit loopback fixture config, native bindings and commit-before-return."""

    def __init__(self, env: Mapping[str, str]):
        if any(name.startswith("PG") for name in env) or env.get("KRA_PHASE3_FIXTURE") != "1":
            raise ValueError("invalid")
        if (
            env.get("KRA_PHASE3_HOST") != "127.0.0.1"
            or env.get("KRA_PHASE3_DATABASE") != "kra_phase3_fixture"
            or env.get("KRA_PHASE3_USER") != "fixture_dispatch_login"
        ):
            raise ValueError("invalid")
        port = env.get("KRA_PHASE3_PORT", "")
        password = env.get("KRA_PHASE3_PASSWORD", "")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or not 1 <= int(port) <= 65535:
            raise ValueError("invalid")
        if not 1 <= len(password.encode("utf-8")) <= 4096 or "\x00" in password:
            raise ValueError("invalid")
        self._port, self._password = int(port), password

    def request(self, value):
        value = validate(value)
        with psycopg.connect(
            host="127.0.0.1",
            hostaddr="127.0.0.1",
            port=self._port,
            dbname="kra_phase3_fixture",
            user="fixture_dispatch_login",
            password=self._password,
            sslmode="disable",
            connect_timeout=3,
            options="-c statement_timeout=5000 -c lock_timeout=3000",
            application_name="kra-phase3-python-fixture",
        ) as conn:
            identity = conn.execute(
                "SELECT host(inet_server_addr()),inet_server_port(),current_database(),current_user"
            ).fetchone()
            if identity != ("127.0.0.1", self._port, "kra_phase3_fixture", "fixture_dispatch_login"):
                raise RuntimeError("unavailable")
            if value["action"] == "dispatch":
                rows = conn.execute(
                    """SELECT decision,tenant FROM kra_fixture.dispatch(
                       %s::kra_fixture.digest,%s::kra_fixture.operation,%s::kra_fixture.digest,
                       %s::kra_fixture.digest,%s::kra_fixture.digest,%s::kra_fixture.digest,
                       %s::kra_fixture.digest)""",
                    tuple(
                        value[k]
                        for k in (
                            "credential",
                            "operation",
                            "context",
                            "purpose",
                            "idem_key",
                            "fingerprint",
                            "ticket",
                        )
                    ),
                ).fetchall()
                if len(rows) != 1:
                    raise RuntimeError("unavailable")
                decision, tenant = rows[0]
                if not (
                    (decision in DECISIONS_NULL and tenant is None)
                    or (decision in DECISIONS_TENANT and digest_ok(tenant))
                ):
                    raise RuntimeError("unavailable")
                outcome = {"decision": decision, "tenant": tenant}
            else:
                rows = conn.execute(
                    """SELECT kra_fixture.finish(%s::kra_fixture.digest,%s::kra_fixture.operation,
                       %s::kra_fixture.digest,%s::kra_fixture.digest,%s::text)""",
                    tuple(value[k] for k in ("tenant", "operation", "idem_key", "ticket", "state")),
                ).fetchall()
                if len(rows) != 1 or type(rows[0][0]) is not bool:
                    raise RuntimeError("unavailable")
                outcome = {"finished": rows[0][0]}
        # A context-manager commit error never exposes a successful reservation.
        return outcome


def main():
    try:
        driver = PostgresFixtureDriver(os.environ)
    except (ValueError, UnicodeError):
        print('{"error":"invalid"}', flush=True)
        return 2
    stream = sys.stdin.buffer
    while raw := stream.readline(MAX_LINE + 2):
        if len(raw) > MAX_LINE + 1 or not raw.endswith(b"\n"):
            while not raw.endswith(b"\n") and (raw := stream.readline(MAX_LINE + 2)):
                pass
            print('{"error":"invalid"}', flush=True)
            continue
        try:
            request = strict_json(raw[:-1])
        except (ValueError, TypeError, RecursionError):
            print('{"error":"invalid"}', flush=True)
            continue
        try:
            response = driver.request(request)
        except (psycopg.Error, RuntimeError, ValueError):
            response = {"error": "unavailable"}
        print(json.dumps(response, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
