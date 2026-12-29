# Phase 3: protected HTTP fixture integration

**Local synthetic acceptance only.** This increment exercises the same
protected catalog route in all nine backend frameworks against a genuine,
shared PostgreSQL database and a separate, authenticated loopback mock-effect
listener. It neither implements upstream KRA payload contracts nor enables
real taxpayer reads, filings, payments or eTIMS traffic.

## Explicit injection and normal deployment isolation

| Backend | Actual HTTP route integration | Fixture launcher |
| --- | --- | --- |
| Python/FastAPI | Shared protected catalog route registration; programmatically injected catalog handler in mock application factory | `server/fixture/phase3_http.py` |
| JavaScript / TypeScript | Actual Node HTTP server's catalog route with explicitly supplied fixture handler and disabled provider callback | `fixture-state/http.js` / compiled TS |
| Go | Shared service-handler injection; special `phase3_http` build tag, normal main has complementary build constraint | tagged fixture binary |
| Java/Spring | Existing controller route, explicit test-source backend/filter on the Spring test classpath | `scripts/phase3-http-fixture.sh` |
| PHP | Existing front controller receives explicit object from router outside public docroot | `fixture/http-router.php` |
| Ruby/Rack | Existing catalog route with explicit injected fixture handler | `phase3_fixture_http_launcher.rb` |
| Rust/Axum | Shared actual route registration via a test-only example binary | `cargo build --locked --example phase3_fixture` |
| C#/.NET | Shared ASP.NET catalog route mapping; separate test console project with `--http` | Phase3Fixture DLL |

Normal startup **does not activate** these routes from environment fixture
flags. Test sources and native driver test-only dependencies are excluded from
normal production artifacts where applicable. The HTTP fixture mode is explicitly
programmatic (or a distinct build), loopback-only, and never falls back to a
provider transport. Its request shape is a **synthetic fixture contract**, not
a real KRA contract.

## Flow and invariant

```text
synthetic HTTP request
  -> exact credential, consent, fields and idempotency validation
  -> trusted server-side HMAC derivation
  -> native PG dispatch (grant + consent + quota + atomic reservation)
  -> confirmed committed authorization/reservation
  -> independent loopback mock-effect listener (kind only)
  -> native PG finish (committed completed/unknown outcome)
  -> minimized synthetic result, never a taxpayer record
```

Only two existing catalog route IDs are used: `pin-checker-by-pin` (read)
and `nil-return-filing` (write). The body is exactly an explicit true
consent flag and payload with five synthetic fields: subject, branch, device,
purpose, value. A raw synthetic fixture API key identifies a provisioned
principal; caller-supplied digest/grant records are not accepted. The store
also requires independently provisioned consent; a true request flag alone
cannot create consent or authority.

The runner provides separate disposable HMAC and effect authentication
secrets plus the native fixture DB login through the child process environment.
The trusted server uses domain-separated HMAC-SHA256; raw subject data,
keys, purpose, idempotency key and payload never enter persistence or logs.
The loopback effect listener receives only the synthetic kind (read/write)
and its own dedicated bearer token, never the incoming credential, taxpayer
context or database credentials.

For writes, reserve before effect; only the winning committed reservation
may start the transport. A completed reservation returns a fixture replay
marker without sending another effect. A transport error, lost response or
explicit synthetic uncertainty records unknown when ticket finalization is
available. If the process dies or database finalization fails, pending/unknown
remains non-retryable. A separately audited confirmed-abandonment reviewer
transition can mark abandoned pending as unknown, then verified fixture
evidence can reconcile it. Neither transition permits automatic replay;
production reviewer identity and actual upstream lookup/evidence remain
unimplemented gates.

## Reproduce the complete test

From the repository root, prepare the nine locked launchers through the
[Phase 3 conformance workflow](../.github/workflows/phase3-state.yml).
The [launcher configuration](../contracts/phase3-http-adapters.json)
contains only working directories and executable arguments, no secrets.
With trusted local native PostgreSQL binaries:

```sh
python scripts/run-phase3-http.py \
  --pg-bin /usr/lib/postgresql/17/bin \
  --config contracts/phase3-http-adapters.json
```

The runner creates its own password-protected SCRAM PostgreSQL cluster with
a limited function-only login and a distinct synthetic effect service;
binds each fixture application to its own loopback port; stops all processes
and deletes temporary state. No existing database, production service,
external network transport or real taxpayer identifiers is used.
It verifies all nine native application frameworks with the same deterministic
contract, cross-runtime reservation competition, tenant isolation and
shared quota; one genuine process termination before effect recording, and
termination after effect recording before finalization for each of the nine runtimes; restart, outage,
revocation/rotation, replay and conflict; validation/duplicate headers and
redacted security responses. The external system is a local mock, not KRA.

## Remaining release gates

Local protected HTTP fixture integration is verified. The production
applications still disable real taxpayer operations. To enable a real service,
first obtain authentic versioned KRA contracts, subject/device/branch
authority and legal basis/retention, independently verified provider
outcome reconciliation, approved staging/production secret and database
bootstrap, network/security/recovery review, actual sandbox evidence and
applicable certification, hosted CI and exact container scans, plus explicit
release approval. A synthetic success is never a real KRA filing or lookup.
