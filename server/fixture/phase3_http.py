"""Only the explicit test launcher activates PostgreSQL-backed catalog dispatch."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import sys
from pathlib import Path

import psycopg
import uvicorn
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

# Fixture remains outside app/ and the production Docker COPY.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from phase3_driver import PostgresFixtureDriver  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

HEX = re.compile("[0-9a-f]{64}")
KEY = re.compile("fixture-key-[0-9a-f]{64}")
VALUE = re.compile("fixture-[a-z0-9-]{1,64}")
IDEM = re.compile("[A-Za-z0-9._:-]{16,128}")
READ, WRITE = "pin-checker-by-pin", "nil-return-filing"
MAX_BODY = 8192


def port(env, name):
    raw = env.get(name, "")
    if not re.fullmatch("[1-9][0-9]{0,4}", raw) or int(raw) > 65535:
        raise ValueError("Invalid fixture port")
    return int(raw)


def error(status, reason):
    return JSONResponse(
        {"error": reason}, status_code=status, headers={"Retry-After": "60"} if status == 429 else None
    )


def ok(state):
    return JSONResponse({"status": state, "mock": True})


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("Invalid constant")


class CatalogFixture:
    def __init__(self, env):
        if env.get("KRA_PHASE3_HTTP") != "1":
            raise ValueError("Explicit HTTP fixture required")
        self.driver = PostgresFixtureDriver(env)
        self.port = port(env, "KRA_PHASE3_HTTP_PORT")
        self.effect_port = port(env, "KRA_PHASE3_EFFECT_PORT")
        if len({self.port, self.effect_port, port(env, "KRA_PHASE3_PORT")}) != 3:
            raise ValueError("Fixture ports must be distinct")
        secret = env.get("KRA_PHASE3_HMAC_KEY", "")
        self._token = env.get("KRA_PHASE3_EFFECT_TOKEN", "")
        if not HEX.fullmatch(secret) or not HEX.fullmatch(self._token):
            raise ValueError("Fixture secrets invalid")
        self._secret = bytes.fromhex(secret)

    def digest(self, domain, *values):
        return hmac.new(
            self._secret, "\0".join(("kra-http-fixture-v1", domain, *values)).encode("utf-8"), hashlib.sha256
        ).hexdigest()

    def effect(self, kind):
        conn = http.client.HTTPConnection("127.0.0.1", self.effect_port, timeout=4)
        try:
            conn.request(
                "POST",
                "/effect",
                json.dumps({"kind": kind}, separators=(",", ":")),
                {"Authorization": "Bearer " + self._token, "Content-Type": "application/json"},
            )
            response = conn.getresponse()
            return response.status == 204
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()

    async def __call__(self, service_id: str, request: Request):
        # Wrap this to avoid exposing native exception details.
        try:
            return await self.handle(service_id, request)
        except (psycopg.Error, OSError, RuntimeError, ValueError):
            return error(503, "unavailable")

    async def handle(self, service_id, request):
        if service_id not in (READ, WRITE) or request.url.query:
            return error(404, "not_found")
        keys = request.headers.getlist("x-api-key")
        if len(keys) != 1 or not KEY.fullmatch(keys[0]):
            return error(401, "unauthenticated")
        media = request.headers.getlist("content-type")
        if len(media) != 1 or media[0].split(";")[0].strip().lower() != "application/json":
            return error(422, "invalid")
        raw = bytearray()
        try:
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BODY:
                    return error(422, "invalid")
                raw.extend(chunk)
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_constant)
        except (ValueError, UnicodeError, RecursionError):
            return error(422, "invalid")
        if not isinstance(body, dict):
            return error(422, "invalid")
        if body.get("consent") is not True:
            return error(400, "invalid")
        payload = body.get("payload")
        if set(body) != {"consent", "payload"} or not isinstance(payload, dict):
            return error(422, "invalid")
        fields = ("subject", "branch", "device", "purpose", "value")
        if set(payload) != set(fields) or any(
            not isinstance(payload[k], str) or not VALUE.fullmatch(payload[k]) for k in fields
        ):
            return error(422, "invalid")
        write = service_id == WRITE
        idem_header = request.headers.getlist("idempotency-key")
        if write and (len(idem_header) != 1 or not IDEM.fullmatch(idem_header[0])):
            return error(400, "invalid")
        subject, branch, device, purpose, value = (payload[k] for k in fields)
        operation = "kra:" + service_id
        req = {
            "action": "dispatch",
            "credential": self.digest("credential", keys[0]),
            "operation": operation,
            "context": self.digest("context", subject, branch, device),
            "purpose": self.digest("purpose", purpose),
            "idem_key": self.digest("idem", idem_header[0]) if write else None,
            "fingerprint": self.digest("fingerprint", subject, branch, device, purpose, value)
            if write
            else None,
            "ticket": self.digest("ticket", secrets.token_hex(32)) if write else None,
        }
        result = await run_in_threadpool(self.driver.request, req)
        decision, tenant = result.get("decision"), result.get("tenant")
        denied = {
            "unauthenticated": (401, "unauthenticated"),
            "denied": (403, "denied"),
            "rate-limited": (429, "rate_limited"),
            "invalid-idempotency": (400, "invalid"),
            "conflict": (409, "conflict"),
            "pending": (409, "outcome_unresolved"),
            "unknown": (409, "outcome_unresolved"),
            "reconciled-not-applied": (409, "outcome_unresolved"),
        }
        if decision in denied:
            return error(*denied[decision])
        if write and decision in {"completed", "reconciled-applied"}:
            return ok("fixture_replayed")
        if not write and decision == "authorized":
            return (
                ok("fixture_read")
                if await run_in_threadpool(self.effect, "read")
                else error(502, "outcome_unknown")
            )
        if not write or decision != "reserved" or not tenant:
            return error(503, "unavailable")
        effected = await run_in_threadpool(self.effect, "write")
        state = "completed" if effected and value != "fixture-uncertain" else "unknown"
        finish = await run_in_threadpool(
            self.driver.request,
            {
                "action": "finish",
                "tenant": tenant,
                "operation": operation,
                "idem_key": req["idem_key"],
                "ticket": req["ticket"],
                "state": state,
            },
        )
        if finish != {"finished": True}:
            return error(503, "unavailable")
        return ok("fixture_completed") if state == "completed" else error(502, "outcome_unknown")


def main():
    try:
        fixture = CatalogFixture(os.environ)
        app = create_app(Settings(mock=True, proxy_api_keys=("fixture-unusable",)), fixture_catalog=fixture)
    except (ValueError, RuntimeError, TypeError):
        raise SystemExit(2) from None
    uvicorn.run(app, host="127.0.0.1", port=fixture.port, access_log=False, log_level="critical")


if __name__ == "__main__":
    main()
