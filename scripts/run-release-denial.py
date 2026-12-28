#!/usr/bin/env python3
"""Local production-denial regression, never a production authorization check."""

import argparse
import hashlib
import json
import os
import resource
import secrets
import signal
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_RESPONSE = 16384
SAFE_ENV = {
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
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("Unexpected redirect")


def health(port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        response = opener.open(f"http://127.0.0.1:{port}/health", timeout=1)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise RuntimeError("Health response exceeded bound")
        return response.code, json.loads(raw)


def stop(process):
    # Always terminate our own process group, including a listener spawned by a launcher.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def run(command, cwd, environment, mock, *, php):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if k in SAFE_ENV}
    env.update(
        {
            "KRA_ENVIRONMENT": environment,
            "KRA_MOCK": mock,
            "PORT": str(port),
            "PROXY_API_KEYS": key,
            "PROXY_API_KEY_SCOPES_JSON": json.dumps(
                {hashlib.sha256(key.encode()).hexdigest(): ["authorization"]}
            ),
            "REQUIRE_CONSENT": "true",
            "ALLOW_UNAUTHENTICATED": "false",
            "KRA_PIN_CONSUMER_KEY": "",
            "KRA_PIN_CONSUMER_SECRET": "",
            "ETIMS_OSCU_ENABLED": "false",
            "INCLUDE_RAW_RESPONSE": "false",
        }
    )
    baseline = environment == "sandbox"
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [part.replace("{port}", str(port)) for part in command],
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                rc = process.poll()
                if rc is not None:
                    if baseline or php or rc == 0:
                        raise RuntimeError("Unexpected server exit")
                    log.seek(max(0, log.seek(0, os.SEEK_END) - 65536))
                    diagnostic = log.read(65536).lower()
                    if not any(
                        marker in diagnostic
                        for marker in (
                            b"production is gated",
                            b"production disabled pending",
                            b"production is disabled pending",
                            b"only sandbox mode is available",
                            b"only sandbox is supported",
                            b"only offline sandbox mock mode",
                        )
                    ):
                        raise RuntimeError("Exit did not show an environment denial")
                    return "startup_rejected"
                try:
                    code, payload = health(port)
                except (OSError, ValueError):
                    time.sleep(0.15)
                    continue
                if baseline:
                    if (
                        code == 200
                        and payload.get("environment") == "sandbox"
                        and payload.get("mock") is True
                    ):
                        return "mock_ready"
                    if code == 503:
                        time.sleep(0.15)
                        continue
                    raise RuntimeError("Mock baseline did not succeed")
                if (
                    php
                    and code == 503
                    and payload.get("error", {}).get("code")
                    == "configuration_unavailable"
                ):
                    return "http_configuration_rejected"
                raise RuntimeError(
                    "Production listener unexpectedly accepted a request"
                )
            raise RuntimeError("No verified readiness or denial before deadline")
        finally:
            stop(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=".")
    parser.add_argument(
        "--php",
        action="store_true",
        help="PHP applies the configuration gate per request",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("pass the public runtime command after --")
    # An expected .NET abort must not write a core dump.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for environment, mock in (
        ("sandbox", "true"),
        ("production", "true"),
        ("production", "false"),
    ):
        outcome = run(command, ROOT / args.cwd, environment, mock, php=args.php)
        print(f"{environment} mock={mock}: {outcome}")
    print(
        "PASS: local runtime production-denial regression; no provider call or release approval."
    )


if __name__ == "__main__":
    main()
