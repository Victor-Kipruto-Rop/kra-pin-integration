# Phase 5: sandbox acceptance preparation

**Local acceptance passed. Actual KRA acceptance remains blocked.** Do not
interpret this repository's offline fixture outputs as provider responses,
certified taxpayer processing, actual invoices, or production capacity.

## Three separate evidence tracks

1. Nine-runtime offline parity: the normal mock-only HTTP service inventory,
   native OSCU request examples, synthetic token validation, durable
   authorization/state, and bounded HTTP load/failure cases.
2. Per-service provider sandbox acceptance (#41–43): actual authorized
   test contexts, current schemas, positive/negative provider outcomes,
   each approved runtime and exact release. Only evidence reported by
   the permitted provider test counts for this track.
3. eTIMS OSCU/TIS verification (#38–40): a named TIS or POS release and
   approved integration type, registered device and cycle-specific identity;
   genuine business workflow evidence and KRA's separate approval. Passing
   a cycle for one runtime/product does not certify all nine templates.

The [acceptance matrix](../contracts/phase5-service-acceptance.json) covers 22
catalog entries and 23 OSCU operations with explicit not-run provider rows. It
never substitutes transport status or simulated effects for provider
acceptance. There is no authorized production or provider-load runner in
this repository.

## Local acceptance tests

`make validate` validates inventory and fail-closed scope. Running
`python scripts/validate-phase5-acceptance.py --require-provider` deliberately
returns a nonzero result while real provider work is outstanding.

Run the nine native suites and public mock contracts with
`scripts/ci-local.sh` on a clean machine with the documented locked runtimes.
The public mock contract uses explicit loopback HTTP, freshly generated
synthetic credentials, no inherited provider environment, and no redirect
following. It checks 22 catalog routes on all nine runtimes; legacy mock PIN
routes are not claimed for Go. Phase 2 projections and Phase 4 redacted examples
are independent local contracts, not complete KRA business schemas.

### OAuth fixture boundary

Eight SDKs and the independent Python asynchronous transport passed the same
57 raw token vectors (9 accepted and 48 denied without dispatch), or 513
fixture evaluations across those nine test entry points. The shared corpus requires HTTP 200 and a UTF-8 JSON object with no duplicate members, a 1–4096
character ASCII bearer value, and explicit positive bounded lifetime:
JSON integer or canonical decimal string from 1 through 86400. The 16KiB
token response limit is independent of operation response limits. No invented
TTL default, no stale fallback after a failed refresh, and no automatic
operation replay after 401. Cached-token clients refresh before the next
explicit invocation when near expiry; .NET obtains a fresh scripted token
on each explicit invocation, and Rust uses pre-issued synthetic context
with no token acquisition or refresh support. These are fixture policy
bounds, **not verified OSCU response schema or expiry promises by KRA**.

Where concurrency is implemented in the fixture SDK, tests verify a
single valid refresh and generation-scoped invalidation so a stale 401
cannot clear a newer cached token. Submitted mutations with uncertain
outcomes never replay automatically. None of these tests contact a token
endpoint on the Internet.

### Shared native HTTP and load

After building the nine fixture launchers as shown in
[the workflow](../.github/workflows/phase3-state.yml), run only on an isolated
test computer:

```sh
python scripts/run-phase5-acceptance.py \
  --pg-bin /path/to/local/postgresql/bin \
  --config contracts/phase3-http-adapters.json \
  --report /tmp/phase5-fixture-acceptance.json
```

Use an unused output filename. Launcher config must be trusted and built
from the reviewed source; the harness itself accepts no provider target or
API credential. It starts its own disposable authenticated PostgreSQL
cluster and independent localhost effect sink. A bounded worker pool sends
only fixed synthetic read/write paths in the nine explicit fixture processes.
It tests:

- 36 read requests per stage with 1, 4, 8 and 16 concurrent workers;
- 36 distinct writes and a 54-request race using one shared key across
  two authorized tenants, exactly one recorded write per tenant;
- committed replay and altered-payload conflicts, with no second effect;
- 27 simultaneous attempts against a shared nine-request quota;
- expired credential, authority and consent across all nine processes;
- nine independent synthetic effect rejections and explicit no-replay
  checks, with reservation state reconciled to mock effects.

Every response is checked for the exact expected status/body, redaction
headers and rate-limit header. Requests must produce the expected count
of independent mock effects and attempts, including zero on refusal/replay.
The 50-second stage watchdog prevents claiming a single 60-second quota
window across a longer run; HTTP clients also have finite deadlines.
There is **no production performance target or live provider stress test**.

Two local runs each passed **342 HTTP requests, 38 per runtime**, with
162 confirmed synthetic reads and 38 confirmed synthetic writes. Each
run retained nine unknown writes that never produced a repeat effect.
Both had zero unexpected cases. [Raw sanitized metrics](evidence/phase5-local-http.json)
include stage counts, elapsed time, throughput and p50/p95/max durations.

| Local read load | Run 1 req/s | Run 1 p95 | Run 2 req/s | Run 2 p95 |
| --- | ---: | ---: | ---: | ---: |
| 1 worker | 24.47 | 163.879ms | 21.22 | 145.45ms |
| 4 workers | 81.96 | 136.053ms | 72.88 | 160.984ms |
| 8 workers | 128.78 | 158.532ms | 95.42 | 181.485ms |
| 16 workers | 160.24 | 168.839ms | 106.56 | 271.177ms |

These are small, shared-host, short-duration, closed-loop fixture
measurements, not a sustained capacity claim or KRA service-level objective.
Each run counts application-to-DB and synthetic-effect latency together.
The Phase 3 native PostgreSQL 393-assertion and protected HTTP 402-assertion
recovery suites also passed independently again, including actual process
termination and database restart in the isolated fixture.

## Provider acceptance process (not run)

Before any real test, review KRA's exact approved subscription, time window,
operation set, current schema/error semantics, authorized test taxpayer and
device scope, and user-approved test plan. The earlier PIN-checker app
approval/inquiry does not establish eTIMS permission or active windows.
Do not use a PesaGuard API key or real taxpayer details as a substitute.

For each actually authorized service/runtime pair, pre-register the intended
positive case, permitted subject, expected response projection, documented
negative cases and exact release. Test with provider-issued context only and
record redacted results. Use one approved sequence for stateful operations;
never fan out the same actual write to multiple clients or contexts without
explicit permission. Stop on unexpected response, timeout or ambiguous
write; reconcile through an independently authorized outcome check. No load
testing of provider endpoints absent a separate permitted load plan.

The OSCU automation and ordinary simulation contexts must be distinct.
Review the [official guide](https://developer.go.ke/apis/KRA-ETIMS-SBX)
and [Phase 4 review](phase4-oscu-contract-review.md). Do not start a timed
cycle until a named TIS release and applicable cases/artifacts are ready.
The repository provides integration templates, not a certified invoicing app.
Any invoice/credit-note or UI artifacts are authentic only when generated
by the actual authorized cycle; mock output is evidence of rehearsal only.

### Evidence capture checklist

Use one record per case and per actual runtime/release, in a restricted
evidence store. Only publish a redacted summary or content digest:

- Case identifier, lane (local fixture / provider sandbox / TIS cycle),
  service operation, runtime, exact revision and artifact digest.
- Approved context alias, approval reference and applicable schema version;
  no taxpayer identifiers, tokens, communication keys or raw credentials.
- For actual authorized provider cases only: test cycle reference if
  applicable, UTC time, observed HTTP status, verified business
  classification, expected-vs-observed disposition and reviewed evidence
  pointer. An unobserved case is not-run, not passed.
- Mutation reservation and independent outcome reconciliation reference,
  permitted retry decision, and reviewer result when needed.
- For TIS only: app/version, approved integration path, genuine same-cycle
  normal invoice, credit note and application UI evidence, KRA verification
  decision. A provider test is scoped to that release and approved context.

Never commit raw taxpayer records, original invoices, API credentials or
sensitive screenshots to the repository. No provider outcome is inferred
from local rows. Earlier hosted CI/image security, Phase 2 contract and
Phase 3 production authority gates remain mandatory.
