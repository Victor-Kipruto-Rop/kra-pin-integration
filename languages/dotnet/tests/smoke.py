"""Run synthetic HTTP assertions against the built local .NET mock. No KRA requests."""
import hashlib
import json
import os
import resource
from pathlib import Path
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.request

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
ROOT = Path(__file__).resolve().parents[1]
DOTNET = os.environ.get("DOTNET_EXECUTABLE", "dotnet")
key = secrets.token_hex(32)
scoped_key = secrets.token_hex(32)
digest = lambda value: hashlib.sha256(value.encode()).hexdigest()
catalog = json.loads((ROOT / "../../contracts/kra-services.json").read_text())
services = [row["id"] for row in catalog["services"]]
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
env = {**os.environ, "PORT": str(port), "KRA_ENVIRONMENT": "sandbox", "KRA_MOCK": "true",
       "PROXY_API_KEYS": f"{key},{scoped_key}",
       "PROXY_API_KEY_SCOPES_JSON": json.dumps({digest(key): services, digest(scoped_key): ["pin-checker-by-pin"]})}
dll = os.environ.get("KRA_DOTNET_DLL", str(ROOT / "bin/Release/net10.0/KraProxy.dll"))
def call(path, body=None, api_key=key, headers=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    if api_key is not None:
        h["X-API-Key"] = api_key
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=3) as response:
            return response.status, json.load(response), response.headers
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc), exc.headers

def expect(path, expected, body=None, api_key=key, headers=None):
    status, payload, response_headers = call(path, body, api_key, headers)
    assert status == expected, (path, expected, status)
    assert response_headers.get("Cache-Control") == "no-store"
    return payload

for change in ({"KRA_ENVIRONMENT": "production"}, {"KRA_MOCK": "false"},
               {"PROXY_API_KEY_SCOPES_JSON": "{}"}, {"PROXY_API_KEY_SCOPES_JSON": "[]"}):
    result = subprocess.run([DOTNET, dll], env={**env, **change}, capture_output=True, timeout=10)
    assert result.returncode != 0, change
proc = subprocess.Popen([DOTNET, dll], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            h = expect("/health", 200, api_key=None)
            break
        except urllib.error.URLError:
            time.sleep(.1)
    else:
        raise RuntimeError("Server not ready")
    assert h["mock"] is True and h["services"] == 22
    assert expect("/v1/pin/verify", 200, {"pin": "A000000000B", "consent": True})["found"] is True
    assert expect("/v1/pin/verify", 200, {"pin": "A000000001B", "consent": True})["found"] is False
    assert expect("/v1/pin/verify-by-id", 200, {"taxpayer_id": "00000000", "consent": True})["found"] is True
    expect("/v1/pin/verify-by-id", 403, {"taxpayer_id": "00000000", "consent": True}, scoped_key)
    expect("/v1/pin/verify", 401, {"pin": "A000000000B", "consent": True}, None)
    expect("/v1/pin/verify", 400, {"pin": "A000000000B", "consent": "true"})
    expect("/v1/pin/verify", 422, {"pin": False, "consent": True})
    expect("/v1/pin/verify", 422, b'{"pin":"A000000000B","consent":false,"consent":true}')
    expect("/v1/kra/not-real", 404, {"payload": {}, "consent": True})
    expect("/v1/kra/nil-return-filing", 400, {"payload": {}, "consent": True})
    expect("/v1/kra/authorization", 422, {"payload": [], "consent": True})
    expect("/v1/kra/authorization", 413, b" " * 65537)
    # Check the catalog in a fresh process so that limited quotas
    # remain evidence rather than being disabled or bypassed.
    # Initial calls to the first key consumed its allowance; start a new isolated server below.
finally:
    proc.terminate()
    proc.wait(timeout=10)

proc = subprocess.Popen([DOTNET, dll], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            expect("/health", 200, api_key=None)
            break
        except urllib.error.URLError:
            time.sleep(.1)
    else:
        raise RuntimeError("Server not ready")
    for row in catalog["services"]:
        headers = {"Idempotency-Key": "synthetic-test-key"} if row["mutating"] else {}
        expect(f"/v1/kra/{row['id']}", 501, {"payload": {}, "consent": True}, headers=headers)
    for _ in range(8):
        expect("/v1/pin/verify", 200, {"pin": "A000000000B", "consent": True})
    expect("/v1/pin/verify", 429, {"pin": "A000000000B", "consent": True})
finally:
    proc.terminate()
    proc.wait(timeout=10)
print("PASS: fail-closed startup, scoped auth, consent, strict body, legacy mock, 22 catalog operations, rate limit")
