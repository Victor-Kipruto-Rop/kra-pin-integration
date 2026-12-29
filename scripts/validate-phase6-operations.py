#!/usr/bin/env python3
"""Check operational readiness records; do not authorize deployment."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "isolated_host_and_registry",
    "reviewed_image_digest_and_scan_per_runtime",
    "approved_kra_subscription_and_release",
    "reviewed_tls_and_egress_policy",
    "approved_secrets_store_and_key_rotation",
    "verified_tenant_authority_and_persistence",
    "provider_safe_reconciliation",
    "approved_retention_and_privacy_review",
    "encrypted_off_host_backup_and_recovery",
    "verified_monitoring_and_on_call",
    "owner_approved_deployment_and_rollback",
}


def nonduplicate(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = val
    return result


def load(name):
    return json.loads((ROOT / name).read_text(), object_pairs_hook=nonduplicate)


def check(condition, label):
    if not condition:
        raise SystemExit("Phase6 gate rejected: " + label)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--require-deployment", action="store_true")
    args = p.parse_args()
    prod = load("ops/phase6-production.example.json")
    check(
        set(prod)
        == {
            "schema_version",
            "mode",
            "live_enabled",
            "deploy_allowed",
            "purpose",
            "required_evidence",
        },
        "unexpected production configuration fields",
    )
    check(
        prod["schema_version"] == 1 and prod["mode"] == "production",
        "production record schema",
    )
    check(
        prod["live_enabled"] is False and prod["deploy_allowed"] is False,
        "production activation not authorized",
    )
    evidence = prod["required_evidence"]
    check(
        set(evidence) == EXPECTED and all(v is None for v in evidence.values()),
        "unverified production evidence claimed",
    )
    p5 = load("contracts/phase5-service-acceptance.json")
    check(
        p5["live_dispatch_enabled"] is False
        and p5["provider_acceptance_verified"] is False,
        "provider release gate",
    )
    tool = load("ops/prometheus/tool-lock.json")
    check(
        tool["version"] == "3.17.0"
        and tool["platform"] == "linux-amd64"
        and tool["archive_sha256"]
        == "9a73a05033c76ccec9dba2285eabdd897d347186908fa79417356f915fdb9427",
        "monitor tooling identity",
    )
    compose_tool = load("ops/compose-tool-lock.json")
    check(
        compose_tool["version"] == "5.8.1"
        and compose_tool["binary_sha256"]
        == "cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359",
        "Compose configuration tool identity",
    )
    for file in (
        "ops/requirements-recovery-linux-x86_64-py312.lock",
        "ops/prometheus/phase6-local-alerts.yml",
        "ops/prometheus/phase6-local-alerts.test.yml",
        "scripts/render-phase6-sandbox.py",
        "scripts/phase6-monitor.py",
        "scripts/run-phase6-recovery.py",
        "scripts/run-phase6-tls.py",
        "scripts/run-phase6-key-isolation.py",
        "scripts/run-phase6-prometheus.py",
    ):
        check((ROOT / file).is_file(), "required local operation file missing")
    print(
        "Phase 6 operational fixtures and 11 unverified deployment prerequisites identified; production blocked."
    )
    if args.require_deployment:
        raise SystemExit(
            "BLOCKED: actual isolated infrastructure, provider and security gates, and owner release approval required."
        )


if __name__ == "__main__":
    main()
