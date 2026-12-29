# Architecture

Nine independent server templates share a language-neutral catalog and API contract. They do not depend on a running Python proxy. Python is the designated reference implementation; TypeScript generates the checked-in independent JavaScript implementation.

```mermaid
flowchart LR
  A[Calling server] --> B[Proxy key and service scopes]
  B --> C[Bounded JSON and consent]
  C --> D{Operation policy}
  D -->|synthetic PIN| E[Mock fixture]
  D -->|authorized sandbox OAuth only| F[Bounded token client]
  F --> G[Metadata only]
  D -->|unverified taxpayer read or write| H[501 fail closed]
```

Rust and .NET are offline-only and do not implement upstream token traffic. Python direct OSCU descriptors and the idempotency journal are used for synthetic acceptance; actual device operations remain gated. The shared fixture runner creates a new local mock process, verifies all 22 catalog guards and optional legacy PIN routes with randomized keys, and shuts down.

For a future production integration, add official per-operation contracts, verified subject authority, durable distributed controls and measured deployment/security evidence before opening any live service gate.
