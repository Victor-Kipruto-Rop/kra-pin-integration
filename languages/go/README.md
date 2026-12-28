# Go service

Go 1.26.12 standard-library HTTP service (the tested, supported prior stable release). The builder is pinned to the official Go 1.26.12 Alpine image manifest; update and re-test the patch version when security updates are released. Run `go test ./...` then `go run .`.
Export the variables from `.env.example` in your environment; do not commit secrets.
Use mock mode by default. Mock catalog calls intentionally return 501 instead of
fabricating successful KRA operations. There is no mock PIN lookup in this Go
template.

## Catalog and authorization

All 22 catalog service identifiers are recognized by `POST /v1/kra/{service-id}`.
Send a proxy `X-API-Key` and JSON `{"consent":true,"payload":{...}}`.
Mutating services require an Idempotency-Key of 16–128 characters, but **all
mutating operations are disabled** until durable distributed idempotency,
tenant authorization and upstream outcome reconciliation are implemented and
verified. Concurrent writes never reach KRA. Production startup is disabled.

For a restricted, approved single-tenant sandbox authorization probe only:

- Select `KRA_MOCK=false` and use an authorized sandbox consumer credential.
- Configure high-entropy proxy keys (at least 32 characters). Map each key's
  full SHA-256 hexadecimal digest to an explicit array of permitted service IDs
  in `PROXY_API_KEY_SCOPES_JSON`. No wildcard scope is supported. Example shape:
  `{"<64-character-key-digest>":["pin-checker-by-pin"]}`.
- Populate both `KRA_SERVICE_PATHS_JSON` and `KRA_SERVICE_METHODS_JSON` only
  with verified KRA sandbox contract mappings; missing or unsafe values return
  501. Even correctly mapped generic reads remain disabled (501) until the
  official request/response contract and taxpayer authorization are verified.
  The direct OSCU adapter is not implemented in Go.
- Request and upstream response bodies are bounded, redirects are refused,
  upstream error bodies are not relayed, and responses are marked no-store.
  No raw taxpayer response relay exists.
  The authorization service keeps upstream bearer tokens server-side.

Service scope alone is not taxpayer consent or tenant-level authorization.
Do not expose this template to the public or process real taxpayer details
without verified identity/authorization, audited request and response schemas,
lawful processing and approved KRA terms. No generic live read is currently enabled. Rate limiting and token
caching remain local to each process. Use a shared enforcement architecture
before any authorized multi-replica deployment.

## Phase 2 offline conformance fixtures

The independent Go evaluator is a separate package (`offline_review`) and CLI;
the HTTP server does not import it. It reads the canonical local review
registry and synthetic vectors, never provider URLs or credentials.

```sh
go run ./cmd/offline-review --registry ../../contracts/phase2-contract-review.json --vectors ../../contracts/fixtures/phase2-vectors.json
go test -race ./...
```

Only the three reviewed example projections are evaluated. Every other service
is contract-unreviewed. JSON size, duplicate keys, invalid UTF-8 or surrogate
escapes, unknown schema properties, non-exact status, subject echoes and
invalid calendar dates fail closed. Projection results are synthetic-only
and cannot establish live PIN verification, compliance, or current licence
validity. The CLI reports a count; it never prints fixture payloads. Live
HTTP reads/writes remain disabled.

## Phase 3 shared PostgreSQL fixture controls

The separate `cmd/phase3-fixture` binary is a **synthetic-only** local test
adapter, using native lib/pq v1.12.3 (pinned and checksummed in go.mod/go.sum).
It is not imported by the HTTP server and no provider route is enabled.
It calls only the shared migration's parameterized `kra_fixture.dispatch` and
`kra_fixture.finish` functions with the restricted fixture-dispatch role.

Run from this directory with the dedicated ephemeral PostgreSQL fixture
database already provisioned:

```sh
go build -mod=readonly -o /path/to/disposable/phase3-fixture ./cmd/phase3-fixture
# Launch only with KRA_PHASE3_FIXTURE=1, KRA_PHASE3_HOST=127.0.0.1,
# KRA_PHASE3_PORT=<fixture-port>, KRA_PHASE3_DATABASE=kra_phase3_fixture,
# KRA_PHASE3_USER=fixture_dispatch_login, KRA_PHASE3_PASSWORD=<ephemeral>.
# Set secrets using the fixture runner, not command arguments or source files.
/path/to/disposable/phase3-fixture
```

One exact LF-terminated synthetic NDJSON object per line (maximum 8192 bytes
excluding LF; no unterminated final frame) returns a dispatch decision and
tenant digest, a finish flag, or a generic invalid/unavailable error. Only
`authorized` reads or newly `reserved` mutations permit a synthetic effect
at the separate service boundary; previous, unknown, denied and pending
reservations never replay an effect. The idempotency key, fingerprint and
ticket must be either all null or all digest strings. Ambient PG environment settings are
rejected, no DSN is accepted, and no provider payload is sent or logged.
This is local fixture evidence, not durable live integration approval.

### Protected HTTP fixture flow (separate executable)

Only explicit `go build -tags phase3_http -o <fixture-executable> .` selects the
loopback fixture main. It reuses the protected serviceHandler through explicit
protocol injection. The regular build never selects it, regardless of environment;
the fixture code/CLI are excluded from the production Docker context.
The existing guarded fixture database environment is required along with
`KRA_PHASE3_HTTP=1`, canonical distinct fixture HTTP/effect ports
(`KRA_PHASE3_HTTP_PORT`, `KRA_PHASE3_EFFECT_PORT`), and separate ephemeral
hex64 HMAC key / effect token (`KRA_PHASE3_HMAC_KEY`, `KRA_PHASE3_EFFECT_TOKEN`).
Only synthetic POST PIN-check and NIL-filing routes are available, and only the
native shared PostgreSQL dispatch/finish control plane can authorize the local
loopback counter effect. No taxpayer data or credentials are forwarded. A lost
or unconfirmed write effect is marked unknown; finalization failure remains
blocked without automatic replay. These fixtures do not certify KRA contracts
or enable live traffic.
