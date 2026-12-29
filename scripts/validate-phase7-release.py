#!/usr/bin/env python3
"""Validate the deliberately blocked evidence template; never authorize a release."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIMES = {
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
GATES = {
    "hosted_ci_and_full_security_review",
    "approved_service_subscriptions_and_versioned_contracts",
    "authorized_subjects_consent_and_durable_provider_dispatch",
    "oscu_scope_device_and_certification",
    "actual_provider_sandbox_acceptance",
    "isolated_operational_and_legal_acceptance",
    "kra_production_approval",
    "independent_final_review_and_pr_resolution",
    "owner_merge_and_deployment_approval",
}
IMAGE_FIELDS = {
    "digest",
    "platform",
    "build_evidence",
    "scan_evidence",
    "sbom_evidence",
}


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate evidence field")
        value[key] = item
    return value


def require(condition):
    if not condition:
        raise ValueError("Invalid or unsupported release evidence template")


def validate(record):
    require(type(record) is dict)
    require(
        set(record)
        == {
            "schema_version",
            "purpose",
            "release_allowed",
            "candidate_commit",
            "reviewed_base_commit",
            "gate_evidence",
            "images",
            "approved_service_ids",
            "approved_oscu_operation_ids",
            "rollout_plan_evidence",
            "rollback_rehearsal_evidence",
        }
    )
    require(type(record["schema_version"]) is int and record["schema_version"] == 1)
    require(
        record["purpose"]
        == "Non-executable release evidence checklist; no production secrets or taxpayer data."
    )
    require(record["release_allowed"] is False)
    for field in (
        "candidate_commit",
        "reviewed_base_commit",
        "rollout_plan_evidence",
        "rollback_rehearsal_evidence",
    ):
        require(record[field] is None)
    require(
        record["approved_service_ids"] == []
        and record["approved_oscu_operation_ids"] == []
    )
    gates = record["gate_evidence"]
    require(
        type(gates) is dict
        and set(gates) == GATES
        and all(v is None for v in gates.values())
    )
    images = record["images"]
    require(type(images) is dict and set(images) == RUNTIMES)
    for evidence in images.values():
        require(
            type(evidence) is dict
            and set(evidence) == IMAGE_FIELDS
            and all(v is None for v in evidence.values())
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-release", action="store_true")
    args = parser.parse_args()
    try:
        record = json.loads(
            (ROOT / "ops/phase7-release.example.json").read_text(),
            object_pairs_hook=unique_object,
        )
        validate(record)
    except (OSError, ValueError, TypeError):
        raise SystemExit("BLOCKED: invalid or unsupported release record") from None
    print(
        "Phase 7: nine unverified release gates and nine unbuilt/unverified image evidence entries; release blocked."
    )
    if args.require_release:
        raise SystemExit(
            "BLOCKED: mandatory release approval and independently verified evidence are absent."
        )


if __name__ == "__main__":
    main()
