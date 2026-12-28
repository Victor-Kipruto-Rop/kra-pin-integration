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
