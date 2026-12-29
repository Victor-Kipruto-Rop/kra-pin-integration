#!/usr/bin/env python3
"""One synthetic HTTP contract for independently started loopback-only mock backends."""

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

if not __debug__:
    raise SystemExit("Run this acceptance harness without Python optimization")
parser = argparse.ArgumentParser()
parser.add_argument("--base", required=True)
parser.add_argument(
    "--legacy", action="store_true", help="Runtime supports legacy PIN routes"
)
args = parser.parse_args()
u = urllib.parse.urlsplit(args.base)
if (
    u.scheme != "http"
    or u.hostname not in {"127.0.0.1", "::1"}
    or not u.port
    or u.path
    or u.query
    or u.fragment
    or u.username
):
    parser.error("Only an explicit loopback HTTP test origin is permitted")
keys = os.environ["PROXY_API_KEYS"].split(",")
if len(keys) < 4 or any(len(k) < 32 for k in keys):
    parser.error(
        "Configure at least four unique synthetic keys with all catalog scopes"
    )
key = keys[0]
services = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts/kra-services.json").read_text()
)["services"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("Redirect not allowed")


opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def call(path, payload=None, authenticated=True, idem=True):
    headers = {"Content-Type": "application/json"}
    if authenticated:
        headers["X-API-Key"] = key
    if idem:
        headers["Idempotency-Key"] = "synthetic-contract-key-0001"
    req = urllib.request.Request(
        args.base + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers=headers,
    )
    try:
        response = opener.open(req, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read(65_537)
        if len(raw) > 65_536:
            raise RuntimeError("Oversized synthetic response")
        return response.status, json.loads(raw)


checks = 1
status, health = call("/health")
assert (
    status == 200 and health["environment"] == "sandbox" and health["mock"] is True
), "Not a mock server"
for index, service in enumerate(services):
    key = keys[index % 4]
    id = service["id"]
    body = {
        "consent": True,
        "payload": {"taxPayerPin": "A000000000B"}
        if id == "fetch-taxpayer-obligations"
        else {"VatExemptionCertificateNo": "synthetic"}
        if id == "vat-exemption-checker"
        else {},
    }
    assert call("/v1/kra/" + id, body, authenticated=False)[0] == 401, id
    assert call("/v1/kra/" + id, {**body, "consent": False})[0] == 400, id
    if service["mutating"]:
        assert call("/v1/kra/" + id, body, idem=False)[0] == 400, id
    assert call("/v1/kra/" + id, body)[0] == 501, id
    checks += 3 + int(service["mutating"])
if args.legacy:
    key = keys[0]
    status, result = call("/v1/pin/verify", {"pin": "A000000000B", "consent": True})
    assert status == 200 and result["found"] is True and result["mock"] is True
    status, result = call(
        "/v1/pin/verify-by-id", {"taxpayer_id": "00000000", "consent": True}
    )
    assert status == 200 and result["found"] is True and result["mock"] is True
    checks += 2
print(
    f"Common mock catalog contract passed: {len(services)} services, {checks} checks, zero provider calls"
)
