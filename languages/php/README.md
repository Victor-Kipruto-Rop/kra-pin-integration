# PHP sandbox adapter

PHP 8.2+ and cURL. Install the pinned development dependencies from the committed
`composer.lock` with `composer install --no-interaction`. Run
`composer check-platform-reqs` and `composer test`; run
`composer audit --locked` to check currently published advisories. Export values
from .env.example and launch the local-only development server:
`php -S 127.0.0.1:8000 -t public`. Demo PIN A000000000B; ID 00000000.

- All 22 canonical catalog IDs are registered. Unknown IDs return 404.
- Proxy API keys are required. Sandbox live keys must contain at least 32
  characters and have explicit service scopes in PROXY_API_KEY_SCOPES_JSON.
  This is a JSON object mapping lowercase SHA-256 digests of each API key
  to arrays of service IDs. Empty/default or missing scopes deny access to
  live operations. Never share actual keys or digests publicly.
- Every protected request requires boolean consent=true. This assertion is not
  evidence of valid legal consent or authenticated taxpayer ownership.
- Requests are bounded to 64 KiB and must be JSON objects. PIN input must match
  the strict shape; ID input and taxpayer type have explicit format checks.
- Only the scope-authorized GavaConnect token acquisition metadata operation
  can call the sandbox upstream in nonmock mode. The bearer token is never
  returned. No taxpayer reads or filings are dispatched: verified official
  request/response schemas, per-taxpayer authorization, durable mutation
  idempotency and unknown-outcome reconciliation are required first.
- No raw KRA payloads are cached to disk. The per-host rate limiter persists only
  quota timestamps in a private directory; it is not a distributed limiter.
- Mutating requests validate Idempotency-Key syntax but always fail closed in
  mock and nonmock. Unknown mappings remain unconfigured and no paths are invented.
- Production startup/configuration is explicitly blocked, including the built-in
  PHP CLI server. A reviewed PHP-FPM deployment, shared distributed controls,
  upstream approval and real integration acceptance are still required.
- Direct OSCU is separate and not implemented in PHP. Do not forward OSCU
  routes or credentials to GavaConnect.
