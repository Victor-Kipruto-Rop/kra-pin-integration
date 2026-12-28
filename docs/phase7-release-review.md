# Phase 7: release review and controlled promotion plan

**Decision (2026-12-28): NO-GO for merge or deployment.** Local preparation is not production approval. The observed candidate was draft [PR #24](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/pull/24), commit `0fe596d15cd4c3dc032a66456d3dc4f165492659`, tree `0f41ac68e4c665cf3664da092aebdfbcf9cb03b3`, against main `907dda273cf0fd2012704f0f4f07d6e2c794898b`. The subsequent Phase 7 update adds review/test tooling and the patched pytest minimum; it does not enable any service. All earlier evidence must be rechecked against the exact proposed release revision.

## Final PR review

GitHub reported 16 open PRs and mergeability against their respective bases at review time. That field is not a security, CI or integration approval. The 15 other PRs are reviewed against the Phase 6 tree, not assumed safe because of that field.

| PR | What it changes | Disposition |
|---|---|---|
| #24 | Nine-language hardened candidate | Keep as draft, sole integration candidate until mandatory evidence is complete. |
| #16 | Earlier seven-language OSCU SDK/infrastructure | 96 changed paths, 79 overlap #24; 64 conflict paths in an actual local merge-tree simulation of the exact Phase 6 tree with the legacy head. See [reconciliation](pr16-reconciliation.md). Preserve reviewed compatible work; do not restore the earlier auto-run workflows/live dispatch, automatically merge, or erase the source branch. |
| #23 | Spring Boot 4.2.1 | Already incorporated with the required Spring MVC/Jackson migration and local tests. Pom-only merge is obsolete. |
| #22 | TypeScript 7.1.2 | Defer until compatibility with current compiler, strict build, generated JS parity and lock is independently verified. |
| #21 | Node types 26.6.12 | Defer: the tested runtime is Node 24 with its matching type lock. |
| #20 | PHPUnit 13.5 | Defer: separately verify PHP runtime support, lock resolution and test-suite migration. Current verified lock is PHPUnit 11.5.58. |
| #15 | setup-go v7 | Candidate pins reviewed v7 commit and Go 1.26.12. Do not replace the hardened workflow with old tag and compiler settings. |
| #14 | setup-java v6 | Candidate pins reviewed v6 commit and Java 21. Preserve the exact workflow. |
| #11 | setup-node v7 | Candidate pins reviewed v7 commit and Node 24.24.0. Preserve locked installs. |
| #7 | pytest 9.2.0 minimum | All three hash locks already resolve 9.2.0; Phase 7 aligns the unlocked dependency floor to that exact minimum. |
| #6 | pytest-asyncio >=1.4.1 | Existing requirement floor and locked dependency resolution meet it. |
| #5 | Uvicorn >=0.54.0 | Existing requirement floor meets it. |
| #4 | FastAPI >=0.162.0 | Existing requirement floor meets it. |
| #3 | Ruff >=0.17.3 | Existing requirement floor meets it. |
| #2 | setup-python v7 | Candidate pins reviewed v7 commit with runtime-specific hash locks. |
| #1 | checkout v7 | Candidate pins reviewed v7 commit. |

All 14 single-file dependency PRs overlap a changed file in #24. Eleven are substantively incorporated or superseded by the reviewed lock/upgrade (including the pytest minimum adjustment); three require separate compatibility/security work. The legacy draft also has 17 non-overlapping paths, including an automatic OSCU sandbox workflow and related execution/evidence scripts. Absence of a filename conflict would **not** make those safe to add. Do not close, rebase, or merge competing PRs automatically. Recheck all refs and patch dispositions after any candidate change.

## Exact hosted and provider evidence

Five pull-request workflows at the observed Phase 6 head ended without recorded steps in any of their 25 jobs:

- [CI](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52234115061)
- [Multi-language CI](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52234115886)
- [Container and Secret Security](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52234115118)
- [Native PostgreSQL fixture conformance](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52234115162)
- [Operational rehearsal](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52234115168)

The cause was not established. No hosted pass, runtime image build, scan or registry digest is claimed. The nine runtime images have no verified release artifact identifiers. Restore CI or use a separately approved dedicated runner, retain exact artifact evidence, then require full hosted checks before promotion. There was no confirmed answer to the already-submitted sandbox-window inquiry at review time. No provider call was repeated.

## Tested local refusal, not release activation

- The existing shared HTTP harness ran all nine public runtime implementations again: 682 mock route checks, 22 catalog IDs, zero provider requests.
- The release-denial harness runs a successful sandbox/mock readiness baseline, then selects production with mock true and false, using fresh synthetic proxy key scopes and no provider credentials. All 27 cases passed: nine readiness baselines and 18 denials (16 explicit startup rejections and two PHP HTTP 503 configuration rejections). It probes only local health and rejects unrelated exit messages, unexpected successful listeners and redirects. It does not simulate live authorization.
- Integrated refusal regression into normal shared contract execution; it is expected to run for all nine languages in future CI. The explicit fixture vs provider boundary is preserved.
- Python 3.10/3.11/3.12 locked test environments all use pytest 9.2.0. No hash-lock contents or runtime package versions changed.
- The non-executable [release evidence record](../ops/phase7-release.example.json) lists nine mandatory review gates and exact artifact evidence fields for nine runtimes, all deliberately unverified. Seven record test groups reject forged status, missing gates/images, populated placeholders, bad schema, duplicate JSON fields and attempts to require release. Two additional harness tests reject an unrelated startup failure and a permissive fake production listener. It cannot authorize startup or deployment.
- Phase 5 provider-required, Phase 6 deployment-required and Phase 7 release-required checks all deny acceptance. Use `make validate` for static inventories and `python3 -m unittest discover -s scripts/tests -p "test_phase7_*.py"` for the release template.

## Ordered release gates and evidence owners

| Gate | Evidence required before advancing | Responsible reviewer |
|---|---|---|
| #25–28 Build/security | Successful required CI jobs at exact candidate; nine immutable image builds, image ID/digest/platform, dependency and OS scans, SBOMs, full security review, no unresolved blocking findings; exact PR disposition | Engineering/security |
| #29–32 Contracts | Current official versioned request/response schemas, service scope and subscribing app, method/path and reviewed business/error codes; independently verified adapters | KRA + engineering |
| #33–37 Authority/state | Actual tenant/subject/device/branch authority, consent/legal basis, durable shared state, credential revocation and audited provider-aware outcome reconciliation; unknown effects held | Security + engineering |
| #38–40 OSCU | Named integrator and approved device/context, current separate simulation and automated-test rules, genuine TIS evidence and applicable provider certification | KRA + integrator |
| #41–43 Actual sandbox | Authorized positive/negative results for every intended service/runtime pair, verified field semantics and recovery, approved limits for any provider load testing | KRA + QA |
| #44–47 Operations/privacy | Dedicated staging and production boundary, registry/TLS/egress, least privilege/secret store, monitored recovery, off-host encrypted backup and actual image rollback rehearsal; legal and privacy acceptance | Operations + privacy/legal |
| #48 Production approval | Written KRA approval specifying actual service scopes, integrator/device where relevant and production environment | KRA |
| #49 Final review | Independent review of exact commit and image digests, PR closure/merge decisions, release notes and rollback evidence | Release reviewer |
| #50 Deployment | Explicit owner approval; controlled deployment, smoke, acceptance and monitoring evidence | Owner + operations |

Evidence must name the exact release commit, dates, approved scope, artifact references, reviewer and verification outcome. A checklist, screenshot, placeholder or credential alone is insufficient. Do not put secrets, customer PINs, device secrets, or unredacted response data in GitHub. No evidence can be transferred between scopes, test cycles or candidate revisions by assumption.

## Controlled rollout and rollback (planning only; none performed)

1. Freeze release scope and pin candidate plus reviewed base and all image digests. Recheck conflicting PRs, exact CI, provider and privacy evidence. Final review records intended permitted operations and explicit excluded operations. If any gate remains missing, stop.
2. In a dedicated authorized staging environment, build/scan and deploy immutable images, exercise migration/recovery, approved sandbox acceptance for the actual allowed services, least-privilege secret rotation, network egress policy, TLS, signed/confirmed alert delivery and off-host encrypted restore. Verify health and dependency measurements against published acceptance thresholds approved for that environment.
3. Obtain final KRA approval and separate owner approval of merge and deployment plan, artifact IDs, traffic scope, monitoring thresholds, rollback target and communications. A production approval is not a reason to skip staging or authorization.
4. Merge only the reviewed candidate after successful required checks and fresh ref verification. Rebuild/reverify if resulting merge changes source or artifacts; no tag-based release substitution. Start production with traffic denied, perform reviewed migration and backup checkpoint, validate TLS/identity and dependency readiness. Do not enable any taxpayer operation until the approved control-plane, scope and provider checks pass.
5. Use limited approved read-only smoke and monitor real authorized behavior before incremental activation; write services require independent permission and unknown-effect reconciliation. No blind replay, broad live load test, or unapproved taxpayer read. Monitor provider failures, security denials, unknown reservations, quotas, latency, readiness and delivery.
6. Stop on unexpected authorization, evidence mismatch, dependency loss, uncertain writes, provider failures beyond approved thresholds, failed monitoring or recovery. Hold dispatch and preserve audit and idempotency records. Restore last verified immutable image/configuration only after confirming migration compatibility; never roll back state past an acknowledged or uncertain provider effect without independent reconciliation. Reconcile and verify current authority before resuming; do not auto-release stale reservations.
7. Save the reviewed change and operational evidence, verify post-release scope and alert delivery, close issues only on evidence. If no scoped service is approved, remain disabled.

No release, deployment, production credentials, taxpayer operations, provider certification or closing of issues is authorized by these documents.

Subsequent [Phase 1 supply-chain follow-up](phase1-supply-chain-follow-up.md) confirms the hosted billing lock, evaluates all three deferred major dependency changes, adopts tested TypeScript 7 with Node 24 types, and records actual upstream OS scan findings and candidate patches. This historical review is not superseded as a production approval; no release gate has been skipped.
