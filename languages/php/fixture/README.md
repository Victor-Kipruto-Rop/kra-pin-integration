# PostgreSQL fixture bridge (Phase 3)

This **test-only** PHP CLI is separate from the public service and OSCU SDK.
It is not a live KRA adapter or production authentication boundary. It
does not expose any web route, generate taxpayer digests from public inputs,
provision users, or connect to a provider. Its sole purpose is to exercise the
repository's disposable synthetic acceptance database with native PDO and
parameterized calls to `kra_fixture.dispatch` and `kra_fixture.finish`.

Use PHP 8.2+ with the matching native `pdo` and `pdo_pgsql` extensions
installed from trusted distribution packages; these are fixture-only platform
dependencies, not new Composer packages or runtime requirements. The standard
Composer lock remains unchanged. Do not install extensions globally solely to
run these fixtures. Real acceptance requires an isolated PostgreSQL test
instance prepared by the common fixture runner with restricted function grants.

The common runner must set `KRA_PHASE3_FIXTURE=1`,
`KRA_PHASE3_HOST=127.0.0.1`, `KRA_PHASE3_PORT` to the temporary listener port,
`KRA_PHASE3_DATABASE=kra_phase3_fixture`, and
`KRA_PHASE3_USER=fixture_dispatch_login`. Supply the opaque ephemeral password
as `KRA_PHASE3_PASSWORD` (never a DSN, command-line argument or log).
No other host, database, role or port syntax is accepted; inherited `PG*`
environment variables are rejected. The password must be nonempty UTF-8 of at
most 4096 bytes without NUL. Statement and lock timeouts are 5 and 3 seconds.
The connected
database identity is checked before any dispatch. TLS is intentionally disabled
only for the dedicated loopback fixture; do not reuse this code in production.

Run `php fixture/run.php`; the runner sends newline-delimited synthetic JSON
commands via standard input and parses one JSON result per line on stdout.
Each UTF-8 frame must be LF-terminated and contain at most 8192 payload bytes.
The adapter rejects unknown fields, duplicate JSON member names, invalid
digests and operations. Dispatch inputs comprise action, credential, operation,
context, purpose, idem_key, fingerprint, ticket; the last three must be all
null for reads or all valid digests, never mixed. Finish requires action, tenant, operation, idem_key, ticket, state.
Only the terminal completion states completed and unknown are accepted. The
returned decision and tenant association are validated before commit, and no
decision is emitted until the explicit transaction has committed.
The restricted DB functions atomically decide authorization, consent, quotas,
reservations and completion. The adapter never retries database errors.
Invalid configuration or messages produce `{"error":"invalid"}`; an unavailable database or ambiguous commit
condition produces `{"error":"unavailable"}` and fails closed. No credentials,
request content, driver error details, or taxpayer information are written to
logs. The common runner should independently verify concurrency, durability,
least-privilege and isolation on the disposable database.

## Synthetic HTTP conformance bridge

The separate `http-router.php` is outside the public document root and excluded
from the standard Docker build context. It explicitly creates a fixture
handler and injects it into the existing protected front controller. Merely
setting environment variables in a normal public process cannot activate the
handler. The test runner must additionally set `KRA_PHASE3_HTTP=1` and a
canonical distinct `KRA_PHASE3_HTTP_PORT`, `KRA_PHASE3_EFFECT_PORT`,
`KRA_PHASE3_HMAC_KEY` and `KRA_PHASE3_EFFECT_TOKEN` (each latter value exactly
64 lowercase hexadecimal characters). All three listener ports must differ.
Use a dedicated loopback listener and discard built-in access/error logs:

```sh
php -S "127.0.0.1:$KRA_PHASE3_HTTP_PORT" -t public fixture/http-router.php 2>/dev/null
```

Run only the common disposable fixture runner. Scope, subject/context,
consent records, quota and idempotency decisions come from the restricted
PostgreSQL functions. A valid fixture reservation or authorization permits only
a synthetic loopback effect; the HTTP layer cannot call KRA. It emits no raw
credentials, digests or provider records. Writes are finalized using the
reserved ticket and only replay safe completed metadata, never an effect.
No retry or redirect occurs. A failed or deliberately uncertain submitted
effect is retained as unknown; completion failure remains unavailable.
If using multiple built-in PHP workers for concurrent tests, the runner must
terminate the entire process group on cleanup. This is not a supported
deployment server or production authorization mechanism.
