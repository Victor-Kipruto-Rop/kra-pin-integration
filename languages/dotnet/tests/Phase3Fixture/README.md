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

## Protected HTTP fixture

The separate console executable can be launched with the explicit argument
--http and KRA_PHASE3_HTTP=1 in addition to the strict fixture DB environment.
It listens only on 127.0.0.1:KRA_PHASE3_HTTP_PORT. Only the shared catalog route
registration is reused from the web assembly: normal web startup never loads
the fixture project or responds to either fixture flag. No new production route
or dependency on Npgsql exists in the web project.

The synthetic key, payload, and write idempotency header undergo strict input
validation. HMAC digests are derived server-side from the explicitly supplied
hex64 fixture HMAC key. Only the two approved fixture catalog services can
dispatch against the native transaction adapter. Synthetic effects are sent only
to the fixed loopback /effect listener with the fixture bearer token and do not
include taxpayer context, payload or database credentials. Writes finish only
with completed/unknown status; failed or uncertain results are never retried.
The test host uses no external proxy, credentials or redirects.

Build with locked restore and run python3 tests/Phase3Fixture/http_smoke.py for
negative request/configuration/unavailable database checks. Actual authorization,
idempotency, concurrency and effect counts are verified by the shared approved
disposable PostgreSQL + loopback effect runner.
