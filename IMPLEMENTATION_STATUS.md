# Implementation status

## Hardening and backend expansion (December 2026)

- Nine independent runtimes now include Python, Go, Java, JavaScript, TypeScript, PHP, Ruby, Rust and C#/.NET.
- Catalog validation, TypeScript strict compilation, Python lint and per-runtime security regressions are addressed in this candidate.
- No unverified real taxpayer reads or mutations are dispatched. Scoped sandbox authorization metadata remains available in the original seven runtimes; Rust and .NET are mock-only.
- Strict consent/data minimization, API key scopes, bounded input, no-store responses and no raw upstream record caching. Python OSCU acceptance binds context to an atomic request journal and treats uncertain outcomes as unsafe for retry.
- All nine native fixture adapters execute the same PostgreSQL authorization, quota, reservation and completion functions against a disposable local cluster. Cross-runtime idempotency, revocation, outage and crash recovery are tested; no real provider is contacted.
- All nine protected catalog HTTP fixture flows use native state controls before a separate authenticated synthetic effect listener, with server-derived HMAC and crash/recovery testing. Real KRA dispatch remains disabled.
- Shared synthetic HTTP test harness exercises all catalog IDs, consent, authentication, idempotency header validation and fail-closed response semantics. Runtime-specific mock legacy routes are tested where present.
- Python and Node dependency locks, Rust Cargo.lock, container definitions and CI jobs added/updated. PHP/Ruby/Java dependency and container scan evidence remains a release gate.

- Phase 4: 23 OSCU method/path/header sets reviewed against the official public collection. All nine SDKs exercised redacted example shapes; no provider response examples or actual certification.
- Phase 5: 57 shared token vectors exercised in eight SDKs plus Python async, Rust remains pre-issued context only. 682 normal mock checks and two 342-call bounded HTTP fixture acceptance runs passed.
- Phase 6: isolated mock bundle/Compose validation, TLS and credential isolation, nine-runtime redacted liveness, actual local Prometheus rule evaluation, four encrypted distinct-cluster restore/hold drills, and a Kenya compliance checklist. Actual staging/prod infrastructure, alert delivery, off-host recovery and legal approval are not yet established.

- Phase 7: final local release review, 16 open PR dispositions, 682 repeated local mock checks, 27 public runtime readiness/denial cases, blocked release evidence template and tested refusal. Actual release remains blocked.

No real KRA requests or taxpayer data were used to verify this candidate. Actual hosted CI, container scanning, approved KRA service contracts and sandbox/certification acceptance, production authority and operational/legal requirements remain open. See [feature parity](FEATURE_PARITY.md) and [production readiness](PRODUCTION_READINESS.md).

Subsequent Phase 1 follow-up: actual upstream OS scans and compiler compatibility work are recorded in [the supply-chain review](docs/phase1-supply-chain-follow-up.md). Hosted CI billing lock, final container builds/scans and actual patched OS acceptance remain blocking; verified Python Alpine and Rust replacement bases prepared.
