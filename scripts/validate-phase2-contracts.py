#!/usr/bin/env python3
"""Verify the reviewed example subset and portable, synthetic fixture vectors."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "contracts"))
from offline_review import InvalidFixture, decode, evaluate_fixture, load_registry  # noqa: E402

if not __debug__:
    raise RuntimeError("Run fixture verification without Python optimization")

review = load_registry()
inventory = json.loads((ROOT / "contracts/public-contract-inventory.json").read_text())
assert len(review) == 22 and set(review) == {s["id"] for s in inventory["services"]}
for service in inventory["services"]:
    record = review[service["id"]]
    assert record["source"] == service["documentation_url"]
    assert record["endpoints"] == service["observed_endpoints"]
    assert record["live_enabled"] is False
fixture = json.loads((ROOT / "contracts/fixtures/phase2-vectors.json").read_text())
assert fixture["synthetic_only"] is True and fixture["version"] == "2026-12-28.fixture.1"
vectors = fixture["vectors"]
assert len({v["id"] for v in vectors}) == len(vectors)
assert set(review) <= {v["service"] for v in vectors}
for v in vectors:
    actual = evaluate_fixture(
        v["service"], v["request_json"].encode(), v["http_status"], v["response_json"].encode()
    )
    assert actual == v["expected"], v["id"]
for raw in (b'{"k":1,"k":2}', b"[]", b'{"k":Infinity}', b"{" + b" " * 65536 + b"}", b"\xff"):
    try:
        decode(raw)
    except InvalidFixture:
        pass
    else:
        raise AssertionError("Invalid raw fixture accepted")
print(
    f"{len(vectors)} portable synthetic vectors passed; "
    "5 malformed/oversized cases rejected; zero live services."
)
