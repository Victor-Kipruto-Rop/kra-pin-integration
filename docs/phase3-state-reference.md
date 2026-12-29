# Phase 3: isolated authorization and durable state reference

This work addresses issues #33–37 through synthetic acceptance. It does not
establish a real taxpayer's authority, legal basis, KRA consent, production
approval or cross-language production connectivity.

## Reference components

- `server/app/fixture_authority.py`: Python single-host transactional SQLite
  reference. Trusted code explicitly provisions synthetic principals, scoped
  random keys, exact subject/branch/device/operation/purpose grants and recorded
  consent. API caller claims alone cannot create a grant. Keys are issued once,
  stored only as keyed digests and rotated/revoked transactionally. The
  stable principal and tenant survive key rotation.
- `server/app/main.py`: explicitly injected synthetic OSCU harness uses the
  authority reference before its test transport; legacy mock OSCU respects
  configured catalog scopes. Production startup and live OSCU remain blocked.
  No environment flag or new public provisioning endpoint enables the fixture.
- `database/migrations/001_fixture_control_plane.sql`: PostgreSQL 17 tested
  transaction reference, with stable-principal locking, shared quota,
  exact grant/consent checks, tenant-scoped unique reservations, opaque
  ticket-based completion, credential rotation/revocation and separate
  reconciliation function. Uses a dedicated `kra_fixture` schema and
  explicitly revokes PUBLIC access. The test provisions separate NOLOGIN
  roles and grants only their needed functions; the dispatch role cannot
  access the tables, delete audit events or reconcile outcomes directly.
  Trusted provisioning setup is confined to the disposable fixture runner.
- `server/app/shared_state.py`: independent Redis loopback fixture for
  digest-only atomic reservations and rate limiting. Pending/unknown journal
  entries never expire. AOF replay across restart was tested. It is not a
  distributed deployed Redis cluster or the authoritative PostgreSQL store.

## State and trust boundaries

| Decision | Client behavior |
| --- | --- |
| unauthenticated / denied | No upstream call; validate trusted identity and exact active grant/consent |
| rate-limited | 429, no upstream call |
| authorized (read only) | Proceed only with a verified approved adapter; fixture uses test transport |
| reserved | Only the holder of the newly issued opaque ticket may record this attempt's outcome |
| conflict | 409, different payload/context/purpose reused the same tenant/operation/idempotency identity |
| pending / unknown | 409, no automatic resend, including after restart |
| completed / reconciled-applied | Fixture replay marker only, never fabricated upstream result |
| reconciled-not-applied | Still blocked; evidence-based manual decision required before a new request |

The trust anchor is not an HTTP header. A fixture provisioner records a grant
and consent before dispatch, and a trusted reviewer records synthetic outcome
evidence only for an unknown reservation. A separate audited reviewer action can
mark an independently confirmed-abandoned pending reservation unknown without
permitting a new dispatch or resurrecting the worker ticket. The CMC key is not the device ID.
Fixture context identifiers use a locally defined fixture prefix. In real
implementation the verified request projection must also bind all subject
identifiers embedded in the provider payload. Actual operation authority,
legal basis and consent semantics must come from verified official contracts.
Revocation prevents new reservations; previously accepted in-flight requests
cannot be recalled and require conservative outcome tracking.

HMAC domain separation prevents raw credentials/identifiers from being stored
in the SQLite reference, which also verifies an append-only audit chain.
The PostgreSQL schema accepts trusted server-generated digests; its fixture
harness uses deterministic synthetic digests only. Neither is a substitute for
a secret manager, independently anchored audit trail, privacy-approved
retention or a production database access review. The PostgreSQL migration is now connected to independent synthetic native-driver
adapters in all nine runtimes; it is not wired into production HTTP dispatch.
[Cross-runtime integration](phase3-nine-runtime-integration.md) explains the evidence
and remaining authenticated production provisioning requirements.
The test transport must never be pointed at real KRA.

## Reproduce isolated verification

Install locked Python test requirements. With locally available trusted
PostgreSQL 17 binaries and Redis, from the repository root:

```bash
cd server
KRA_POSTGRES_FIXTURE_BIN=/usr/lib/postgresql/17/bin \
KRA_REQUIRE_POSTGRES_FIXTURE=1 \
KRA_REQUIRE_REDIS_FIXTURE=1 \
python -m pytest -q
```

PostgreSQL tests initialize a new temporary cluster with a random password,
listen on a temporary loopback port, use fixture-only roles, restart it, and
stop it. Redis tests independently create a temporary AOF-backed fixture.
They do not accept a remote connection string or use an existing database.
Hosted CI's Python 3.12 job now requires both tests. Without the specified
native runtimes, corresponding tests are explicitly skipped and that run is
not release evidence.

## Remaining acceptance

Real KRA-granted subject/device scope, contract-specific payload checks
and provider outcome lookup, approved consent/legal basis/retention, production
secret rotation and restoration, role/bootstrap/audit security review,
production HTTP integration of the native persistence controls, deployed concurrency/recovery
and backup/rollback evidence remain mandatory. No issue closes based only on
these local fixtures; production remains fail-closed.
