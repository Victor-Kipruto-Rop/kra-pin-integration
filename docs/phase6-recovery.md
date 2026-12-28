# Phase 6 — isolated PostgreSQL recovery and rollback hold

**Status: local synthetic drill passed; no production recovery or release approval.**

Run the checked-in harness on an unprivileged disposable machine with native
PostgreSQL binaries and the local-only cryptography tools:

```sh
python scripts/run-phase6-recovery.py \
  --pg-bin /path/to/postgresql/bin \
  --work-dir /path/to/disposable/workspace
```

The harness never reads an external DSN, accepts production credentials, or calls
KRA. It creates two different temporary PostgreSQL clusters bound to loopback
only, with ephemeral SCRAM fixture-owner credentials. It reuses the Phase 3
fixture harness and the actual migration's restricted dispatch/finish SQL
functions, using synthetic digest data and a local journal instead of any
provider. Both clusters and the temporary backup artifacts are removed on exit.
The restore cluster is deliberately never promoted.

### Tool provisioning

The first measured run used native PostgreSQL **17.12**, CPython **3.12.16**,
`cryptography==50.0.0`, `cffi==2.1.1`, and `pycparser==3.0` preinstalled
in the isolated runner. A dedicated [optional wheel lock](../ops/requirements-recovery-linux-x86_64-py312.lock)
was subsequently assembled from official PyPI release JSON fingerprints
(non-yanked Linux x86_64 wheels for CPython 3.12). Exact hashed wheel download,
offline install into a clean venv and `pip check` all succeeded. The drill passed three more times using those three pinned dependencies (41 assertions each; the final run used 47,833 ciphertext bytes, 0.111s backup and 3.173s authenticated restore, negative checks and restart). They are test tooling, not added to production runtime
dependencies. The checked-in isolated CI workflow uses the dedicated lock;
hosted execution is still pending.

GnuPG symmetric encryption was first attempted but its private agent could
not start in the sandbox, so incomplete output was discarded. The successful
drill used AES-GCM instead of weakening the agent's security checks.

### Narrow recovery boundary

1. Initialize source from the shared migration. Seed digest-only principals,
   credentials, scope, authority, consent, quota, and audit events. Include
   revoked credentials and consent plus completed, unknown and pending
   reservations.
2. Take a real PostgreSQL custom-format `pg_dump` checkpoint. For the small
   fixture, plaintext stays in process memory; a random ephemeral 256-bit key
   and fresh 96-bit nonce encrypt with AES-256-GCM and fixed versioned
   associated data. Write only the authenticated ciphertext to a mode-0600
   private file; note SHA-256 of the plaintext archive and encrypted file in
   process memory. The key is not saved, printed, passed in argv or environment.
3. Simulate one later committed effect, recorded by an independent local
   digest-only journal before finalizing its SQL reservation. Revoke another
   consent after the checkpoint. This models the interval in which the backup
   lacks both committed effects and security revocations.
4. Create a **different empty** target PostgreSQL cluster with the same owner
   name but fresh ephemeral credentials. Recreate its dispatch role as
   `NOLOGIN` and revoke database CONNECT before restoring any objects.
   Test wrong key and changed ciphertext against the authentication tag; both
   fail without changing the target database. No failed decrypt is streamed
   into the database. Verify the good archive checksum and actual pg_restore
   table of contents, then restore in one transaction with exit-on-error.
5. Compare all nine persisted tables' full canonical JSON rows against the
   pre-backup snapshot, including timestamps and audit IDs. Verify restricted
   grants were restored, then revoke dispatch/finish EXECUTE explicitly as an
   additional recovery hold. The target's login and database/SQL grants must
   remain disabled across a restart.
6. Compare the independently retained effect journal and source audit tail
   against the restored snapshot. The post-checkpoint completed effect and
   consent revocation are absent as expected. Verify rejection of a benign
   `SELECT 1` connection attempt using the held dispatch login. **Never invoke
   dispatch against the stale restored database**; there is no automatic retry,
   reset-reservation, or unhold flow.

### Local evidence

The real run on PostgreSQL 17.12 completed:

| Check | Result |
| --- | --- |
| Recovery assertions | 41 passed |
| Encrypted fixture archive | 47,831 bytes |
| Dump + encryption/checksum elapsed | 0.108 s |
| Fresh target creation, negative cryptographic tests, restore, checks and restart elapsed | 3.748 s |
| Pre-checkpoint / post-checkpoint audit rows | 17 / 20 |
| Wrong encryption key | Rejected |
| Tampered ciphertext | Rejected |
| All persisted fixture tables | Exact checkpoint match |
| Post-checkpoint reservation and revocation gap | Detected |
| Held role login/CONNECT and dispatch EXECUTE | Blocked, including after restart |
| KRA or external provider calls | 0 |

These timings reflect small ephemeral local fixtures only, not production
recovery-point or recovery-time service-level objectives. This tests genuine
archive restore into a distinct cluster, not an in-place rollback or a full
production operational rollback procedure. The ephemeral encrypted artifact and
key are intentionally destroyed/discarded at process exit; Python-managed
memory is not assured securely zeroized, and this is not a durable backup
repository, independent off-host backup, key escrow, WAL/PITR, or DR exercise.

### Production gates remain

An older backup can forget provider-side effects, revocations or audit events.
Its database's absence of a reservation is **not** proof that an operation was
not submitted. Production recovery would require independent durable encrypted
backups and recoverable keys, identity and infrastructure restoration, protected
audit and effect records outside the primary database, defined RPO/RTO,
reconciliation of every post-checkpoint uncertain effect and authorization
change with independently verified provider evidence, and an explicit human
reviewed promotion/rollback procedure. Hold all application dispatch credentials
and workers until those requirements are met. No production route, provider
transport, Docker deployment, or live operator credential is enabled by this
drill. Phase 6 completion is not established by this fixture alone.
