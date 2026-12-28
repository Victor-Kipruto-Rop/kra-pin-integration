# PR #16 reconciliation and dependency review

The legacy OSCU PR #16 head d6c291a7c51ff03b45e771aba248a783499c6f77 and hardening PR #24 head a5c8761a6012a5d9d8e31212e7c2e1f64007a587 share a historical merge base. A read-only merge-tree analysis found 33 conflicts. Rather than blindly merge legacy code and re-enable unverified real taxpayer calls, the updated candidate preserves the #24 fail-closed policy and selectively incorporates compatible work from #16.

| Legacy scope | Disposition |
|---|---|
| 23 OSCU manifests, seven SDKs and fixture tests | Adopted and hardened for fixture-only execution; new Rust/.NET fixture parity brings total to nine |
| OSCU OpenAPI inventory and validator | Adopted; validator checks canonical/packaged/nine-SDK parity |
| Shared Redis state proposal | Reimplemented digest/state-only reservations with no TTL on pending/unknown, atomic transitions and shared server-time rate quotas; real local Redis AOF restart acceptance. No raw response persistence; public API has no real mutation path. Legacy expiring pending records and auto-release are not safe defaults. |
| Local CI, Makefile, docs, LF policy | Adapted to nine runtimes, exact lock installs and no silent missing-runtime skips |
| Legacy live catalog dispatch, automatic provider execution workflow, probe/auto-loaded credentials, redacted real-run evidence tooling | Deliberately excluded pending verified current official contracts, subject-level authorization and approved test resources. No real provider requests or secret-bearing fixture publishing. |
| Existing HTTP routers/security, CI and README | Retain reviewed #24 behavior; strengthen rather than overwrite. |

No claim that PR #16 itself is merged or that production capability was preserved/enabled. Its source branch and history remain available for review. The updated candidate replaces unsafe public dispatch with explicitly gated fixture preparation. Review before closing the superseded draft.

## Dependency PR review

- Updated application Python floors where compatible, generated separate hash-locked Python 3.10 legacy compatibility, 3.11 and 3.12 dev resolutions; fixed pytest advisory by upgrading to 9.2.0. Python 3.10 is compatibility evidence only, not a recommended production runtime.
- Java Spring Boot major upgrade to 4.2.1 is independently tested with Spring MVC/Jackson migration; see Java runtime OSV audit note. Do not separately merge the old Dependabot pom-only PR.
- Node 24 LTS migration, matching Node type lock and TypeScript 5.9.3; do not blindly merge TypeScript 7 or Node 26 types changes.
- PHP Composer lock remains PHPUnit 11.5.58 verified; defer a major test-framework bump absent independent compatibility validation. Ruby lock, Rust patches, supported Go compiler and pinned Actions commits reviewed. No unrelated old dependency PR was merged or closed here.
- All nine image builds and scans, runner compatibility/hosted CI, full dependency/build/runtime security evidence remain separate gates.
