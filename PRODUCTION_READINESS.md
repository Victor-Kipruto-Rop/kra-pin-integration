# Production readiness assessment

**Not production-ready.** The templates intentionally reject production startup and all real taxpayer operations. Scoped sandbox authorization metadata is the only non-mock network operation exposed by the original seven runtimes. Rust and .NET are offline only. Never deploy unverified taxpayer services or enable write traffic by removing safety gates.

| Gate | Acceptance evidence still required |
|---|---|
| All runtime builds and containers | Exact dependency locks, builds/tests in every supported environment, container/secret/SAST/dependency scans, hosted CI |
| Official contracts | Current official KRA method/path, versioned request and response schemas, exact result/error semantics, scopes and mutability for each enabled service |
| Taxpayer authorization | Individually scoped credentials, verified caller authority for each taxpayer/branch/operation, audit trail and revocable grants; scope alone is insufficient |
| Sandbox | Authorized real test data; recorded successful and negative cases without sensitive data, mapped error/timeouts and response-field evidence |
| Mutations | Shared durable atomic operation reservation, payload/context binding, independently verified unknown-outcome reconciliation, retention/cleanup, safe retry rules |
| Privacy | Lawful processing, verifiable consent where applicable, minimal response projections, retention, access and deletion mechanisms, privacy/legal review |
| Operations | TLS/private ingress, bounded network resources, secret lifecycle, shared rate limiting, incident response, observability, recovery and tested rollback |
| eTIMS | Separate approved OSCU contracts, device/tenant authorization, actual sandbox testing and KRA certification |
| Production | Explicit KRA approval, approved deployment manifest, exact artifact evidence, owner approval and monitored rollout |

The Python SQLite journal and durable fixture authority, and the PostgreSQL and Redis transaction references, are local synthetic acceptance components only. [Phase 3 reference and boundaries](docs/phase3-state-reference.md). It atomically reserves a keyed digest, binds the payload and context digest, stores minimal state and treats pending/unknown outcomes as non-retryable. It is not a deployed multi-replica shared database or an upstream idempotency guarantee. Actual writes remain denied across templates. Read-only HTTP mock tests and token metadata do not verify taxpayer lookup or filing.

[Phase 5 local acceptance](docs/phase5-sandbox-acceptance.md) passes nine mock runtime and shared state tests, but real provider positive/negative outcomes and separate eTIMS certification remain unavailable. The provider-required matrix command fails closed. [Phase 6 operations](docs/phase6-operational-readiness.md) contains tested local isolation, TLS, redacted monitoring and authenticated restore fixtures. Actual infrastructure, off-host backup/rollback, legal review and production monitoring remain unverified. Run the shared loopback contract and individual tests, then reconcile the readiness record against exact hosted test evidence. `scripts/validate-production-config.py` deliberately rejects all current production configurations; its diagnostics help identify incomplete mapping configuration but cannot certify a release. See the [official KRA GavaConnect guidance](https://www.kra.go.ke/component/knowledge_base/category/13) and [OSCU certification requirements](https://www.kra.go.ke/business/etims-electronic-tax-invoice-management-system/learn-about-etims/etims-system-to-system-integration).

[Phase 7 release review](docs/phase7-release-review.md) records the actual PR overlap, hosted workflow blockers, fresh nine-runtime refusal regression and staged rollout/rollback criteria. The [release evidence template](ops/phase7-release.example.json) is not executable; `python scripts/validate-phase7-release.py --require-release` intentionally exits nonzero. No local result is a KRA production approval.

[Phase 1 follow-up](docs/phase1-supply-chain-follow-up.md) confirms GitHub's account billing lock and actual upstream OS findings. The older Python and Rust bases have been replaced in the candidate by locally tested alternatives; all 35 selected upstream HIGH package findings have listed fixes, but actual patched image results remain unverified. New immutable base pins and build patch floors are not equivalent to verified image remediation. Do not ignore unresolved findings or enable production.
