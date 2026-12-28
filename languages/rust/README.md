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
