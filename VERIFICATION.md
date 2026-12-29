# Local hardening verification — December 28, 2026

Candidate based on main `907dda273cf0fd2012704f0f4f07d6e2c794898b`.

| Runtime | Actual local verification |
|---|---|
| Python 3.12.16 | Fresh hash-locked dependency sync, Ruff passes, 65 pytest cases, shared 22-ID mock HTTP contract and legacy PIN/ID |
| Go 1.22.12 | 10 tests with race detector, go vet, build, shared mock HTTP contract |
| Java 21 | Maven package, 11 tests, packaged Spring Boot local HTTP smoke and shared mock HTTP contract |
| JavaScript | 9 Node tests and shared mock HTTP contract, legacy PIN/ID |
| TypeScript | Strict tsc build and 9 Node tests, shared mock HTTP contract, legacy PIN/ID |
| PHP 8.4.27 | PHP syntax for six source/test files, 18 native policy assertions and 19 HTTP assertions, shared mock HTTP contract; PHPUnit suite not run (tooling unavailable) |
| Ruby 3.3.8 | Frozen checksum-backed Bundler 2.6.7 lock, syntax, 8 RSpec examples and shared mock HTTP contract |
| C#/.NET 10 | SDK 10.0.405, Release build 0 warnings/errors, runtime-specific and shared mock HTTP smoke |
| Rust 1.89.0 | cargo fmt, 3 tests, locked release build, runtime-specific and shared mock HTTP smoke |

The catalog validator confirms 22 unique IDs, 21 mapping slots and nine runtime registrations; only two request mappings backed by the repository's supplied Postman material are nonblank. OpenAPI YAML and JSON agree. Python runtime lock `pip-audit` and TypeScript `npm audit` returned no known vulnerabilities at the time of this local check. This is not a complete security scan of all language dependency graphs or container images.

Negative tests use synthetic local inputs and injected fake transports: duplicate concurrent writes are denied before upstream traffic; context mismatch cannot replay another synthetic OSCU operation; invalid PIN response shape is rejected; unsafe production/mock configuration fails closed; missing service scope denied; consent and body limits enforced. SQLite test uses independent connections and persistent pending/unknown outcomes; the HTTP test harness journal is in memory and synthetic only. No real KRA request, real taxpayer data, official approval, Docker execution, production deployment or full hosted CI success is asserted.

Remaining gates: independently execute full PHPUnit suite, verify hosted workflows and all exact container builds/scans, audit all dependency ecosystems, obtain verified KRA service response schemas/subject authority and actual scoped sandbox/certification evidence, durable distributed operation reconciliation and production approval. The existing separate OSCU feature PR and dependency PRs are not merged by this candidate; reconcile them separately against the new gates before integration.

## Phase 1 follow-up: reconciled SDKs and dependency remediation

The earlier section describes PR #24's first reviewed tree. The following actual local evidence supersedes affected test/dependency counts for the follow-up candidate; its 33-conflict PR #16 comparison and safe reconciliation decisions are recorded in docs/pr16-reconciliation.md.

| Runtime | Actual local follow-up |
|---|---|
| Python 3.12.16, 3.11.18, legacy 3.10.22 | 72 server tests per interpreter, Ruff, hash-locked installation; real isolated Redis 8.0.2 concurrent reservations, cross-client rate limit and AOF restart/pending/unknown persistence; standalone OSCU SDK 11 tests on 3.12. Python 3.10 is legacy compatibility evidence, not a production recommendation. |
| Go 1.26.12 | 19 tests plus six subcases with race detector, vet, static build, shared mock HTTP contract; official Govulncheck no vulnerabilities found |
| Java 21 / Boot 4.2.1 | 17 tests, packaged HTTP checks, 34 packaged runtime coordinates zero matching OSV IDs vs prior 30 JAR graph with 87 matching advisory IDs. See languages/java/DEPENDENCY_AUDIT.md. Not a full Java runtime/plugin/container scan. |
| JavaScript / TypeScript | Node 24.24.0, npm ci and audits on both locks; 15 tests each, strict TS compile, both shared mock HTTP contracts |
| PHP 8.4.27 | Composer 2.11.4 locked strict/platform checks, PHPUnit 11.5.58 full 20 tests/60 assertions, no locked advisories; 12 simulated failure cases each verify one mutation dispatch, no retry |
| Ruby 3.3.8 | Frozen checksum-backed lock, 17 RSpec tests and shared HTTP contract; bundler-audit 0.9.3/RubySec database no known advisories |
| Rust 1.89.0 | Fixed RUSTSEC-2026-0659/0650/0649 and RUSTSEC-2026-0386, audited patched 62-entry dependency graph: zero vulnerabilities/warnings, seven tests and locked release/HTTP smoke |
| .NET 10.0.405 | Release build zero warnings/errors, 430 synthetic OSCU assertions over all 23 IDs, HTTP/shared contract smoke; no external NuGet dependencies, framework/container scan separate |

Python test-only pytest vulnerability PYSEC-2026-1845 was fixed by updating all three locks to pytest 9.2.0 and retesting. Repeat pip-audit of the three installed environments zero known vulnerabilities; Python runtime lock and npm audits also clean at scan time. Gitleaks verified official 8.30.1 source-tree scan passed without ignore exceptions after replacing fixed synthetic keys with freshly generated fixtures. Exact official Node/Go image manifests and current workflow action SHAs pinned; other image pins/scans remain release work.

The official public GavaConnect catalog detail pages for all 22 services were reviewed through search/public catalog navigation. Provenance is documentation-only in contracts/public-contract-inventory.json: VAT exemption path conflict, TCC documentation inconsistency and separate OSCU automated-testing vs ordinary simulation context documented. No sample credentials, taxpayer IDs or raw provider responses copied; no KRA API calls. The 23-operation manifest validator now confirms nine fixture SDK copies. No taxpayer routes or production startup enabled.

Hosted CI at the earlier #24 head failed with no recorded job steps. A new nine-image Docker scan workflow and pinned CI actions are prepared, but there is no Docker socket or engine in the current test environment. Do not claim image build/scan, official sandbox acceptance, complete provider schemas, production capability or certification from synthetic evidence. Review pending compatible code and release gates before merging either draft.

## Phase 2 offline example follow-up

The documentation-derived review registry covers 22 catalog IDs, includes
three bounded Python-only reference projections (obligations, station and
excise by PIN) and records three detailed but conflicting public examples
(VAT exemption, TCC application, VAT withholding). Six references and
remaining prerequisites are recorded in [Phase 2 contract review](docs/phase2-contract-review.md).

Local Python 3.10.22, 3.11.18 and 3.12.16 each passed 52 portable synthetic
vectors (including explicit denial for the other 19 services and unknown
service) plus 5 malformed/oversized raw JSON checks. The static catalog,
inventory and OSCU parity checks passed. New fixture code is independent of
server deployments; no changes to any of the nine runtime paths, no outbound
KRA calls, no live provider response evidence and no cross-language
implementation claim for the three new projections. CI and Docker remain gates.

## Phase 2 cross-language conformance follow-up

All 22 catalog ID pages were reviewed: 21 non-OSCU public example field
inventories plus the separate OSCU collection guide. See
[redacted field evidence](contracts/phase2-public-field-evidence.json) and
[review details](docs/phase2-contract-review.md). No real sample identifier,
credential, taxpayer response or tax-rate claim is committed as a contract.
This does not establish complete current provider schemas.

The 52 shared portable synthetic vectors passed in each of nine language
templates: 468 language/vector evaluations, with Python cross-version
verification on 3.10.22, 3.11.18 and 3.12.16. Actual native checks:

- Python: 52 vectors plus five malformed/oversized checks on each version;
  lint and static catalog/inventory/OSCU checks passed.
- Go 1.26.12: suite with race detection, vet, 52-vector CLI,
  ten malformed request/response cases and additional strict regressions.
- Java 21: full offline Maven package, 74 tests (57 new offline tests
  including all 52 vectors and five malformed cases), no failures/skips.
- Node 24.24.0 JavaScript and TypeScript: 52 vectors, nine malformed JSON
  checks, four additional boundary/date checks each; strict TypeScript
  compilation and generated JavaScript byte-for-byte match passed.
- PHP 8.4.27: 82 PHPUnit tests, 128 assertions; includes 52 shared vectors,
  malformed and status/escaped-key checks.
- Ruby 3.3.8: 74 frozen RSpec examples, zero failures; includes 52 vectors
  plus five malformed checks.
- Rust 1.89.0: ten locked offline tests, 52 shared vectors inside one
  integration test, raw/error/status/date checks, formatting verified.
- .NET 10.0.405: 52 native vectors, five malformed cases, six extra strict
  tests; 430 OSCU assertions and shared/HTTP mock smoke verification also
  passed. Local web publish excluded the fixture project and data.

The previous Python-only statement in the earlier follow-up is superseded.
JavaScript is generated from TypeScript (not independently authored); other
native evaluators have no Python coupling. All are isolated from runtime
dispatch. No new production dependencies. Public field evidence includes
unresolved shape and code discrepancies. Complete provider-approved schemas,
actual authorization, live sandbox verification, the outstanding exact
hosted CI/image evidence, and other release gates remain mandatory.

## Phase 3 local reference evidence (2026-12-28)

The stricter explicitly injected synthetic OSCU HTTP harness exercises exact
subject/branch/device/purpose authority, separately recorded consent,
credential rotation and revocation, durable stable-tenant idempotency,
concurrent quota, conservative unknown outcomes, denied unauthorized scopes,
and fail-closed state-store failure. A nonempty but unclassified fixture
response is not treated as success. SQLite test audit chain and raw state
checks confirm that fixture identifiers and secrets are not stored in clear.

A new PostgreSQL reference migration was applied on PostgreSQL 17.12
(Debian signed package) in a fresh, password-protected loopback cluster.
Separate dispatch, provisioning and review roles were tested, including
negative table/function access, trusted fixture provision/consent, exact
authority, concurrent cross-principal tenant-scoped reservation (one winner
among 16), tenant isolation, digest ticket ownership, conflict, rechecking
revoked/rotated credentials, consent/authority/principal revocation,
shared quota and audit records. Restart preserved uncertain outcomes;
reconciliation did not permit automatic resubmission. A separate actual
Redis 8.0.2 AOF-backed loopback restart/quota test also passed.

Full Python suite with both mandatory native fixtures: **90 passed** on
each of Python 3.10.22, 3.11.18 and 3.12.16 (270 test executions; no skips).
Ruff lint/format and all four shared catalog/contract inventory validators
passed. Deprecation warnings from Starlette's test client and Python 3.10
telemetry were observed. No new library dependency, no real taxpayer input
and no external KRA call. Hosted CI now requires the native state tests in
its Python 3.12 job; hosted execution remains unverified.

This is an offline Phase 3 implementation increment, not an operational
production connector. The PostgreSQL reference is not wired into the
nine production runtimes; real subject/consent authority, official outcome
lookups, secure deployment, retention/recovery and all earlier release
gates remain mandatory. See [Phase 3 reference](docs/phase3-state-reference.md).

## Phase 3 nine-runtime native state acceptance (2026-12-28)

All nine independently built native adapters passed **393 assertions** against
one genuinely running disposable PostgreSQL 17.12 cluster using the same
schema/functions and a restricted SCRAM login. This includes input/env/frame
parity (8192 bytes excluding LF, duplicate or incomplete fields, mixed nullable
idempotency values, ambient PG settings, unterminated EOF), exact scoped
authority/consent/purpose/tenant decision semantics, ticket-bound completion
and conflict, cross-runtime and cross-principal concurrency, quota enforcement,
outage fail-closed, restart, credential rotation/revocation and table access
denial. One reservation won concurrent dispatch from nine adapters. Two
controller crash cases terminate a fixture CLI after confirmed reservation,
before and after a local synthetic effect marker, verify pending and no
second effect, then independently review a confirmed-abandoned pending
record into unknown, and reconcile without allowing automatic replay.
The SQL dispatch role is denied the pending-review function. The public
Python synthetic HTTP reference also passed a worker finalization failure,
audited abandonment and non-replay test.

Native verification:
- Python 3.10.22 / 3.11.18 / 3.12.16: 91 full tests per version (273
  executions), including real PostgreSQL and real Redis fixtures; no skips.
  psycopg 3.3.11 hash-locked fixture dependency and libpq 17.12 verified;
  two additional native CLI unit checks passed; pip-audit 2.10.1 found no
  known vulnerabilities in the fixture lock.
- Node.js 24.24.0 JavaScript: 17 tests passed including two new fixture
  checks. TypeScript: 15 existing tests, two native fixture checks, strict
  compile and byte-identical generated JavaScript. npm audits reported
  zero vulnerabilities for both new locks (pg 8.23.1).
- Go 1.26.12: pinned lib/pq 1.12.3; module checksum validation, race tests,
  vet and CLI/application builds passed. govulncheck reported no vulnerabilities.
- Java 21: pgJDBC 42.7.15 test dependency; 9 final fixture unit tests passed.
  Exact five CLI JAR SHA256 pins, official driver PGP signature verified,
  OSV query for new driver/checker dependency returned zero matches.
  Web JAR inspection excluded fixture classes and driver.
- PHP 8.4.27: 116 PHPUnit tests / 181 assertions including 34 fixture guard
  tests / 53 assertions, four additional CLI checks. Native PDO pgsql
  extension from signed Debian package; Composer dependencies unchanged.
- Ruby 3.3.8: 83 frozen RSpec examples, zero failures, shared mock HTTP suite
  passed; pg 1.7.1 fixture gem checksummed, bundle audit zero known advisories.
- Rust 1.89.0: pinned dev-only postgres 0.19.15, five new fixture tests,
  locked offline example build, formatting passed; RustSec audit 118 entries,
  no vulnerabilities or warnings. Normal dependency tree excludes PostgreSQL
  driver; full prior 10-test suite passed with updated dependency lock.
- .NET 10.0.405: Npgsql 10.0.4 with two hash-locked transitive packages,
  Release build no warnings/errors, 30 safety checks, NuGet vulnerability
  query clean. Application publish excludes driver and fixture project.

Ruff and four shared catalog/contract validators pass. The new
`Phase 3 native PostgreSQL fixture conformance` workflow is defined to build
and run all nine adapters in one hosted CI job; actual hosted execution is
not verified. This verifies native shared persistence **fixture** integration,
not production HTTP wiring, upstream authority or real KRA response semantics.
See [nine-runtime integration](docs/phase3-nine-runtime-integration.md).

## Phase 3 protected HTTP integration evidence (2026-12-28)

**All nine backend framework HTTP request flows passed 402 shared local
HTTP/PostgreSQL/synthetic-effect assertions** in one run, and the identical
suite passed a repeat run. Each explicit fixture launcher used its native
driver against a shared, newly initialized PostgreSQL 17.12 cluster and a
separate authenticated loopback mock effect service. The existing protected
catalog route registration is reused; normal deployment cannot activate the
fixture via environment variables alone. No real provider operation is enabled.

The suite verifies synthetic raw-key validation and server-side domain-separated
HMAC, separate exact grant and consent, branch/device/subject/purpose mismatch,
bounded strict JSON and duplicate headers/fields, single write idempotency key,
unknown and denied requests, transaction commit before transport, shared
cross-runtime/tenant quota and concurrency, one effect per reservation,
different payload conflicts, tenant isolation, intentional uncertainty,
mock effect transport failure (no retry), database outage/restart, stable
credential rotation and revoked consent. One disposable HTTP process was
killed before mock effect recording; each of the nine processes was killed
after mock effect recording but before its response/finalization. The
database retained pending reservations, other runtimes suppressed re-dispatch,
and the explicitly audited reviewer abandonment/reconciliation flow reported
unknown or terminal replay without another effect. No real submission or
delivery, and no genuine KRA response was fabricated.

Independent local verification:
- Python 3.10.22, 3.11.18, 3.12.16: **92 tests each passed**, 276 full test
  executions with required real PostgreSQL and Redis fixture tests, no skips.
  Fixed a time-bound fixture-test issue by sharing the grant and consent
  expiry (and explicitly testing denial of consent exceeding the grant),
  without weakening runtime expiry enforcement.
- JavaScript Node.js 24.24.0: 18 tests; TypeScript: 16 + 2 fixture checks,
  both passing normal fixture-flags-cannot-activate-public-route tests.
  Strict build and byte-equal generated HTTP adapter/server confirmed.
- Go: normal and tagged race-enabled test suites, vet and both builds
  passed. Tagged fixture source excluded from the normal Docker context.
- Java: 86 Maven tests passed, production package inspection confirmed
  no test fixture/driver; normal JAR running with fixture flags remained
  fail-closed. Actual Spring controller fixture used only the test classpath.
- PHP: 142 PHPUnit tests / 207 assertions and 10 actual raw-socket guard
  assertions passed; explicit router outside public docroot; fixture
  flag-only normal server remained mock-only.
- Ruby: 88 frozen RSpec tests passed; real loopback guard smoke, explicit
  Rack injection and fixture Docker exclusion verified.
- Rust: 18 locked tests, ordinary mock HTTP smoke and normal Release build
  passed; dev-only PostgreSQL driver and test example, unchanged lock.
- .NET: 18 HTTP safety checks, 30 NDJSON safety checks, ordinary public
  shared contract/smoke tests, Release build and NuGet vulnerability audit
  passed. Public publish excludes fixture and native driver.

The shared native NDJSON suite was re-run on the updated adapters:
**393 PostgreSQL assertions passed**. No new driver dependency was
introduced in this HTTP increment. Ruff check/format and four shared
catalog/contract inventory validators passed.

The checked-in workflow defines nine-runtime HTTP fixture acceptance in
addition to native DB conformance; hosted CI and container builds remain
unverified. The actual KRA sandbox authorization, provider service and
response contracts, legal/consent requirements, production runtime dispatch
activation, deployment and recovery evidence remain gated. Read the
[protected HTTP integration](docs/phase3-protected-http.md) for details.

## Phase 4 official OSCU collection and offline conformance (2026-12-28)

Retrieved the official public automated-testing Postman collection from
GavaConnect's download button; verified its SHA-256 and all 23 POST
method/path/active-header sets plus the token GET. Compared its documented
simulation counterparts to the official OSCU/TIS v2.0 PDFs. 18 exact simulation
endpoint sections identified, 11 raw request examples invalid due to comments,
zero saved response examples. All 23 JSON example shapes extracted after
comment-only removal with every scalar replaced by a synthetic value.
The malformed insurance-related sales key and fixed sales branch-header
discrepancy are preserved as unresolved evidence. See
[Phase 4 contract review](docs/phase4-oscu-contract-review.md).

All nine native SDKs passed the 23 redacted example through actual synthetic
transport callbacks (207 operation examples across nine implementations).
All 11 provisional writes' confirmation and non-replay behavior tested across
each runtime; no actual KRA connection or taxpayer effects. Counts are local:
- Python 3.10.22, 3.11.18, 3.12.16: 115 server and 100 SDK tests each
  (645 executions total), including real isolated PostgreSQL and Redis tests;
  all passed. Async server transport tested independently across all 23.
- JavaScript 107 tests; TypeScript 105 tests and strict build passed.
- Go all 23, 66 missing-context and 11 confirmation preflight cases,
  88 uncertain-write cases; race suite and vet passed.
- Java 121 Maven tests, executable package, 121 uncertain-write scenarios
  across the 11 writes; strict response parsing/non-2xx ambiguity corrected.
- PHP 188 tests / 802 assertions, 88 uncertain-write cases; native fixture
  callback now exposes HTTP method explicitly.
- Ruby 134 frozen RSpec tests including 88 uncertain-write cases; all
  non-2xx write outcomes classified unknown and no automatic retry.
- Rust 20 locked offline tests, 121 uncertain-write cases.
- .NET 1,007 offline OSCU assertions, 176 uncertain-write cases, public
  Release publish excludes test fixtures and existing mock HTTP smoke passed.

The corpus is deliberately an example transport test, not a versioned
request/response schema or a certification artifact. No new dependencies.
No approved eTIMS sandbox device or current automated testing session,
actual service response evidence, applicable test cases, TIS artifacts,
KRA verification or certification. No production activation, main merge or
deployment. Mandatory earlier hosted CI and nine-image security gates remain
open. The ordered checklist and milestone issues retain all pending steps.

## Phase 5 local sandbox acceptance preparation (2026-12-28)

Provider acceptance remains not-run. All 22 catalog routes recognized across
nine public mock backends (682 local HTTP checks: 76 in eight runtimes and 74
in Go). The harness uses freshly generated fixture keys and excludes inherited
provider credentials/activation flags/proxies. All genuine taxpayer operations
remain disabled. No external API request was made.

Shared native synthetic OAuth policy: exact HTTP 200, 16 KiB token response,
strict JSON object/duplicate handling, ASCII bearer token at most 4096
characters, explicit integer/canonical decimal-string TTL 1..86400 seconds.
No invented expiry defaults, no automatic operation retry after 401 and no
stale fallback. **57 portable vectors (9 positive, 48 denied)** passed through
eight native SDKs and a separate Python async OSCU transport (513 evaluations;
denials did not dispatch an operation). Rust deliberately has a pre-issued
synthetic app/context only, not OAuth; 46 synthetic failure cases and context
guard tests passed, without claiming token support. .NET always starts each
explicit invocation with a fresh scripted token, rather than caching.

Final local runtime tests:
- Python 3.10.22, 3.11.18, 3.12.16 each 173 server tests and 159 SDK tests:
  996 executions with real isolated PostgreSQL and Redis required for server
  tests, no skips. Ruff check/format passed.
- JavaScript 165 tests; TypeScript 163 tests and strict build. Generated SDK
  and test byte parity verified; shared single-flight and short TTL/401 tests.
- Go all 57 vectors plus native lifecycle/late-401 race, concurrent
  single-flight, exact size and recursive duplicate cases; race/vet passed.
- Java all 184 Maven tests and package succeeded; all 57 vectors and native
  concurrent refresh, stale 401 race tests.
- PHP 316 PHPUnit tests / 1284 assertions; strict object responses and all
  shared token vectors accepted/denied as expected.
- Ruby 200 frozen RSpec examples; separate token bound and complete vectors.
- Rust 22 locked offline native tests; no fake token acquisition or lifetime.
- .NET 1218 synthetic OSCU assertions including all 57 vectors; public mock
  smoke and Release exclusion of fixtures/native driver verified.

**Two bounded acceptance runs** each used one fresh PostgreSQL cluster,
nine actual HTTP fixture processes and a separate localhost mock effect
sink. 342 requests per run (38/runtime), 162 read effects, 38 write effects,
9 unresolved write reservations and zero repeat effects. All 27 expired
credential/authority/consent requests denied. Concurrent quota tests allow
9 of 27 reads; 54-request shared idempotency race creates exactly two
effects for two tenants, not 54. Read p95 at 16 workers 168.839ms and
271.177ms, respective short-run aggregate rates 160.24 and 106.56 req/s.
These are not real service throughput or SLA evidence. The native 393
PostgreSQL assertions and Phase3 402 HTTP/DB/effect assertions passed again.
See [Phase 5 plan and measured results](docs/phase5-sandbox-acceptance.md)
and [redacted local metrics](docs/evidence/phase5-local-http.json).

The matrix explicitly records provider-positive/negative/parity outcomes
not-run for 22 catalog and 23 OSCU IDs. Provider-required preflight rejects.
A bounded support inbox check found no KRA response to the existing
PIN-checker test-window inquiry. No repeat support inquiry, activation
of another device/cycle, or actual provider load. Official schemas,
subscriptions, active test scopes, real provider responses, named TIS
release verification, and applicable certification remain mandatory.
Hosted CI and image build/security checks remain open; no production
activation, main merge or deployment.

## Phase 6 isolated operational readiness preparation (2026-12-28)

Local-only operational evidence; no staging/production infrastructure was
provisioned and no provider service was called.

- **22 isolation tests** passed. Rendered two distinct private nine-runtime
  mock Compose bundles, fresh per-runtime credentials, isolated projects,
  loopback port bindings and restricted static container config. Verified
  both with actual Docker Compose v5.8.1 `config --quiet`, after checking
  official release SHA-256. No Docker engine/socket was available; not a proof
  of actual container network isolation, resource limits, image runtime
  compatibility, or production secret storage. Production render and
  deployment preflight denied.
- **Nine real Python mock HTTP key isolation/rotation checks** passed:
  own scoped key succeeds, other instance's key fails, fresh mock instance
  rejects old key, independent instance unaffected. No real key issued,
  changed or obtained.
- **Ten actual TLS/health checks** passed twice: separate temporary CA
  and leaf, TLSv1.3 negotiated, verified CA/address, wrong CA/name rejected,
  non-health paths and POST rejected, 503 on backend loss. No public listener,
  persistent CA or private key retained. Health-only TLS fixture, not a
  deployed authenticated production gateway.
- Local redacted liveness monitor checked nine actual mock processes:
  nine healthy, then exactly one failed observation after stopping an owned
  Java fixture process; all stopped afterwards. Eleven monitor unit tests
  pass (malformed/oversized/redirect/timeouts, stale, no-data, timestamp,
  atomic private snapshot and fixed metric labels). Provider/dependency
  status stays unknown. Official Prometheus v3.17.0 binary verified from
  published asset hash, four rules checked, two rule test groups passed.
  Actual isolated Prometheus scrape/rule execution observed all four
  scripted failed/missing/invalid/stale alerts fire and clear. No external
  alert routing or production monitoring installed.
- **Four genuine 41-assertion backup/restore fixture runs** on PostgreSQL
  17.12: authenticated AES-256-GCM archive, wrong-key/tamper rejected before
  restore, distinct empty-cluster restore preserving all nine tables and
  restricted auth/audit state; post-backup effect and revoked consent absent
  from checkpoint as expected. Restore dispatch remains held across restart
  (NOLOGIN, CONNECT revoked, EXECUTE revoked), no promotion path. Backup
  0.097–0.111s, local restore/negative checks/restart 2.977–3.748s for these
  tiny disposable fixtures; no production RPO/RTO claim. The three later runs
  used independent clean CPython3.12 venv with hash-pinned cryptography
  50.0.0/cffi 2.1.1/pycparser 3.0 wheels downloaded from official PyPI,
  offline install and pip check passed. PyPI version JSON listed zero
  advisories for these precise releases; no blanket OS/image/native
  dependency security certification. No new application dependency.
- Public Kenyan legal-source review and operational threat/controls matrix
  documented. Actual controller/processor role, lawful authority,
  registration/DPIA decisions, approved retention and legal sign-off
  remain pending. No compliance/certification claim.

All static validators, new script Ruff checks, and independent actual local
rehearsal tests passed. Added isolated Phase 6 CI workflow for reproducible
tests, with official hash-pinned local Compose and Prometheus tool versions.
The workflow has not yet executed successfully on a hosted runner.
See [operations](docs/phase6-operational-readiness.md),
[monitoring](docs/phase6-monitoring.md),
[recovery](docs/phase6-recovery.md) and [compliance](docs/compliance.md).
Actual environment boundaries, exact images, operational secret-store/TLS,
alert delivery, durable off-host backup/key recovery, actual image rollback
and privacy/legal review remain mandatory. Production release remains
blocked, no main merge or deployment.

One initial Gitleaks generic-key match on the literal fixture database name adjacent to a no-password command-line option was resolved by using the internally generated fixture database environment field; recovery reran successfully and the source rescan returned zero findings. No broad scanner exception was added.

## Phase 7 local final review (2026-12-28)

Reviewed exact preceding draft head `0fe596d15cd4c3dc032a66456d3dc4f165492659`.
Sixteen open PRs inspected; actual merge-tree simulation against the preceding
tree found 64 conflicting paths in legacy PR #16 (79 of its 96 changed paths
overlap the candidate). Fourteen dependency PRs reviewed individually:
eleven incorporated/superseded, three deferred pending compatibility work.
No merge, automatic close or deploy. Five hosted runs had 25 jobs with zero
recorded steps; exact workflow references and dispositions are in
[Phase 7 review](docs/phase7-release-review.md).

Repeated **682** live-local synthetic HTTP route checks (eight runtimes x76,
Go x74) and **27** readiness/production refusal cases across nine public
executables, including two PHP per-request 503 configuration refusals.
All passed with no provider traffic. New release-denial test integrated into
future multi-language contract execution. Seven release-template and two refusal-harness test
groups passed; provider-required, deployment-required and release-required
validators all deny promotion. Python 3.10/3.11/3.12 exact test locks already
use pytest 9.2.0; minimum aligned to the tested patched version. No
production runtime dependency or dispatch authorization changed.

KRA's written production scope, actual provider acceptance, OSCU certification,
hosted CI, nine immutable image builds/scans/SBOMs, operational/legal review,
independent final approval and owner authorized rollout remain mandatory.

## Phase 1 supply-chain follow-up (2026-12-28)

Confirmed the preceding head GitHub Actions run annotation: account locked
due to a billing issue; all five workflows failed before recording any
of their 25 job steps. No billing change. Read-only official registry
metadata and actual remote Trivy OS scans of 12 original bases plus replacement Rust and Python bases: 14 upstream OS-only SBOMs; exact DB timestamp,
digests and vulnerability counts recorded. Older Rust builder had 3,035
HIGH/CRITICAL package findings including 230 critical; newer verified
Alpine builder has three fixable HIGH and zero critical. Replaced Debian
Rust runtime with the already-reviewed shared Distroless static base.
Added BusyBox/Ubuntu patch floors for known fixable findings (official
public indexes observed); Python's 53 HIGH with no vendor fix listed
were identified in the old Debian base. Replaced it with the verified Alpine base (four fixable HIGH, zero critical). The selected upstream bases total 35 fixable HIGH, zero CRITICAL and five UNKNOWN; final patched builds/scans remain unverified. Eleven unique base images pinned with strict inventory
validator; five test groups pass; no actual final-image build or scan.

TypeScript 7.1.2 initially failed strict build; with explicit Node 24 types
and noEmitOnError, 163 tests, 52 fixture vectors plus 13 extra checks,
byte-identical JS/TS output, and npm audit zero passed. Retained Node 24
types and PHPUnit 11.5 after compatibility investigation. Rust 1.100.1
official toolchain hashes verified, 22 locked offline tests, static musl
build with no interpreter or NEEDED dependency and 76 local mock checks
plus three refusal checks passed. Current compiler 1.101.0 also passed
14 standard tests and static musl build. Actual shared 393 native/402
HTTP state assertions and 342 bounded acceptance requests re-run using
new TS and Rust fixtures, all pass. All provider calls remain disabled.
The exact public Alpine Python base runtime was extracted from four digest-verified public layers and run directly through musl (not Docker). All runtime/dev hash-locked binary wheels resolved, 76 mock checks plus three refusal checks, 173 server including required local PostgreSQL and Redis and 159 SDK tests passed. New hosted image workflow records exact source/image/platform, creates
vulnerability inventory and final/builder SBOM artifacts while retaining
the unsuppressed HIGH/CRITICAL scan gate, pending actual execution.

See [full follow-up](docs/phase1-supply-chain-follow-up.md) and
[upstream OS evidence](docs/evidence/phase1-upstream-os.json).
