# Local hardening verification — December 28, 2026

Candidate based on main `907dda273cf0fd2012704f0f4f07d6e2c794898b`.

| Runtime | Actual local verification |
|---|---|
| Python 3.12.16 | Fresh hash-locked dependency sync, Ruff passes, 65 pytest cases, shared 22-ID mock HTTP contract and legacy PIN/ID |
| Go 1.22.12 | 10 tests with race detector, go vet, build, shared mock HTTP contract |
| Java 21 | Maven package, 11 tests, packaged Spring Boot local HTTP smoke and shared mock HTTP contract |
| JavaScript | 9 Node tests and shared mock HTTP contract, legacy PIN/ID |
| TypeScript | Strict tsc build and 9 Node tests, shared mock HTTP contract, legacy PIN/ID |
| PHP 8.4.27 | PHP syntax for six source/test files, 18 native policy assertions and 19 HTTP assertions, shared mock HTTP contract; PHPUnit suite not run (tooling unavailable) |
| Ruby 3.3.8 | Frozen checksum-backed Bundler 2.6.7 lock, syntax, 8 RSpec examples and shared mock HTTP contract |
| C#/.NET 10 | SDK 10.0.405, Release build 0 warnings/errors, runtime-specific and shared mock HTTP smoke |
| Rust 1.89.0 | cargo fmt, 3 tests, locked release build, runtime-specific and shared mock HTTP smoke |

The catalog validator confirms 22 unique IDs, 21 mapping slots and nine runtime registrations; only two request mappings backed by the repository's supplied Postman material are nonblank. OpenAPI YAML and JSON agree. Python runtime lock `pip-audit` and TypeScript `npm audit` returned no known vulnerabilities at the time of this local check. This is not a complete security scan of all language dependency graphs or container images.

Negative tests use synthetic local inputs and injected fake transports: duplicate concurrent writes are denied before upstream traffic; context mismatch cannot replay another synthetic OSCU operation; invalid PIN response shape is rejected; unsafe production/mock configuration fails closed; missing service scope denied; consent and body limits enforced. SQLite test uses independent connections and persistent pending/unknown outcomes; the HTTP test harness journal is in memory and synthetic only. No real KRA request, real taxpayer data, official approval, Docker execution, production deployment or full hosted CI success is asserted.

Remaining gates: independently execute full PHPUnit suite, verify hosted workflows and all exact container builds/scans, audit all dependency ecosystems, obtain verified KRA service response schemas/subject authority and actual scoped sandbox/certification evidence, durable distributed operation reconciliation and production approval. The existing separate OSCU feature PR and dependency PRs are not merged by this candidate; reconcile them separately against the new gates before integration.
