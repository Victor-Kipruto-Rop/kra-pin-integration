# KRA GavaConnect integration templates

> **Unofficial, non-production integration toolkit. No live taxpayer service or tax submission is certified or enabled.** [Release gates](PRODUCTION_READINESS.md)

Independent backend reference templates for the repository's 22 KRA service identifiers. Use them to build and test your own authorized integration without putting KRA credentials in a browser or mobile application. This community project is not affiliated with KRA and does not scrape iTax.

## Backends

| Runtime | Location | Current runnable scope |
|---|---|---|
| Python / FastAPI | `server/` | Mock PIN and ID; scoped sandbox token metadata |
| Go / net/http | `languages/go/` | Mock catalog guard; scoped sandbox token metadata |
| Java / Spring Boot | `languages/java/` | Mock PIN and ID; scoped sandbox token metadata |
| JavaScript / Node.js | `languages/javascript/` | Mock PIN and ID; scoped sandbox token metadata |
| TypeScript / Node.js | `languages/typescript/` | Mock PIN and ID; scoped sandbox token metadata |
| PHP | `languages/php/` | Mock PIN and ID; scoped sandbox token metadata |
| Ruby / Rack | `languages/ruby/` | Mock PIN and ID; scoped sandbox token metadata |
| C# / ASP.NET Core | `languages/dotnet/` | Offline mock PIN/ID and catalog guards only |
| Rust / Axum | `languages/rust/` | Offline mock PIN/ID and catalog guards only |

All nine recognize the same 22 catalog IDs and package synthetic-only fixtures for the separate 23-operation OSCU automated-testing inventory. This is **route coverage**, not 22 operational KRA integrations. The historical mapping inventory includes two request examples from supplied Postman material; the remaining 19 nonauthorization paths are intentionally blank. The official VAT exemption path differs from that supplied mapping; see the [public contract inventory](docs/public-contract-discovery.md). Current implementations reject live taxpayer reads and writes (HTTP 501), including when path mappings are configured. OAuth metadata is only returned by the seven original runtimes in a configured, scoped sandbox; Rust and .NET are mock-only.

## Local example (Python)

```bash
cd server
python3.12 -m venv .venv
. .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
export KRA_ENVIRONMENT=sandbox KRA_MOCK=true
export PROXY_API_KEYS="$(python -c 'import secrets; print(secrets.token_hex(32))')"
uvicorn app.asgi:app --host 127.0.0.1 --port 8000
```

In another shell with the same disposable key exported:

```bash
curl -X POST http://127.0.0.1:8000/v1/pin/verify \
  -H "X-API-Key: $PROXY_API_KEYS" -H 'Content-Type: application/json' \
  -d '{"pin":"A000000000B","consent":true}'
```

Synthetic data only. `A000000000B` and `00000000` are local fixtures, not real taxpayer records. A PIN lookup is not proof of identity or tax compliance. Each language has its own setup guide, Dockerfile and test suite. The local Compose files bind to loopback only.

## Shared API and safety model

- `GET /health` reports process health and mock/sandbox status, not KRA connectivity.
- `POST /v1/pin/verify` and `/v1/pin/verify-by-id`: synthetic fixtures where supported.
- `POST /v1/kra/{service-id}`: explicit boolean consent and `{ "payload": {} }`; mutations also require an idempotency header. Unverified operations are blocked and never produce fabricated filing or payment success.
- API keys are caller secrets. Scope configuration is `PROXY_API_KEY_SCOPES_JSON`: JSON object mapping SHA256 hex digest of the exact raw API key to an array of catalog IDs. Live authorization requires an explicit grant; Rust/.NET require scopes even for mock. Scope alone does not establish taxpayer authority.
- Bounded request handling, process-local rate limits, no-store responses, redacted errors and no raw KRA payload sharing. Process-local controls are not distributed production protections.
- The explicitly injected Python Phase 3 synthetic OSCU harness adds durable SQLite authority, scoped key lifecycle, consent, audit and reservations. All nine native adapters now share an isolated PostgreSQL transaction reference, with cross-runtime concurrency and crash recovery tests; isolated Redis tests verify separate state behavior. None is connected to live KRA or released for production; pending and unknown mutations never automatically retry.

[Ordered implementation plan](IMPLEMENTATION_PLAN.md) · [Phase 3 state reference](docs/phase3-state-reference.md) · [Nine-runtime state conformance](docs/phase3-nine-runtime-integration.md) · [Protected HTTP fixture integration](docs/phase3-protected-http.md) · [Shared API contract](contracts/openapi.yaml) · [catalog](contracts/kra-services.json) · [contract status](docs/kra-service-contract-status.md) · [OSCU inventory](contracts/etims-oscu-direct.endpoints.json) · [OSCU Phase 4 source review](docs/phase4-oscu-contract-review.md) · [Phase 5 local sandbox acceptance](docs/phase5-sandbox-acceptance.md) · [Phase 6 operational rehearsal](docs/phase6-operational-readiness.md)

## Validation

`python scripts/validate-catalog.py` checks the catalog, mapping provenance allowlist, schemas and runtime registrations. `python scripts/run-contract.py --legacy --cwd languages/javascript -- node src/server.js` launches a disposable mock instance and exercises the same synthetic HTTP cases across all 22 catalog operations, then stops it. Omit `--legacy` for Go. No external KRA operation is tested by these checks.

See [feature parity](FEATURE_PARITY.md), [security](docs/security.md), [compliance](docs/compliance.md), [production readiness](PRODUCTION_READINESS.md), [development status](IMPLEMENTATION_STATUS.md) and [contributing](CONTRIBUTING.md).

## Official integration prerequisites

Register through [KRA's developer portal](https://developer.go.ke/), get the current service specifications and app subscriptions, verify request/response schemas and permissions, and test with authorized synthetic sandbox data. Separate OSCU integration requires [KRA testing and certification](https://www.kra.go.ke/business/etims-electronic-tax-invoice-management-system/learn-about-etims/etims-system-to-system-integration). Never guess APIs or assume approval. Production startup is deliberately rejected until a reviewed release changes that policy with evidence.

MIT license.

### Release review

The [Phase 7 review](docs/phase7-release-review.md) documents the exact earlier candidate, open PRs, locally verified denial behavior and release blockers. [Release evidence template](ops/phase7-release.example.json) is intentionally blank and cannot authorize a deployment.

The [Phase 1 supply-chain follow-up](docs/phase1-supply-chain-follow-up.md)
records upstream OS scans, compiler upgrades, pinned base images and the
remaining exact-image security gate. Base-image scans are not application
image scans. The release remains disabled.
