# Ruby / Rack service

Requires Ruby 3.3+. Run `bundle install`, export variables from `.env.example`, then `bundle exec rackup -o 127.0.0.1 -p 8000`. Tests: `bundle exec rspec`. Demo PIN A000000000B; ID 00000000. Demo results are synthetic, not KRA verification.

## Full KRA catalog (22 service IDs)

This template exposes POST /v1/kra/{service-id} for the shared catalog. Send X-API-Key, Content-Type: application/json, and JSON { "consent": true, "payload": { ... } }. Mutating services require an Idempotency-Key header (16–128 bytes); real mutations remain disabled until durable idempotency and approved KRA contracts exist. The service returns HTTP 501 for unsupported operations, not fabricated success.

## Release safety

Production startup is disabled. In sandbox, mock mode permits synthetic PIN lookups on the two legacy PIN routes. With mock mode disabled, use high-entropy keys (at least 32 bytes), actual authorized KRA credentials, and `PROXY_API_KEY_SCOPES_JSON`: a JSON object keyed by full SHA-256 hex digest of each proxy key, with arrays of allowed stable service IDs. The authorization catalog operation may request a scoped sandbox OAuth token and returns metadata only. The token does not leave the server.

A configured mapping alone cannot establish verified response semantics, lawful taxpayer access, or tenant authorization. All live taxpayer reads and mutations intentionally fail closed pending those gates. The mapping variables are reserved for future verified contracts. Consent must be the literal Boolean true; malformed or oversized bodies are rejected, responses use no-store, and rate limiting is process-local. Do not use the local limiter for distributed enforcement.

### Offline OSCU OAuth fixture policy

The synthetic OSCU SDK requires an injected fixture transport; it never uses real provider credentials or default network access. Token fixture responses must contain a valid RFC 6750 bearer token of at most 4,096 bytes and explicit positive integer or canonical decimal-string `expires_in` in 1–86,400 seconds. Its local monotonic cache caps lifetime at 3,600 seconds and refreshes conservatively within a 60-second margin. A 401 invalidates that token without replaying the operation. These are local fixture safety limits, not verified KRA OAuth contracts or authorization to go live.
