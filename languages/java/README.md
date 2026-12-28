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
