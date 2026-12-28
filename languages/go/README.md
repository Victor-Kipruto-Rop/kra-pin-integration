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
