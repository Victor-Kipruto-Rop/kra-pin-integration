# Getting started safely

Follow the [root README](../README.md) for a local mock setup and the language-specific guides for toolchains. Do not send real taxpayer PINs or IDs.

For future integration, register an authorized application via [developer.go.ke](https://developer.go.ke/) and obtain subscribed services, exact API specifications, approved synthetic test data and approved sandbox credentials. The original seven backends allow only scoped sandbox authorization metadata outside mock mode. All live taxpayer reads and writes remain blocked; C# and Rust are offline only. Do not change the block simply by filling in endpoint mappings. The old `scripts/probe_sandbox.py` intentionally refuses to send taxpayer requests.

Before enabling service-specific access, verify request/response schemas, error semantics, taxpayer authority, service scopes, lawful processing, rate limits, duplicate protection and KRA approval. See [release gates](../PRODUCTION_READINESS.md).
