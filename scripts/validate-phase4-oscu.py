#!/usr/bin/env python3
"""Fail-closed audit of offline OSCU evidence. Does not certify KRA behavior."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError("duplicate evidence key")
            out[key] = value
        return out

    return json.loads((ROOT / path).read_text(), object_pairs_hook=pairs)


def check(condition, message):
    if not condition:
        raise SystemExit("Phase 4 evidence validation failed: " + message)


def synthetic(value):
    if isinstance(value, dict):
        return all(synthetic(v) for v in value.values())
    if isinstance(value, list):
        return all(synthetic(v) for v in value)
    return (
        value is None
        or value is False
        or (type(value) is int and value == 1)
        or (type(value) is float and value == 1.25)
        or value == "fixture-value"
    )


def main():
    canon = load("contracts/etims-oscu-direct.endpoints.json")
    fixture = load("contracts/fixtures/phase4-oscu-examples.json")
    review = load("contracts/phase4-oscu-review.json")
    c = {x["id"]: x for x in canon["operations"]}
    f = {x["id"]: x for x in fixture["operations"]}
    r = {x["id"]: x for x in review["operations"]}
    check(
        len(c)
        == len(f)
        == len(r)
        == len(canon["operations"])
        == len(fixture["operations"])
        == len(review["operations"])
        == 23,
        "operation count or duplicate ID",
    )
    check(c.keys() == f.keys() == r.keys(), "operation set")
    check(
        fixture["scope"] == "offline-example-shape-only"
        and review["scope"] == "public-documentation-and-offline-fixture-only",
        "scope drift",
    )
    check(
        fixture["source_sha256"] == review["sources"]["automated_collection"]["sha256"],
        "collection revision",
    )
    check(
        fixture["base_url"]
        == canon["base_url"]
        == review["environments"]["automated_testing"]["base_url"],
        "automated context",
    )
    check(
        review["environments"]["simulation"]["base_url"]
        == "https://etims-api-sbx.kra.go.ke",
        "simulation context",
    )
    check(
        review["production_enabled"] is False
        and review["provider_acceptance_verified"] is False
        and review["acceptance"]["verified"] is False,
        "unexpected live authorization",
    )
    check(
        sorted(x["portal_row"] for x in r.values()) == list(range(1, 24)),
        "portal row sequence",
    )
    for key in c:
        for field in ("method", "path", "headers", "mutates"):
            check(c[key][field] == f[key][field], f"{key} {field} drift")
        check(
            f[key]["path"] == r[key]["automated_path"], f"{key} official path mismatch"
        )
        check(r[key]["method"] == f[key]["method"], f"{key} method")
        check(
            r[key]["classification"]
            == ("fixture-write" if c[key]["mutates"] else "fixture-read"),
            f"{key} provisional classification",
        )
        check(
            r[key]["live_enabled"] is False
            and r[key]["automated_response_status"] == "not-supplied"
            and r[key]["automated_request_status"] == "example-only"
            and f[key]["response_examples"] == 0,
            f"{key} unsupported provider guarantee",
        )
        check(
            isinstance(f[key]["payload"], dict) and synthetic(f[key]["payload"]),
            f"{key} unsanitized example",
        )
    check(
        sum(not x["raw_json_valid"] for x in f.values()) == 11,
        "invalid-raw count drift",
    )
    check(sum(x["mutates"] for x in f.values()) == 11, "write count drift")
    check(
        sum(x["oscu_v2_exact_path_pdf_page"] is not None for x in r.values()) == 18,
        "legacy evidence coverage",
    )
    check(
        r["customer-pin-info"]["simulation_path"] is None,
        "invented simulation customer route",
    )
    check(
        r["select-taxpayer-information"]["simulation_path"]
        == r["branch-send-customer-information"]["simulation_path"]
        == "/saveBhfCustomer",
        "unresolved route collision lost",
    )
    check(
        f["select-sales-transactions"]["non_variable_headers"] == ["bhfId"],
        "branch discrepancy lost",
    )
    check(
        any(
            "isr ccCd" in item
            for item in f["send-sales-transaction"]["payload"]["itemList"]
        ),
        "malformed property silently repaired",
    )
    print(
        "Phase 4: 23 official automated paths and active header sets; 18 legacy exact-path PDF references; 11 malformed raw examples; no automated responses. Offline scope preserved."
    )


if __name__ == "__main__":
    main()
