#!/usr/bin/env python3
"""Launch one disposable mock process, exercise shared HTTP contract, stop it."""

import argparse
import hashlib
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--legacy", action="store_true")
parser.add_argument("--cwd", default=".")
parser.add_argument("command", nargs=argparse.REMAINDER)
a = parser.parse_args()
command = a.command[1:] if a.command[:1] == ["--"] else a.command
if not command:
    parser.error("Pass runtime command after --")
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
keys = [secrets.token_hex(32) for _ in range(4)]
services = [
    s["id"]
    for s in json.loads((root / "contracts/kra-services.json").read_text())["services"]
]
scopes = {hashlib.sha256(k.encode()).hexdigest(): services for k in keys}
# Allow only runtime/toolchain locations, never inherited provider credentials,
# database URLs, fixture activation flags, HTTP proxies or deployment config.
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
    "LD_LIBRARY_PATH",
    "JAVA_HOME",
    "DOTNET_ROOT",
    "BUNDLE_USER_HOME",
    "BUNDLE_PATH",
    "BUNDLE_FROZEN",
    "BUNDLE_GEMFILE",
    "GOCACHE",
    "GOPATH",
    "CARGO_HOME",
    "RUSTUP_HOME",
}
safe_env = {k: v for k, v in os.environ.items() if k in safe_names}
env = {
    **safe_env,
    "KRA_ENVIRONMENT": "sandbox",
    "KRA_MOCK": "true",
    "PROXY_API_KEYS": ",".join(keys),
    "PROXY_API_KEY_SCOPES_JSON": json.dumps(scopes),
    "REQUIRE_CONSENT": "true",
    "PORT": str(port),
    "KRA_PIN_CONSUMER_KEY": "",
    "KRA_PIN_CONSUMER_SECRET": "",
    "KRA_SERVICE_PATHS_JSON": "{}",
    "KRA_SERVICE_METHODS_JSON": "{}",
    "ETIMS_OSCU_ENABLED": "false",
    "INCLUDE_RAW_RESPONSE": "false",
    "RATE_LIMIT_PER_MINUTE": "30",
    "ALLOW_UNAUTHENTICATED": "false",
}
base = f"http://127.0.0.1:{port}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("Redirect not allowed")


process = subprocess.Popen(
    [c.replace("{port}", str(port)) for c in command],
    cwd=root / a.cwd,
    env=env,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
try:
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError("Mock process exited before readiness")
        try:
            with urllib.request.build_opener(
                urllib.request.ProxyHandler({}), NoRedirect()
            ).open(base + "/health", timeout=1) as r:
                health = json.load(r)
                if (
                    health.get("mock") is True
                    and health.get("environment") == "sandbox"
                ):
                    break
        except OSError:
            pass
        time.sleep(0.2)
    else:
        raise RuntimeError("Mock service readiness timed out")
    subprocess.run(
        [sys.executable, str(root / "scripts/contract-smoke.py"), "--base", base]
        + (["--legacy"] if a.legacy else []),
        env=env,
        check=True,
        timeout=60,
    )
finally:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


# The same public executable must also fail closed when production is selected,
# independently of the mock flag. This runs after the successful mock baseline
# and after the original process group has been stopped.
subprocess.run(
    [
        sys.executable,
        str(root / "scripts/run-release-denial.py"),
        "--cwd",
        a.cwd,
        *(["--php"] if Path(a.cwd).as_posix().rstrip("/") == "languages/php" else []),
        "--",
        *command,
    ],
    env=safe_env,
    check=True,
    timeout=125,
)
