# Capability parity

Every backend recognizes the repository's 22 stable catalog IDs. This is not live KRA service coverage.

| Capability | Python | Go | Java | JS | TS | PHP | Ruby | C# | Rust |
|---|---|---|---|---|---|---|---|---|---|
| Health, API keys, scope policy, consent, catalog validation | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Synthetic PIN and ID | Yes | No legacy route | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Scoped sandbox OAuth metadata | Yes | Yes | Yes | Yes | Yes | Yes | Yes | No | No |
| Native synthetic PostgreSQL dispatch/finish integration | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Synthetic protected catalog HTTP + native state/effect flow | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| Live taxpayer data or mutations | Gated | Gated | Gated | Gated | Gated | Gated | Gated | Gated | Gated |
| Production | Gated | Gated | Gated | Gated | Gated | Gated | Gated | Gated | Gated |

All nine package the 23-operation OSCU automated-testing inventory with synthetic-only SDK fixture handling. All 23 official collection request shapes are exercised in native fixture tests; there are no official automated-testing response examples. Python also provides an API fixture harness. It includes an atomic SQLite reservation journal with digest/state persistence to test duplicate and uncertain outcomes; never treat this as distributed production readiness. All nine now have synthetic native PostgreSQL adapters tested against a single shared disposable cluster. Actual live submissions still reject all writes before provider access. Protected HTTP fixture flows now call the shared state controls and a separate synthetic loopback effect service. Actual live-provider activation remains gated.

Phase 5 local acceptance adds a bounded two-tenant HTTP/DB fixture run and an explicit provider-not-run matrix. Scripted token acquisition is tested in eight SDKs; Rust deliberately uses pre-issued synthetic context, not OAuth. Per-operation response schema, taxpayer authority, real sandbox evidence, shared limits, durable write reconciliation and official production approval remain essential. Some language test runtimes and all Docker build/scan gates still need independent verification. See [production readiness](PRODUCTION_READINESS.md).
