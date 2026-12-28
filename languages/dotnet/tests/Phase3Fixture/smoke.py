"""Offline input/connection safety checks for the test-only Npgsql fixture CLI."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

root = Path(__file__).resolve().parent
dotnet = os.environ.get("DOTNET_EXECUTABLE", "dotnet")
dll = root / "bin/Release/net10.0/Phase3Fixture.dll"
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

dispatch = {
    "action": "dispatch", "credential": digest("fixture-key"), "operation": "kra:fixture-read",
    "context": digest("fixture-context"), "purpose": digest("fixture-purpose"),
    "idem_key": None, "fingerprint": None, "ticket": None
}
finish = {
    "action": "finish", "tenant": digest("fixture-tenant"), "operation": "oscu:fixture-write",
    "idem_key": digest("fixture-idem"), "ticket": digest("fixture-ticket"), "state": "completed"
}
password = "synthetic-secret;not-a-dsn"

def run(env, payload):
    result = subprocess.run([dotnet, str(dll)], env={**os.environ, **env}, input=payload,
                            capture_output=True, timeout=20)
    assert not result.stderr, "Unexpected diagnostics"
    assert password.encode() not in result.stdout, "Credential disclosed"
    return result.returncode, [json.loads(line) for line in result.stdout.splitlines()]

def raw(obj):
    return json.dumps(obj).encode()

# Bind but intentionally do not listen, ensuring no real service uses this port.
with socket.socket() as unused:
    unused.bind(("127.0.0.1", 0))
    env = {
        "KRA_PHASE3_FIXTURE": "1", "KRA_PHASE3_HOST": "127.0.0.1",
        "KRA_PHASE3_PORT": str(unused.getsockname()[1]), "KRA_PHASE3_DATABASE": "kra_phase3_fixture",
        "KRA_PHASE3_USER": "fixture_dispatch_login", "KRA_PHASE3_PASSWORD": password
    }
    for key, value in (
        ("KRA_PHASE3_FIXTURE", "0"), ("KRA_PHASE3_HOST", "localhost"),
        ("KRA_PHASE3_HOST", "127.0.0.2"), ("KRA_PHASE3_DATABASE", "production"),
        ("KRA_PHASE3_USER", "postgres"), ("KRA_PHASE3_PORT", "-1"),
        ("KRA_PHASE3_PORT", "65536"), ("KRA_PHASE3_PORT", " 5432"),
        ("KRA_PHASE3_PORT", "01234"), ("KRA_PHASE3_PASSWORD", ""),
        ("KRA_PHASE3_PASSWORD", "é" * 2049), ("PGHOST", "127.0.0.1")
    ):
        code, output = run({**env, key: value}, raw(dispatch) + b"\n")
        assert code != 0 and output == [{"error": "invalid"}], key

    invalid = [
        b"", b"[]", b"{}{}", b"\xff",
        raw({**dispatch, "extra": True}), raw({**dispatch, "credential": "F" * 64}),
        raw({**dispatch, "credential": None}), raw({**dispatch, "operation": "kra:uppercase-Not"}),
        raw({**dispatch, "operation": "kra:fixture;DROP"}),
        raw({**dispatch, "ticket": 123}), raw({**dispatch, "ticket": digest("fixture-ticket")}), raw({**finish, "state": "reconciled-applied"}),
        raw({k: v for k, v in dispatch.items() if k != "ticket"}),
        raw(dispatch).replace(b'"action": "dispatch"', b'"action": "dispatch", "\\u0061ction": "dispatch"'),
        b" " * 8193
    ]
    code, output = run(env, b"\n".join(invalid + [raw(dispatch), raw(finish)]) + b"\n")
    assert code == 0 and output == (
        [{"error": "invalid"}] * len(invalid) + [{"error": "unavailable"}] * 2
    ), "Input/recovery/failure contract violated"
    code, output = run(env, raw(dispatch))
    assert code == 0 and output == [{"error": "invalid"}], "Unterminated NDJSON accepted"
print("PASS: 12 invalid connection configs, 15 malformed inputs, 2 fail-closed unavailable outcomes, 1 unterminated line")
