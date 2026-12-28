# Java / Spring Boot
Requires Java 21, Maven, and Spring Boot 4.2.1 (Jackson 3). Run `mvn test` and `mvn spring-boot:run`. Configure environment variables from `.env.example` in your shell or secret manager. Demo PIN `A000000000B`, ID `00000000`. Mock checks return synthetic records only.

## Full KRA catalog (22 service IDs)
The template accepts POST /v1/kra/{service-id} with X-API-Key and JSON { "consent": true, "payload": { ... } }. Mutating services additionally require an Idempotency-Key header (16–128 characters). Every live mutation returns HTTP 501 without contacting KRA: durable idempotency, verified contracts and authorized taxpayer context are release gates. Do not interpret the presence of a route as a supported live integration.

Live mode is sandbox only. Key scopes are supplied through PROXY_API_KEY_SCOPES_JSON, a JSON object mapping the lowercase SHA-256 hexadecimal digest of each configured proxy API key to an array of stable catalog service IDs. Missing scopes are denied (403). Authorization status is the only live operation currently enabled when scoped. Generic taxpayer responses and legacy live PIN checks return 501 pending verified schemas and subject authorization. The separate OSCU protocol is not implemented here. No production startup is allowed. Consent cannot be disabled; a boolean alone does not establish lawful consent.

The authorization operation obtains and caches the KRA bearer token on the server; only status metadata is exposed. Never forward or log credentials or tokens. Configure upstream mappings only from verified specifications; no guessed paths are called by this guarded template.

Rate limiting is process-local, 30 requests/minute per authenticated key. Requests are capped at 64 KiB; Spring listens on PORT (default 8000) to match the container configuration. TLS ingress, additional ingress limits, shared rate controls and audited data handling remain deployment requirements. No live KRA acceptance or certification is implied.

## Phase 2 synthetic contract review

From the repository checkout, run `cd languages/java && mvn -Dtest=OfflineReviewTest test`.
The test-source-only native Jackson evaluator reads the shared `contracts/phase2-contract-review.json` and canonical vectors directly. It validates three documentation-derived example projections, denies every other service, and exercises all 52 vectors plus five invalid raw JSON cases. This does not enable or alter HTTP routes and requires no KRA credentials or network access. It is not a provider contract certification or permission to process real taxpayer data.

## Phase 3 isolated PostgreSQL control-plane fixture

The native Java PostgreSQL adapter lives **only in test sources** and is not registered with Spring HTTP routes. It has no provider transport and cannot perform a live tax operation. Run against the dedicated disposable PostgreSQL fixture with the migration, restricted fixture role and SCRAM authentication; do not point it at an application or production database.

From this directory:

```sh
mvn test-compile
mvn -Dtest=FixtureCliTest test
# Supply fixture environment variables through the isolated runner (not shell history).
scripts/phase3-fixture.sh
```

The launcher checks the exact SHA-256s in `phase3-fixture.sha256` before starting the NDJSON CLI. It uses the same Maven repository as the build (set `MAVEN_REPO` for a non-default location). The required explicit environment is `KRA_PHASE3_FIXTURE=1`, `KRA_PHASE3_HOST=127.0.0.1`, `KRA_PHASE3_PORT`, `KRA_PHASE3_DATABASE=kra_phase3_fixture`, `KRA_PHASE3_USER=fixture_dispatch_login`, and an opaque ephemeral `KRA_PHASE3_PASSWORD`. The port must be canonical decimal 1–65535, with no leading zero; the password must be 1–4096 UTF-8 bytes without NUL. Any ambient `PG*` environment variable is rejected. No inherited DSN or URL is used. SCRAM-SHA-256 is required; TLS is disabled solely for this private loopback synthetic fixture.

The CLI accepts the common strict NDJSON dispatch and finish actions (at most 8192 payload bytes excluding the mandatory LF; dispatch idempotency fields must be all null or all digests) and binds all parameters to the qualified `kra_fixture.dispatch` and `kra_fixture.finish` functions using native pgJDBC. A decision is returned only after successful database commit. Invalid input or configuration returns a generic invalid result; query/connection/commit failures return a generic unavailable result. No raw credentials, subject identifiers, SQL error or provider response is printed. The CLI has no tax effect; reserved/authorized fixture decisions cannot themselves enable production processing.

The test-only JDBC dependency pins version 42.7.15 ([official security release](https://jdbc.postgresql.org/changelogs/2026-11-23-42.7.15-release/), CVE-2026-134841 through CVE-2026-134848). Its Maven Central signature was verified against the [published signing-key fingerprint](https://jdbc.postgresql.org/security/), `86C0144909739E0EE3D1B545305F296EAC47556B`. Driver and required checker-qual 3.55.1 Maven SHA-1 metadata matched the downloaded files; both yielded no matching advisories in an OSV Maven batch query at verification time. The lock additionally records SHA-256 for these exact JARs and all three JSON library JARs used by the standalone fixture CLI. This is not a full deployment or database release security assessment.

### Protected Spring HTTP fixture (test sources only)

The explicit `ke.co.krapin.fixture.FixtureHttp` launcher installs the test-source backend into the existing generic KRA controller route; it binds only 127.0.0.1 and accepts only two synthetic POST operations. No runtime environment flag activates it in the packaged application. The fixture accepts no real taxpayer identifiers and transmits only the fixed read/write kind to a separate loopback synthetic-effect sink.

Run the native unit and adapter tests with `mvn test`. The shared HTTP runner starts `FixtureHttp` with the Maven test classpath (test classes, main classes, and resolved test dependencies). In addition to the explicit database settings above, it requires `KRA_PHASE3_HTTP=1`, canonical `KRA_PHASE3_HTTP_PORT` and `KRA_PHASE3_EFFECT_PORT` on distinct local ports, and 64-character lowercase hexadecimal ephemeral values for `KRA_PHASE3_HMAC_KEY` and `KRA_PHASE3_EFFECT_TOKEN`. Never configure these against live services. Provide secrets through the isolated runner's environment, not shell history.

Input is strictly validated before controller dispatch, including duplicate JSON keys, mandatory true consent, exact synthetic fields, a bounded raw body, one synthetic API credential and, for writes, one valid idempotency key. The server derives context, credential, idempotency, fingerprint and reservation-ticket digests using HMAC-SHA256. Authorization and reservation are committed through the native PostgreSQL fixture adapter before any effect. Successful writes are recorded only after a 204 from the fixed loopback sink; ambiguous results become unknown without automatic retry. Production routes continue to use the original safeguards and do not include this backend, input filter, or the test-only driver.

## Phase 4 OSCU redacted example evidence

Run `mvn -Dtest=Phase4OscuExamplesTest,DirectOscuClientTest test` from this directory. The tests consume the common redacted example fixture in `contracts/fixtures/phase4-oscu-examples.json` at the repository root. All 23 native SDK calls use a synthetic mocked transport that inspects the exact example-shaped JSON payload, HTTP method, path, token request and expected header names. The initialization example uses only the application-ID context header. The malformed insurance example retains its evidence flag and field name; neither it nor any normalized payload establishes an official request validation schema or provider success response.

All eleven mutating calls require explicit confirmation before the simulated token request. Any non-2xx mutation result, malformed/empty/oversized JSON or uncertain transport failure maps to an unknown outcome with no automatic retry. The synthetic SDK bounds JSON bodies at 64 KiB and rejects duplicate and trailing JSON on responses. No default transport or live operation is enabled, and no response example or certification claim is inferred from these tests.

## Phase 5 synthetic OSCU token lifecycle

The Java native client uses a synchronized cache with a monotonic expiry deadline, measured conservatively from before token dispatch. Expiry must be a JSON integer or canonical positive decimal string between 1 and 86,400 seconds; no default expiry or permissive coercion is used. Bearer values are limited to 4,096 ASCII token characters, and the token response uses a strict JSON parser with a separate maximum 16 KiB (operation responses remain capped at 64 KiB). Valid cached generations are reused until the refresh window; an explicit later operation refreshes a short-lived or invalidated token. A 401 never automatically replays an operation, and a delayed 401 cannot evict a newer cached generation.

Run `mvn -Dtest=Phase5OscuTokenTest test` for synthetic cache reuse, refresh, token/authentication failure, 401 prevention of replay, concurrent single-flight and stale-401 tests. The token endpoint must return exactly HTTP 200. The same suite runs all 57 common raw token response vectors from `contracts/fixtures/phase5-oscu-token-vectors.json` through the actual SDK and checks the nine accepted cases and zero operation dispatches for all rejected cases. These are synthetic transport checks, not evidence of authenticated KRA acceptance.
