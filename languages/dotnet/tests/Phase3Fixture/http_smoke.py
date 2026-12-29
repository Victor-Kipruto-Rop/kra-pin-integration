"""Offline HTTP input and fail-closed checks; no real PostgreSQL or effect server."""
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time

root = Path(__file__).resolve().parent
dotnet = os.environ.get("DOTNET_EXECUTABLE", "dotnet")
dll = root / "bin/Release/net10.0/Phase3Fixture.dll"
key = "fixture-key-" + secrets.token_hex(32)
payload = {k: "fixture-test" for k in ("subject", "branch", "device", "purpose", "value")}
body = json.dumps({"consent": True, "payload": payload}).encode()
read = "/v1/kra/pin-checker-by-pin"
write = "/v1/kra/nil-return-filing"

def request(port, path, raw, expected, error, *, headers=None):
    defaults = {"Content-Type": "application/json", "X-API-Key": key}
    if headers is not None:
        defaults.update(headers)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        connection.request("POST", path, body=raw, headers=defaults)
        response = connection.getresponse()
        data = json.loads(response.read())
        assert response.status == expected and data == {"error": error}, (path, response.status)
        assert response.getheader("Cache-Control") == "no-store"
        assert response.getheader("X-Content-Type-Options") == "nosniff"
    finally:
        connection.close()

with socket.socket() as db, socket.socket() as effect, socket.socket() as listener:
    for s in (db, effect, listener):
        s.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    env = {
        **os.environ, "KRA_PHASE3_FIXTURE": "1", "KRA_PHASE3_HTTP": "1",
        "KRA_PHASE3_HOST": "127.0.0.1", "KRA_PHASE3_PORT": str(db.getsockname()[1]),
        "KRA_PHASE3_DATABASE": "kra_phase3_fixture", "KRA_PHASE3_USER": "fixture_dispatch_login",
        "KRA_PHASE3_PASSWORD": "synthetic-only", "KRA_PHASE3_HTTP_PORT": str(port),
        "KRA_PHASE3_EFFECT_PORT": str(effect.getsockname()[1]), "KRA_PHASE3_EFFECT_TOKEN": secrets.token_hex(32),
        "KRA_PHASE3_HMAC_KEY": secrets.token_hex(32),
    }
    for variable in ("KRA_PHASE3_FIXTURE", "KRA_PHASE3_HTTP", "KRA_PHASE3_HMAC_KEY", "KRA_PHASE3_EFFECT_TOKEN"):
        result = subprocess.run([dotnet, str(dll), "--http"], env={**env, variable: ""},
                                capture_output=True, timeout=10)
        assert result.returncode != 0 and not result.stderr and json.loads(result.stdout) == {"error": "invalid"}
    listener.close()
    proc = subprocess.Popen([dotnet, str(dll), "--http"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.1):
                    break
            except OSError:
                if proc.poll() is not None:
                    raise RuntimeError("Fixture startup failed")
                time.sleep(.1)
        else:
            raise RuntimeError("Fixture startup timeout")
        request(port, "/v1/kra/authorization", body, 404, "not_found")
        request(port, read, body, 401, "unauthenticated", headers={"X-API-Key": "invalid"})
        request(port, read, b'{"consent":false}', 400, "invalid")
        request(port, read, b'{"payload":{}}', 400, "invalid")
        request(port, read, b'{"consent":"true","payload":{}}', 422, "invalid")
        request(port, read, b" " * 8193, 422, "invalid")
        request(port, read, body.replace(b'"consent": true', b'"consent": true, "\\u0063onsent": true'), 422, "invalid")
        request(port, read, body.replace(b'"subject": "fixture-test"', b'"subject": "fixture-test", "\\u0073ubject": "fixture-test"'), 422, "invalid")
        request(port, read, json.dumps({"consent": True, "payload": {**payload, "unknown": "fixture-test"}}).encode(), 422, "invalid")
        request(port, read, json.dumps({"consent": True, "payload": {**payload, "value": "not-fixture"}}).encode(), 422, "invalid")
        request(port, write, body, 400, "invalid")
        request(port, write, body, 400, "invalid", headers={"Idempotency-Key": "short"})
        request(port, read, body, 503, "unavailable")
        request(port, write, body, 503, "unavailable", headers={"Idempotency-Key": "fixture-valid-idem-key"})
    finally:
        proc.terminate()
        _, stderr = proc.communicate(timeout=10)
        assert not stderr
print("PASS: 4 invalid HTTP startup configs and 14 protected HTTP failure cases")
