# OSCU contract acceptance: synthetic preparation only

The [official GavaConnect automated-testing guide](https://developer.go.ke/apis/KRA-ETIMS-SBX) distinguishes its automated testing host (`https://sbx.kra.go.ke/etims-oscu/api/v1/{service}`) from the ordinary taxpayer simulation host (`https://etims-api-sbx.kra.go.ke/{service}`). The automated testing flow uses test-engine-issued credentials/context, not ordinary simulation credentials. The current official automated-testing collection was downloaded and all 23 exact paths, methods and active context headers matched the inventory. It contains no response examples; classifications remain provisional and live behavior is unverified. See the [Phase 4 crosswalk and remaining gates](phase4-oscu-contract-review.md). The [official system integration requirements](https://www.kra.go.ke/business/etims-electronic-tax-invoice-management-system/learn-about-etims/etims-system-to-system-integration) establish a separate testing/certification process.

## Synthetic preparation

1. Run python scripts/validate-oscu-contract.py; this compares canonical, bundled and nine SDK manifests and operation inventory.
2. Use only explicit local synthetic transport callbacks (Python MockTransport; Go SyntheticTransport; JS/TS explicit fake fetch; PHP/Ruby fixture callback; Java package-private injected HTTP mock). External network transport is not enabled by default. No OSCU routes are exposed from the public API for real requests; Rust and .NET implement fixture-only OSCU SDKs with no network transport.
3. Run the complete local test suite (make tests), including idempotency context/unknown outcome and Redis restart fixtures. These are not actual KRA calls.
4. Never automatically retry uncertain mutation outcomes; non-2xx, transport interruption, malformed or empty success cannot establish a completed taxpayer operation. Reconciliation must be based on the official provider's independent outcome query/semantics.

## Before enabling any real operation

- Obtain current official KRA product and exact host/method/path/contract provenance, required headers and scope, request and response schemas, supported error semantics, and applicable certification requirements.
- Establish approved synthetic tenant, branch, device identity and tester authority; do not publish credentials or raw records. Confirm the known malformed example property "isr ccCd" with KRA; do not guess its correction.
- Approve a dedicated sandbox environment with shared durable reservations, bounded rate/egress, verified encrypted secrets, redacted evidence and review controls. Preserve unknown outcomes until authoritative reconciliation. Do not enable a mutation simply by providing headers or a flag.
- Run authorized provider acceptance separately; no existing CI workflow can execute actual KRA taxpayer operations. Record reviewed source SHA, spec version, scope, redacted result and applicable approval reference. Production remains blocked until all gates close.
