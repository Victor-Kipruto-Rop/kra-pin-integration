# Ordered KRA integration release checklist

Do not promote the candidate until every applicable mandatory gate has evidence. Offline preparation at later phases is allowed; it does not satisfy blocked earlier gates.

## Phase 1 — Build and verification
- [x] Reconcile compatible OSCU fixture work and retain fail-closed guards; nine runtimes and 22 catalog IDs, 23 OSCU inventory entries.
- [x] Local unit/fixture and shared loopback mock tests, including PHP full PHPUnit and real Redis restart tests.
- [x] Reproducible tested locks for Python, Node, PHP, Ruby, Rust; published Java packaged graph and verified Go tooling.
- [x] Address identified dependency advisories; repeat local scans as recorded in VERIFICATION.md.
- [x] Secret scan current source tree (no broad exclusions).
- [x] Verify immutable upstream base image manifests/configs, 14 actual upstream OS scans and OS-only SBOMs; replace old Rust builder/runtime and Python base; review TypeScript/PHP/Node dependency compatibility and add fixable patch floors. [Follow-up](docs/phase1-supply-chain-follow-up.md).
- [ ] Confirm actual patch package versions inside built images, resolve or independently review all blocking findings (the selected upstream bases have 35 fixable HIGH and five UNKNOWN, not yet verified patched) and complete final plus builder-stage scans/SBOMs.
- [ ] Exact hosted CI success; build all nine container images and scan exact image IDs/platform and upstream OS/runtime layers.
- [ ] Finish exact release security review including framework, build/test/plugin and image dependency evidence.

## Phase 2 — Official contracts
- [x] Locate all 22 official public catalog documentation pages; record observed endpoints, conflicts and multi-operation distinctions in docs/public-contract-discovery.md.
- [x] Review 21 non-OSCU public field examples and separate OSCU collection guide; maintain redacted evidence for all 22 catalog IDs and record contradictions.
- [x] Implement three strictly offline projections with 52 portable synthetic vectors across all nine language templates; preserve deny-by-default for other services. No production adapter is enabled.
- [ ] Review complete versioned request/response schemas and semantic success/failure codes; confirm conflicting VAT/TCC descriptions, exact subscriptions and scopes with KRA.
- [ ] Implement vetted per-operation request/response projection and cross-language contracts, preserving the deny-by-default gate until approved.

## Phase 3 — Authorization and state
- [x] Prepare scoped proxy policy, redacted errors, strict consent and Redis digest-only atomic reservation/rate-limit fixture.
- [x] Exercise isolated durable SQLite authorization through mock HTTP; PostgreSQL reference migration with separate function roles, atomic reservation, quota, credential rotation and restart; real Redis restart tests. See docs/phase3-state-reference.md.
- [x] All nine language-native PostgreSQL fixture integrations and one-cluster cross-runtime conformance, including audited confirmed-abandoned pending review, no automatic replay and restart. See docs/phase3-nine-runtime-integration.md.
- [x] All nine isolated protected HTTP fixture flows with server-derived HMAC, shared PostgreSQL state, separate synthetic effect sink, actual worker crashes, reviewed abandonment and cross-runtime replay denial. See docs/phase3-protected-http.md.
- [ ] Connect trusted production HTTP dispatch to approved shared persistence/authority, with secure configuration and provider-aware recovery, across all nine runtimes.
- [ ] Verify authenticated taxpayer/device/branch authority; real consent/legal basis and audit trail; key rotation/revocation; distributed state persistence and restore tests with approved retention and reconciliation policies.
- [ ] Build idempotency integration with official response/outcome lookup and safe retry rules for actual mutations. No automatic uncertain replay.

## Phase 4 — OSCU
- [x] Nine fixture SDK/inventory parity; documented ordinary simulation vs GavaConnect automated testing separation.
- [x] Download current official automated-testing collection, verify all 23 method/path/active-header sets and compare the current guide to OSCU/TIS v2.0 PDF references. Record source fingerprints and unresolved differences.
- [x] Verify all 23 redacted example payloads and 11 provisional mutation paths across nine native fixture SDKs. See docs/phase4-oscu-contract-review.md.
- [ ] Obtain current simulation collection and applicable validation rules, complete versioned request/response schemas and verified error/mutation/outcome semantics.
- [ ] Establish approved integrator/business type, device/tenant/branch/test context and valid cycle; actual sandbox tests, genuine TIS artifacts, KRA review and applicable certification. No real services enabled.

## Phase 5 — Sandbox acceptance
- [x] Local mock catalog route checks across nine runtimes (22 catalog IDs), native synthetic token lifecycle checks and explicit missing/invalid token denial without retry.
- [x] Bounded nine-runtime local HTTP acceptance (342 requests per run, two runs) with concurrency, quotas, expiry, idempotence, two-tenant isolation and unknown-effect recovery; repeated native state/recovery suite. See docs/phase5-sandbox-acceptance.md.
- [x] Explicit 22-service/23-OSCU acceptance matrix with all actual provider outcomes not-run. Separate evidence requirements for actual supported runtime/service pairs and TIS cycles.
- [ ] Authorized actual provider sandbox positive/negative acceptance for each permitted service/runtime, verified scopes and genuine evidence; separately approved provider performance testing if applicable. Actual tests and certification remain blocked.

## Phase 6 — Operational readiness
- [x] Separate static private mock staging bundles with isolated networks/loopback ports, explicit no-pull images, synthetic scoped credentials and deny-by-default production record; 22 isolation tests and two official Compose CLI config checks.
- [x] Local TLS and synthetic credential lifecycle rehearsal; nine-runtime redacted liveness; Prometheus stale/missing/failed rules and actual local scrape/recovery tests.
- [x] Four disposable authenticated encrypted PostgreSQL backup/distinct restore rehearsals (41 checks each); restore stays held on post-checkpoint effect/revocation gaps.
- [x] Kenyan privacy/legal checklist and operational risk review documented; actual compliance decision and release approval not assumed.
- [ ] Approve and provision real separate staging/prod infrastructure; verify exact containers, firewall/egress, TLS gateway, live secret-store rotation, operational security and on-call alert delivery; durable off-host backup and measured recovery/image rollback evidence; actual privacy/legal review and approval.

## Phase 7 — Production release
- [x] Review all 16 open PRs against the Phase 6 candidate; record 64 conflicting paths in legacy PR #16 and targeted dependency dispositions. Keep all PRs open and unchanged except the review candidate.
- [x] Re-run 682 public mock checks and 27 local runtime startup/denial cases; add fail-closed release record, nine automated test groups and reviewed rollout/rollback runbook.
- [ ] Resolve all outstanding earlier gates, including exact candidate hosted CI, nine image scans/SBOMs, KRA sandbox/OSCU evidence and operational/legal acceptance.
- [ ] Obtain KRA written production approval for the intended services, integrator and deployment context.
- [ ] Independently review exact candidate and immutable artifacts, reconcile PRs safely, and obtain separate owner approval for merge and controlled deployment.
- [ ] Perform approved staging-first rollout, verified production read-only smoke and monitored activation; retain rollback and unknown-effect reconciliation evidence.
- Production remains denied. See [Phase 7 release review](docs/phase7-release-review.md).
