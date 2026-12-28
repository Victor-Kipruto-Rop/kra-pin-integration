# Rust — Axum offline backend

An independent Rust/Axum implementation of the HTTP interface. **Offline sandbox mock only.** It cannot start in production or with KRA_MOCK=false and cannot contact KRA. Do not submit taxpayer data.

- GET /health returns mock status and 22 registered catalog IDs.
- POST /v1/pin/verify and /v1/pin/verify-by-id exercise synthetic fixture A000000000B / 00000000 (KE).
- POST /v1/kra/{service} authenticates and validates service scope, object payload, consent and idempotency header where applicable, then returns 501. No real operation or successful tax filing is simulated.
- Scoped SHA256 key matching, strict consent, 64 KiB request body cap, body timeout, duplicate top-level JSON property rejection, no-store headers, 30 requests/minute per configured key in process. No taxpayer or authorization payloads persist. Not a distributed limit.

Run from this directory with Rust 1.89.0 or a compatible newer toolchain:

```sh
export KRA_ENVIRONMENT=sandbox KRA_MOCK=true
export PROXY_API_KEYS="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export PROXY_API_KEY_SCOPES_JSON="$(python3 -c 'import os,hashlib,json; print(json.dumps({hashlib.sha256(os.environ["PROXY_API_KEYS"].encode()).hexdigest():["pin-checker-by-pin","pin-checker-by-id"]}))')"
cargo run --locked
```

Use a fresh synthetic key (32–256 bytes); a comma-separated set must include an exact lowercase SHA256 hash to nonempty unique service ID array for every key.

```sh
cargo test --locked
cargo build --release --locked
python3 tests/smoke.py
docker build -t kra-rust .
docker run --rm -p 127.0.0.1:8000:8000 -e KRA_ENVIRONMENT -e KRA_MOCK -e PROXY_API_KEYS -e PROXY_API_KEY_SCOPES_JSON kra-rust
```

Rust build and synthetic loopback evidence does not establish upstream API connectivity, certification, production access, or real identity verification.

## Synthetic direct OSCU fixture SDK

The library module `kra_proxy::oscu` includes an exact packaged copy of the 23-operation direct OSCU inventory. It is separate from the 22 GavaConnect routing IDs. `OscuFixtureClient` validates a fixture app ID and the operation-specific context header names, accepts only bounded JSON object payloads, and requires explicit confirmation for a simulated mutation. Callers must pass an explicit closure that returns **synthetic** responses. No OAuth/token flow or HTTP client exists in this SDK; it does not add HTTP routes or establish certification. Any non-2xx, transport failure, oversized, empty or malformed mutation response becomes `OutcomeUnknown`; the SDK never retries. Never use real taxpayer information or credentials. A valid fixture response is labeled synthetic and is not evidence of KRA acceptance.

```rust
use kra_proxy::oscu::{OscuFixtureClient, FixtureResponse};
use serde_json::json;
use std::collections::BTreeMap;

let client = OscuFixtureClient::new("fixture-app").unwrap();
let response = client.invoke(
    "oscu-initialization",
    json!({"fixture": true}),
    &BTreeMap::new(),
    true,
    &mut |_fixture_request| Ok(FixtureResponse {
        status: 200,
        body: br#"{"fixture":true}"#.to_vec(),
    }),
).unwrap();
assert!(response.synthetic);
```

## Phase 3 synthetic PostgreSQL control-plane fixture

`examples/phase3_fixture.rs` is a test-only NDJSON adapter using the pinned native Rust PostgreSQL driver (dev dependency). It is **not** an HTTP endpoint or production control plane. Build with `cargo build --locked --example phase3_fixture` and execute the built example through the shared disposable PostgreSQL fixture runner. The runner must supply the exact fixture-only environment: `KRA_PHASE3_FIXTURE=1`, `KRA_PHASE3_HOST=127.0.0.1`, an explicit `KRA_PHASE3_PORT`, `KRA_PHASE3_DATABASE=kra_phase3_fixture`, `KRA_PHASE3_USER=fixture_dispatch_login`, and an opaque ephemeral `KRA_PHASE3_PASSWORD`. Use a canonical decimal port (no leading zeroes) and a valid UTF-8 password of 1–4096 bytes without NUL. Ambient PG-prefixed variables are rejected. Each line must have a terminating LF and contain at most 8192 bytes excluding LF. No password or raw errors are printed. Use only synthetic digest identifiers supplied by the trusted fixture runner; do not accept caller-provided digests in a real product. The driver invokes only parameterized `kra_fixture.dispatch` and `kra_fixture.finish`; it validates the effective database, current/session user, server address and port within the transaction, and reports results only after explicit commit acknowledgment. It does not retry failed operations or integrate with KRA.

Unit-check the bounded parser and configuration with `cargo test --locked --example phase3_fixture`. Actual database acceptance requires the independently provisioned synthetic fixture database.

### Protected HTTP acceptance harness (fixture-only)

The same example has an explicit HTTP mode, compiled separately from the image's normal binary. In addition to the preceding isolated PostgreSQL configuration, the shared acceptance runner supplies `KRA_PHASE3_HTTP=1`, canonical loopback ports `KRA_PHASE3_HTTP_PORT` and `KRA_PHASE3_EFFECT_PORT`, and ephemeral 64-character lowercase hexadecimal `KRA_PHASE3_HMAC_KEY` and `KRA_PHASE3_EFFECT_TOKEN`. All ports must differ. No fixture activation exists in the normal server; the example and native PostgreSQL dependency are excluded from the production image. The harness shares protected Axum route registration, but accepts only the two synthetic fixture operations. It uses actual PostgreSQL transactions, a fixed one-shot loopback effect recorder and no KRA transport. A write cannot proceed without a committed reservation; an unconfirmed write is recorded as unknown and never retried. The HTTP results are synthetic, and are not a real PIN verification or tax filing.

## Phase 4 collection example-shape verification

`cargo test --locked --test phase4_oscu` checks the 23 shared redacted official collection example shapes against the actual native OSCU fixture SDK, including method/path/header parity and payload preservation. All 11 writes require explicit confirmation and classify uncertain responses as unknown without replay. The malformed source examples (including insurance field naming) remain evidence, not validated real schemas. The collection provides no response examples; these synthetic success/failure fixtures establish neither provider acceptance nor live contract coverage.

## Phase 5 fixture authorization boundary

`cargo test --locked --test phase5_auth` tests the existing pre-issued synthetic application identifier and operation-specific context headers. Authentication remains **unavailable for real upstream requests**: there is no OAuth client, bearer token injection, token acquisition, expiry/refresh/cache state, or token lifetime verification. Unexpected credentials and invalid/missing header values are rejected before the fixture closure. For every operation, a fixture 401 or transport failure is classified conservatively (unknown for writes; rejected/transport failure for reads) and causes exactly one invocation, without a credential refresh or replay. These tests are not authenticated sandbox evidence; real auth requires the verified provider contract and approved credentials.
