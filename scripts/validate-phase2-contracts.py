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
evidence = json.loads((ROOT / "contracts/phase2-public-field-evidence.json").read_text())
records = evidence["services"]
assert len(records) == 22 and {r["id"] for r in records} == set(review)
assert sum(r["review"] == "public_example_fields" for r in records) == 21
assert sum(r["review"] == "separate_collection_guide" for r in records) == 1
for record in records:
    service = review[record["id"]]
    assert record["documentation_url"] == service["source"]
    assert record["observed_endpoints"] == service["endpoints"]
    assert record["live_enabled"] is False
    assert record["request_fields"] and record["response_fields"] and record["unresolved"]
    assert (
        record["review"] != "separate_collection_guide"
        or record["id"] == "etims-oscu-integrator-automated-testing"
    )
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
print("21 public field reviews and separate OSCU collection guide validated.")
print(
    f"{len(vectors)} portable synthetic vectors passed; "
    "5 malformed/oversized cases rejected; zero live services."
)
