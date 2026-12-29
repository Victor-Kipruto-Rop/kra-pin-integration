# Security model and limitations

Every protected HTTP operation authenticates a proxy key. The scope map binds SHA256 digests of the exact keys to catalog IDs. Non-mock mode requires explicit per-key service scopes and high-entropy secrets. Rust and .NET require scopes in their offline mock implementations too. Scope validation is not proof of direct taxpayer authority.

The templates enforce strict boolean consent, bounded inputs, rate quotas, no-store responses, and redacted errors. They never return a bearer token. Unverified taxpayer operations return 501 and production is blocked. Do not treat a request's consent boolean as proof of lawful consent. Do not log, commit or share real identifiers, account data, token credentials or raw payloads.

A production release requires per-taxpayer and branch authorization, secure secret rotation, response minimization, centralized rate limiting, durable write reconciliation, egress/redirect restrictions, TLS, observability, independent security review, retention and backup/restore testing. The Python SQLite reservation journal tests atomic request digest/context binding and uncertain outcomes using synthetic fixtures, not a distributed production service. No full raw response is written to that journal.

Run each server behind loopback during local acceptance. Do not expose health or development servers publicly as production services. See [release gates](../PRODUCTION_READINESS.md).
