# KRA integration production-template implementation plan

This plan governs nine independently deployable backends (Python, JavaScript,
TypeScript, Go, Java, PHP, Ruby, Rust and C#/.NET). They share a contract and
security semantics, not runtime dependence on Python. The project is unofficial;
do not confuse local fixture behavior with KRA approval or certification.

## Architecture

```text
client -> authenticated service -> scoped subject/device/branch grant
       -> purpose-bound authority/consent -> quota + atomic mutation reservation
       -> verified adapter -> authorized KRA endpoint
       -> validated minimized response -> audit + operational telemetry
```

Each template must have configuration and secret validation, documented service
adapters, validation, security/persistence abstractions, health/readiness, tests,
a non-root locked runtime image, and setup/incident/rollback instructions.
Share versioned contracts, operation classifications, test vectors, migration
semantics and operational runbooks. Never transfer a real API key to a browser.

## Ordered acceptance gates

| Phase | Issues | Must demonstrate |
| --- | --- | --- |
| 01 Build/security | #25–28 | Successful exact-head hosted CI; all nine runtime/container builds, OS and build dependency scans, SBOM, security reviews and overlapping PR resolution |
| 02 Official API contracts | #29–32 | Versioned specifications, scoped subscriptions and actual method/path, response codes, field constraints and nine-language projection conformance for intended operations; no guessed APIs |
| 03 Authorization/state | #33–37 | Authenticated tenant/subject/device/branch grants, verifiable legal basis and consent, credential lifecycle, audit, durable shared atomic quota/idempotency and independently justified reconciliation |
| 04 eTIMS OSCU | #38–40 | Verified operation schemas/classifications, approved separate simulation and automated-test contexts, real synthetic testing and applicable certification |
| 05 Sandbox acceptance | #41–43 | Positive and negative provider cases per subscribed operation/language, bounded concurrency, token expiry, network failure and ambiguous-outcome recovery |
| 06 Operations | #44–47 | Separate staging and production configuration, least privilege and TLS, telemetry, alerting, redaction, backups/restores and rollback rehearsal, privacy/legal and operational security review |
| 07 Production release | #48–50 | KRA production approval, exact artifact evidence, owner-approved merge and deployment, production smoke checks and monitored rollout |

## Checklist and release evidence

Use the [ordered release checklist](RELEASE_CHECKLIST.md), [verification record](VERIFICATION.md)
and repository milestones/issues for current evidence. Later offline work may
proceed while external acceptance is blocked, but it cannot close an earlier
mandatory gate or enable a real service. Test failures, missing evidence and
provider ambiguities block promotion; resolve them explicitly rather than
weakening tests.

Mutation state is conservative: a request must obtain a durable reservation
before dispatch. Pending/unknown outcomes are not replayed. A later independently
verified outcome may be recorded without granting automatic permission to
resubmit. Backups predating upstream effects require separate reconciliation
before resuming writes. No key rotation, redeployment or queue retry may erase
that boundary.

No production switch or live taxpayer operation is enabled by this plan.

Phase 7 local review and rehearsal are recorded in [the release review](docs/phase7-release-review.md). Resolve all outstanding mandatory evidence in that order; the template contains no approval or deployment credentials.
