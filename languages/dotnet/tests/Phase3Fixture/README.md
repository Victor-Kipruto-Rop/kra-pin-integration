# C# Phase 3 synthetic PostgreSQL fixture adapter

An isolated test-only .NET 10 console project with pinned Npgsql dependency.
The project is excluded from the web app build and Docker runtime. No provider
call, HTTP route, live credential management or production effect is implemented.

Use only the shared approved disposable fixture database runner. The adapter
accepts KRA_PHASE3_FIXTURE=1, host exactly 127.0.0.1, a valid port,
database exactly kra_phase3_fixture, role exactly fixture_dispatch_login
and an opaque ephemeral KRA_PHASE3_PASSWORD (1–4096 UTF-8 bytes, no NUL). No DSN
is read; ambient PG* variables are rejected and the port must be canonical
decimal. The driver checks the effective database, login/session roles and
loopback address/port inside each explicit transaction before calling a function. The CLI accepts
synthetic digest-only dispatch/finish NDJSON (8,192-byte max lines, LF required,
all three idempotency fields null or all present), calls the two schema-qualified
functions with typed parameters, and emits only decision/tenant, finished, or
generic invalid/unavailable JSON records. Successful results are emitted only after
commit succeeds. It never retries or infers effects.

Build and non-network input checks:

    dotnet restore tests/Phase3Fixture/Phase3Fixture.csproj --configfile tests/Phase3Fixture/NuGet.config --locked-mode
    dotnet build tests/Phase3Fixture/Phase3Fixture.csproj -c Release --no-restore
    python3 tests/Phase3Fixture/smoke.py

The smoke test uses a deliberately non-listening loopback port. Real disposable
PostgreSQL behavior is exercised separately by the shared fixture runner.
The fixture interface accepts precomputed test digests only; never expose it to
application clients. Production authorization, durable effect handling and
real provider acceptance remain separate gates.
