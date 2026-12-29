#!/usr/bin/env python3
"""Verify the local Phase 5 matrix without promoting fixture results to provider acceptance."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / name).read_text())


def check(condition, message):
    if not condition:
        raise SystemExit("Phase5 matrix error: " + message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-provider",
        action="store_true",
        help="Refuse release until authoritative acceptance is separately verified",
    )
    args = parser.parse_args()
    matrix = load("contracts/phase5-service-acceptance.json")
    vectors = load("contracts/fixtures/phase5-oscu-token-vectors.json")
    cases = vectors["cases"]
    check(vectors["scope"] == "synthetic-token-fixture-only", "token corpus scope")
    check(len(cases) == len({case["id"] for case in cases}) == 57, "token corpus count")
    check(sum(case["accepted"] is True for case in cases) == 9, "token positive count")
    check(
        all(case["accepted"] is False or case["http_status"] == 200 for case in cases),
        "non-200 accepted token",
    )
    catalog = load("contracts/kra-services.json")["services"]
    oscu = load("contracts/phase4-oscu-review.json")["operations"]
    projection = load("contracts/phase2-contract-review.json")["services"]
    c = {x["id"]: x for x in catalog}
    o = {x["id"]: x for x in oscu}
    p = {x["id"]: x for x in projection}
    actual_c = {x["id"]: x for x in matrix["catalog"]}
    actual_o = {x["id"]: x for x in matrix["oscu"]}
    check(
        c.keys() == actual_c.keys()
        and len(catalog) == len(matrix["catalog"]) == len(c) == 22,
        "catalog parity",
    )
    check(
        o.keys() == actual_o.keys()
        and len(oscu) == len(matrix["oscu"]) == len(o) == 23,
        "OSCU parity",
    )
    check(
        set(matrix["runtimes"])
        == {
            "python",
            "javascript",
            "typescript",
            "go",
            "java",
            "php",
            "ruby",
            "rust",
            "dotnet",
        }
        and len(matrix["runtimes"]) == 9,
        "runtime parity",
    )
    for id, row in actual_c.items():
        check(row["mutates"] is c[id]["mutating"], id + " classification")
        check(row["offline_contract"] == p[id]["review_status"], id + " offline status")
        expected = {
            "missing_key": 401,
            "negative_consent": 400,
            "service_disabled": 501,
        }
        if row["mutates"]:
            expected["missing_idempotency"] = 400
        check(row["mock_expectations"] == expected, id + " mock expectation")
        check(
            row["provider_subscription"] == "unverified", id + " provider subscription"
        )
    for id, row in actual_o.items():
        check(
            row["mutates"] == (o[id]["classification"] == "fixture-write")
            and row["offline_examples"] == "native-shape-only",
            id + " fixture classification",
        )
    for row in [*actual_c.values(), *actual_o.values()]:
        check(
            row["live_enabled"] is False
            and all(
                row[k] == "not-run"
                for k in ("provider_positive", "provider_negative", "provider_parity")
            ),
            row["id"] + " unsupported provider outcome",
        )
    check(
        matrix["scope"] == "sandbox-acceptance-planning-and-local-fixture-only", "scope"
    )
    check(
        all(
            matrix[x] is False
            for x in (
                "provider_authorized",
                "provider_acceptance_verified",
                "live_dispatch_enabled",
            )
        ),
        "provider gate opened",
    )
    check(
        matrix["performance"]
        == {
            "scope": "local-loopback-only",
            "workers": [1, 4, 8, 16],
            "provider_load_authorized": False,
        },
        "performance target",
    )
    check(len(matrix["required_provider_evidence"]) == 7, "provider evidence checklist")
    print(
        "Phase 5: 22 catalog IDs, 23 OSCU operations, nine runtimes; actual provider acceptance not run."
    )
    if args.require_provider:
        raise SystemExit(
            "BLOCKED: official subscription/context, schemas, real acceptance, and release approval are mandatory."
        )


if __name__ == "__main__":
    main()
