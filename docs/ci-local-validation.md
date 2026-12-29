# Local validation before hosted CI

Use a dedicated development environment with the pinned runtimes and locked dependencies. Install Python 3.12 development lock, Node 24.24.0/npm, Go, JDK/Maven, PHP/Composer, Ruby/Bundler, Rust, .NET, and Redis from trusted sources. See each language README and the versioned CI workflow. make validate does static catalog and OSCU inventory validation; make tests runs the full synthetic test matrix and shared loopback contract.

The runner requires all toolchains and a real disposable Redis executable (use KRA_REDIS_FIXTURE_BINARY for an approved local path). Missing runtime, failed tests and missing Redis are failures, not passes. It never requests real KRA credentials, calls real taxpayer services, or provisions paid resources. Node and PHP security audits query public advisory services; Java, Rust, Ruby and Python have separate dependency evidence. Hosted verification and exact built image scans remain independent gates.

The previous manual live OSCU workflow is deliberately excluded pending verified official contracts, subject authorization and a dedicated approved sandbox. A mock run is never substituted for provider acceptance.
