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
