#!/usr/bin/env python3
"""Rehearse verified TLS on an isolated loopback, health-only fixture.

Launches a real Python mock backend; creates a disposable CA/leaf for local
TLS verification; never forwards an authenticated request, opens a public
listener, modifies trust stores, or connects to KRA. Not a production ingress.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAFE_ENV = {
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMP",
    "TMPDIR",
    "LD_LIBRARY_PATH",
}


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def call_backend(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        data = response.read(4097)
        if response.status != 200 or len(data) > 4096:
            return False
        obj = json.loads(data)
        return obj == {"status": "ok", "environment": "sandbox", "mock": True}
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        conn.close()


def local_certificates(work, openssl):
    env = {k: v for k, v in os.environ.items() if k in SAFE_ENV}

    def command(*args):
        run = subprocess.run(
            [openssl, *args],
            cwd=work,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=15,
        )
        if run.returncode:
            raise RuntimeError("Disposable certificate generation failed")

    # All files are private and removed after the rehearsal. Never trust this
    # CA system-wide or repurpose its ephemeral private keys.
    config = work / "leaf.ext"
    config.write_text(
        "subjectAltName=DNS:localhost,IP:127.0.0.1\n"
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
    )
    command(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "1",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
        "-subj",
        "/CN=KRA synthetic fixture root",
        "-addext",
        "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    command(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "leaf.key",
        "-out",
        "leaf.csr",
        "-subj",
        "/CN=localhost",
    )
    command(
        "x509",
        "-req",
        "-in",
        "leaf.csr",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-out",
        "leaf.pem",
        "-days",
        "1",
        "-extfile",
        "leaf.ext",
    )
    for p in ("ca.key", "leaf.key"):
        (work / p).chmod(0o600)


def run(python, openssl, work):
    local_certificates(work, openssl)
    backend_port = free_port()
    key = "fixture-local-" + secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if k in SAFE_ENV}
    env.update(
        {
            "KRA_ENVIRONMENT": "sandbox",
            "KRA_MOCK": "true",
            "PROXY_API_KEYS": key,
            "PROXY_API_KEY_SCOPES_JSON": json.dumps(
                {hashlib.sha256(key.encode()).hexdigest(): ["pin-checker-by-pin"]}
            ),
            "REQUIRE_CONSENT": "true",
            "ALLOW_UNAUTHENTICATED": "false",
            "INCLUDE_RAW_RESPONSE": "false",
            "ETIMS_OSCU_ENABLED": "false",
            "KRA_SERVICE_PATHS_JSON": "{}",
            "KRA_SERVICE_METHODS_JSON": "{}",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    proc = subprocess.Popen(
        [
            python,
            "-m",
            "uvicorn",
            "app.asgi:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(backend_port),
            "--no-access-log",
        ],
        cwd=ROOT / "server",
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    tls = None
    thread = None
    probes = 0
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not call_backend(backend_port):
            if proc.poll() is not None:
                raise RuntimeError("Mock backend exited")
            time.sleep(0.05)
        check(call_backend(backend_port), "mock backend readiness")
        probes += 1

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def send(self, status, body):
                data = json.dumps(body, separators=(",", ":")).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                # Exact allowlist. No redirection, no request headers sent to
                # backend and no raw backend response forwarded.
                if self.path != "/health":
                    self.send(404, {"status": "not_found"})
                    return
                success = call_backend(backend_port)
                self.send(
                    200 if success else 503,
                    {
                        "status": "healthy" if success else "unavailable",
                        "scope": "local-mock",
                        "provider": "unverified",
                    },
                )

            def do_POST(self):
                self.send(405, {"status": "method_not_allowed"})

        tls = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        tls.daemon_threads = True
        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.minimum_version = ssl.TLSVersion.TLSv1_2
        server_context.load_cert_chain(work / "leaf.pem", work / "leaf.key")
        tls.socket = server_context.wrap_socket(tls.socket, server_side=True)
        thread = threading.Thread(target=tls.serve_forever, daemon=True)
        thread.start()
        port = tls.server_address[1]
        client = ssl.create_default_context(cafile=str(work / "ca.pem"))
        client.minimum_version = ssl.TLSVersion.TLSv1_2

        # Actual verified HTTPS response from the loopback ingress.
        def request(method="GET", path="/health", ctx=client):
            c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=2)
            try:
                c.connect()
                version = c.sock.version()
                c.request(
                    method, path, headers={"X-API-Key": "fixture-ignored-not-forwarded"}
                )
                r = c.getresponse()
                data = r.read(4097)
                return (
                    r.status,
                    json.loads(data),
                    r.getheader("Cache-Control"),
                    r.getheader("X-Content-Type-Options"),
                    version,
                )
            finally:
                c.close()

        success = request()
        check(
            success[:4]
            == (
                200,
                {"status": "healthy", "scope": "local-mock", "provider": "unverified"},
                "no-store",
                "nosniff",
            ),
            "wrong TLS health response",
        )
        check(success[4] in {"TLSv1.2", "TLSv1.3"}, "unacceptable negotiated TLS")
        probes += 1
        for path in (
            "/health?input=fixture-value",
            "/v1/kra/pin-checker-by-pin",
            "http://example.invalid/health",
        ):
            check(request(path=path)[0] == 404, "health-only path was not rejected")
            probes += 1
        check(request(method="POST")[0] == 405, "health-only gateway accepted mutation")
        probes += 1
        try:
            request(ctx=ssl.create_default_context())
        except ssl.SSLCertVerificationError:
            probes += 1
        else:
            raise AssertionError("untrusted local CA was accepted")
        try:
            with (
                socket.create_connection(("127.0.0.1", port), timeout=2) as raw,
                client.wrap_socket(raw, server_hostname="wrong.fixture"),
            ):
                pass
        except ssl.SSLCertVerificationError:
            probes += 1
        else:
            raise AssertionError("wrong certificate name accepted")
        # Exact verified TLS after both invalid handshakes.
        check(request()[0] == 200, "valid TLS did not recover")
        probes += 1
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=5)
        check(
            request()[:2]
            == (
                503,
                {
                    "status": "unavailable",
                    "scope": "local-mock",
                    "provider": "unverified",
                },
            ),
            "failed backend appeared healthy",
        )
        probes += 1
        print(
            f"PASS: {probes} TLS/health isolation checks; negotiated {success[4]}; zero provider calls, no certificate or key retained."
        )
    finally:
        if tls is not None:
            if thread is not None and thread.is_alive():
                tls.shutdown()
                thread.join(timeout=3)
            tls.server_close()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python with locked server requirements installed",
    )
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--work-dir", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        dir=args.work_dir, prefix="kra-local-tls-"
    ) as path:
        run(args.python, args.openssl, Path(path))


if __name__ == "__main__":
    main()
