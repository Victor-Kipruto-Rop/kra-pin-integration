# C# / .NET 10 — offline backend reference

An independently runnable ASP.NET Core server that implements the common HTTP interface without contacting KRA. It intentionally **cannot start in live sandbox or production mode**: official upstream contracts, taxpayer authorization, durable operation reconciliation and approval have not been verified. Do not use it to process real taxpayer data.

- `GET /health`: status, sandbox/mock flags and 22 stable catalog identifiers.
- `POST /v1/pin/verify`: synthetic PIN `A000000000B`.
- `POST /v1/pin/verify-by-id`: synthetic ID `00000000` with type `KE`.
- `POST /v1/kra/{service}`: authenticates, checks scope, consent, payload and write idempotency header, then returns 501. It never simulates a successful filing, issues a token or submits a write.
- 64 KiB body cap, JSON depth cap, constant-time key-digest matching, per-service hashed scopes, 30 requests/minute per key per process, no-store responses, no access logging. No taxpayer data is persisted. Rate limiting is process-local, not a distributed production control.

## Run locally

Install a supported .NET 10 SDK. Generate synthetic secrets and grant only desired scopes:

```bash
cd languages/dotnet
export KRA_ENVIRONMENT=sandbox KRA_MOCK=true PORT=8000
export PROXY_API_KEYS="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export PROXY_API_KEY_SCOPES_JSON="$(python3 -c 'import os,hashlib,json; print(json.dumps({hashlib.sha256(os.environ["PROXY_API_KEYS"].encode()).hexdigest():["pin-checker-by-pin","pin-checker-by-id"]}))')"
dotnet run
```

Use only local synthetic inputs:

```bash
curl -s http://localhost:8000/v1/pin/verify \
  -H "X-API-Key: $PROXY_API_KEYS" -H 'Content-Type: application/json' \
  -d '{"pin":"A000000000B","consent":true}'
```

The service listens on the configured port; bind the container only to loopback when testing. For multiple comma-separated keys, the scope JSON must contain one lowercase SHA256 hash per key, each mapped to a nonempty array of exact service IDs from the repository catalog. Raw keys must be 32–256 characters; don't commit credentials.

```bash
dotnet build -c Release
python3 tests/smoke.py
docker build -t kra-dotnet .
docker run --rm -p 127.0.0.1:8000:8000 -e KRA_ENVIRONMENT -e KRA_MOCK -e PROXY_API_KEYS -e PROXY_API_KEY_SCOPES_JSON kra-dotnet
```

The test suite uses disposable random local keys and synthetic fixtures. It does not establish KRA connectivity or production readiness. No production approval is implied by this template.

## Optional synthetic OSCU SDK

`OscuClient.cs` loads the embedded 23-operation source inventory and exposes
`KraProxy.Oscu.DirectOscuClient` with an explicitly constructed, sealed
`OscuFixtureTransport` queue. It records fixture requests in memory for
assertions. Provide only synthetic data and credentials. The SDK is not
registered with the HTTP application, has no network transport and cannot
make live KRA requests.

The client validates documented context headers and object payloads; simulated
mutations need explicit confirmation. Token failures occur before operation
dispatch. Any failed, empty or malformed operation result after a simulated
mutation is outcome-unknown; there are no retries. Structured fixture responses
are not proof of an actual KRA business outcome, official contract, or certification.

Run the standalone no-NuGet-package smoke project with `dotnet run -c Release
--project tests/OscuSmoke/OscuSmoke.csproj` from this directory.

The smoke suite loads all 23 redacted request examples from the Phase 4
collection fixture, compares method, path, headers and exact serialized payload
against the inventory, and exercises explicit confirmation and failure/no-replay
on all 11 write operations. The example fixture includes malformed raw JSON
and a non-variable branch header from the source collection. These are retained
as evidence of documentation limitations, not treated as validated provider
schemas. The sample success envelope is synthetic; the source collection
contains no response examples.

Each explicit SDK invocation requests a fresh scripted token; there is no token
cache, refresh flow or automatic replay after a 401. The fixture validates
`access_token` as a bounded ASCII bearer token (1–4096 characters) and requires
`expires_in` as an integer or canonical decimal string between 1 and 86400
seconds, without a default. It rejects duplicate JSON keys, malformed token
responses and auth failures before dispatching operations. These are local
fixture safeguards, not a live OAuth lifecycle or provider certification.

The shared Phase 5 token vectors exercise 57 exact scripted HTTP status/body
pairs. Token responses must be HTTP 200 and valid UTF-8, within 16 KiB
(separate from the 64 KiB operation-response limit). Tests cover the exact
16 KiB boundary and verify that rejected auth never dispatches an operation.
