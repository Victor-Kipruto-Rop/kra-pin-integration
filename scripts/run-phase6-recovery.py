#!/usr/bin/env python3
"""Disposable synthetic PostgreSQL backup/restore/hold drill. Never reads external DSNs.

Requires native PostgreSQL binaries, Python cryptography and an unprivileged local user. No
provider operations, production service, real taxpayer data or credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "phase3_fixture_runner", HERE / "run-phase3-contract.py"
)
if spec is None or spec.loader is None:
    raise RuntimeError("Fixture runner unavailable")
phase3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(phase3)
Fixture, digest, WRITE = phase3.Fixture, phase3.digest, phase3.WRITE

TABLES = (
    "principal",
    "credential",
    "operation_catalog",
    "scope",
    "authority",
    "consent",
    "quota_hit",
    "reservation",
    "audit",
)
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024  # memory-only, small fixture archives
DISPATCH_SIGNATURE = "kra_fixture.dispatch(kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,kra_fixture.digest,kra_fixture.digest,kra_fixture.digest)"
FINISH_SIGNATURE = "kra_fixture.finish(kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,text)"


def require(condition: bool, message: str):
    if not condition:
        raise RuntimeError(message)


def binary_call(
    fixture: Fixture, executable: str, args: list[str], data: bytes | None = None
):
    result = subprocess.run(
        [str(fixture.binary / executable), *args],
        env=fixture.owner_env,
        input=data,
        capture_output=True,
        check=False,
        timeout=60,
    )
    require(result.returncode == 0, f"Isolated {executable} failed")
    return result.stdout


def snapshot(fixture: Fixture) -> dict:
    # UTC plus deterministic whole-row order, including audit IDs/timestamps,
    # scope, authorization, consent and reservation state. Never print rows.
    return {
        table: json.loads(
            fixture.sql(
                f"SET TIME ZONE 'UTC'; SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text),'[]'::jsonb)::text "
                f"FROM kra_fixture.{table} t"
            )
        )
        for table in TABLES
    }


def restricted_sql(fixture: Fixture, sql: str, *, allow_failure: bool = False):
    result = subprocess.run(
        [str(fixture.binary / "psql"), "-X", "-qAt", "-v", "ON_ERROR_STOP=1"],
        env={
            **fixture.owner_env,
            "PGUSER": "fixture_dispatch_login",
            "PGPASSWORD": fixture.dispatch_password,
        },
        input=sql,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if allow_failure:
        return result
    require(result.returncode == 0, "Restricted source fixture SQL failed")
    return result.stdout.strip()


def reserve(fixture: Fixture, key: str, name: str, tenant: str):
    idem, fingerprint, ticket = (
        digest(prefix + name) for prefix in ("idem:", "fingerprint:", "ticket:")
    )
    outcome = restricted_sql(
        fixture,
        f"SELECT decision,tenant FROM kra_fixture.dispatch('{key}','{WRITE}','{digest('context')}',"
        f"'{digest('purpose')}','{idem}','{fingerprint}','{ticket}');",
    )
    require(
        outcome == f"reserved|{tenant}", "Source did not reserve new synthetic mutation"
    )
    return idem, ticket


def finish(fixture: Fixture, tenant: str, idem: str, ticket: str, state: str):
    require(
        restricted_sql(
            fixture,
            f"SELECT kra_fixture.finish('{tenant}','{WRITE}','{idem}','{ticket}','{state}')",
        )
        == "t",
        "Source did not finalize synthetic reservation",
    )


class EmptyRestoreFixture(Fixture):
    """Fresh, same schema owner, no prior migration and dispatch role is NOLOGIN."""

    def initialize_empty(self):
        pwfile = self.dir / "pw"
        fd = os.open(pwfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(self.password)
            self._run(
                [
                    str(self.binary / "initdb"),
                    "-D",
                    str(self.data),
                    "-U",
                    "fixture_owner",
                    "-A",
                    "scram-sha-256",
                    "--pwfile",
                    str(pwfile),
                    "--no-locale",
                    "--encoding=UTF8",
                ]
            )
        finally:
            pwfile.unlink(missing_ok=True)
        self.start()
        self._run(
            [
                str(self.binary / "createdb"),
                "--maintenance-db=postgres",
                "kra_phase3_fixture",
            ],
            env=self.owner_env,
        )
        # The cluster role is intentionally recreated, not restored from a role
        # dump. Retain this persistent database-side hold across all restarts.
        self.sql(f"""
            CREATE ROLE fixture_dispatch_login NOLOGIN PASSWORD '{self.dispatch_password}'
                NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
            REVOKE CONNECT ON DATABASE kra_phase3_fixture FROM PUBLIC, fixture_dispatch_login;
        """)
        require(
            self.sql("SELECT to_regnamespace('kra_fixture') IS NULL") == "t",
            "Target is not an empty fixture database",
        )

    def check_hold(self):
        require(
            self.sql("""
                SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb
                    AND NOT rolreplication
                FROM pg_roles WHERE rolname='fixture_dispatch_login'
            """)
            == "t",
            "Restore role is not held",
        )
        require(
            self.sql(
                "SELECT NOT has_database_privilege('fixture_dispatch_login','kra_phase3_fixture','CONNECT')"
            )
            == "t",
            "Restore role can connect",
        )
        # Verify connection gating only; NEVER submit a potentially replaying
        # operation to a stale database, even in this synthetic drill.
        denied = restricted_sql(self, "SELECT 1", allow_failure=True)
        require(
            denied.returncode != 0 and "not permitted to log in" in denied.stderr,
            "Held fixture login was not denied",
        )
        return 3


ARCHIVE_AAD = b"kra-phase6-fixture-aes256gcm-v1\0"


def encrypt_archive(key: bytes, data: bytes) -> bytes:
    # Fresh ephemeral key/nonce; never expose them in argv, environment or files.
    nonce = secrets.token_bytes(12)
    return ARCHIVE_AAD + nonce + AESGCM(key).encrypt(nonce, data, ARCHIVE_AAD)


def decrypt_archive(key: bytes, encrypted: bytes) -> bytes | None:
    # AEAD validates the complete payload before returning plaintext; invalid
    # ciphertext cannot enter pg_restore even partially.
    offset = len(ARCHIVE_AAD)
    if not encrypted.startswith(ARCHIVE_AAD) or len(encrypted) < offset + 12 + 16:
        return None
    try:
        return AESGCM(key).decrypt(
            encrypted[offset : offset + 12], encrypted[offset + 12 :], ARCHIVE_AAD
        )
    except InvalidTag:
        return None


def run(source: Fixture, target: EmptyRestoreFixture, work: Path):
    checks = 0

    def check(condition: bool, message: str):
        nonlocal checks
        require(condition, message)
        checks += 1

    source.initialize()
    tenant = digest("recovery-tenant")
    key, grant = source.provision("recovery-user", tenant, WRITE)
    revoked_key, revoked_grant = source.provision(
        "already-revoked", digest("revoked-tenant"), WRITE
    )
    source.sql(
        f"SELECT kra_fixture.revoke_consent('{revoked_grant}','{digest('owner')}')"
    )
    # Rotating a revoked subject's key records both old/new digest; no raw key
    # or subject is ever written. Consent remains revoked after rotation.
    source.sql(
        f"SELECT kra_fixture.rotate_credential('{revoked_key}','{digest('rotated-key')}',now()+interval '1 hour','{digest('owner')}')"
    )
    for name, state in (
        ("before-completed", "completed"),
        ("before-unknown", "unknown"),
        ("before-pending", "pending"),
    ):
        idem, ticket = reserve(source, key, name, tenant)
        if state != "pending":
            finish(source, tenant, idem, ticket, state)
    before = snapshot(source)
    check(
        sorted(row["state"] for row in before["reservation"])
        == ["completed", "pending", "unknown"],
        "Baseline reservation states missing",
    )
    check(
        any(row["revoked_at"] is not None for row in before["credential"]),
        "Baseline revoked credential missing",
    )
    check(
        any(row["revoked_at"] is not None for row in before["consent"]),
        "Baseline revoked consent missing",
    )
    source_id = source.sql("SELECT system_identifier FROM pg_control_system()")
    checkpoint_audit_id = max(row["id"] for row in before["audit"])

    # Memory-only plaintext at this small fixture scale. Authenticated AES-256-GCM
    # ciphertext and source archive digest; neither key nor plaintext is saved.
    backup_start = time.monotonic()
    archive = binary_call(
        source,
        "pg_dump",
        ["--format=custom", "--no-password", source.owner_env["PGDATABASE"]],
    )
    check(
        archive.startswith(b"PGDMP") and 0 < len(archive) <= MAX_ARCHIVE_BYTES,
        "Unexpected fixture archive",
    )
    archive_hash = hashlib.sha256(archive).digest()
    key_bytes = AESGCM.generate_key(bit_length=256)
    encrypted = encrypt_archive(key_bytes, archive)
    check(encrypted is not None and encrypted != archive, "Encryption failed")
    assert encrypted is not None
    encrypted_path = work / "fixture-backup.aesgcm"
    fd = os.open(encrypted_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(encrypted)
    check(
        encrypted_path.stat().st_mode & 0o077 == 0,
        "Encrypted archive has nonprivate file permissions",
    )
    encrypted = encrypted_path.read_bytes()
    checksum = hashlib.sha256(encrypted).digest()
    backup_seconds = time.monotonic() - backup_start

    # Independent synthetic effect journal after checkpoint: provider calls
    # are impossible. This one effect is represented by opaque digest only,
    # written before finalization. A stale backup omits its reservation.
    post_idem, post_ticket = reserve(source, key, "after-checkpoint", tenant)
    journal = work / "synthetic-effect-journal.json"
    fd = os.open(journal, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        json.dump(
            {
                "checkpoint_audit_id": checkpoint_audit_id,
                "effect_id": post_idem,
                "evidence": digest("synthetic-effect"),
            },
            handle,
        )
    finish(source, tenant, post_idem, post_ticket, "completed")
    source.sql(f"SELECT kra_fixture.revoke_consent('{grant}','{digest('owner')}')")
    after = snapshot(source)
    check(
        any(
            row["idem_key"] == post_idem and row["state"] == "completed"
            for row in after["reservation"]
        ),
        "Post-checkpoint completed reservation missing",
    )
    check(
        max(row["id"] for row in after["audit"]) > checkpoint_audit_id,
        "Post-checkpoint audit tail missing",
    )
    check(
        sum(row["revoked_at"] is not None for row in after["consent"])
        > sum(row["revoked_at"] is not None for row in before["consent"]),
        "Post-checkpoint revocation not recorded",
    )
    source.stop()

    restore_start = time.monotonic()
    target.initialize_empty()
    check(
        source_id != target.sql("SELECT system_identifier FROM pg_control_system()"),
        "Same source and target cluster",
    )
    checks += target.check_hold()
    # Wrong key and corrupted ciphertext must fail authenticated decryption.
    check(
        decrypt_archive(AESGCM.generate_key(bit_length=256), encrypted) is None,
        "Wrong key accepted",
    )
    tampered = bytearray(encrypted)
    tampered[len(tampered) - 16] ^= 1
    check(
        decrypt_archive(key_bytes, bytes(tampered)) is None,
        "Tampered ciphertext accepted",
    )
    check(
        target.sql("SELECT to_regnamespace('kra_fixture') IS NULL") == "t",
        "Failed verification changed restore database",
    )
    check(
        hashlib.sha256(encrypted_path.read_bytes()).digest() == checksum,
        "Encrypted backup checksum mismatch",
    )
    clear = decrypt_archive(key_bytes, encrypted)
    check(
        clear is not None and hashlib.sha256(clear).digest() == archive_hash,
        "Authenticated archive integrity check failed",
    )
    assert clear is not None
    # List the entire authenticated archive, then atomic restore into the
    # empty database. Never use --clean, -C or any external DSN.
    listing = binary_call(target, "pg_restore", ["--list"], clear)
    check(
        b"kra_fixture" in listing and b"reservation" in listing and b"audit" in listing,
        "Archive TOC invalid",
    )
    binary_call(
        target,
        "pg_restore",
        [
            "--dbname=kra_phase3_fixture",
            "--no-password",
            "--single-transaction",
            "--exit-on-error",
        ],
        clear,
    )
    restored = snapshot(target)
    # Every table, including digest-only authorization, quota and audit state,
    # must match before-checkpoint rows, byte-equivalent JSON data.
    for table in TABLES:
        check(
            restored[table] == before[table],
            f"Restored {table} differs from checkpoint",
        )
    check(
        target.sql(
            f"SELECT has_function_privilege('fixture_dispatch_login','{DISPATCH_SIGNATURE}','EXECUTE')"
            f" AND has_function_privilege('fixture_dispatch_login','{FINISH_SIGNATURE}','EXECUTE')"
            " AND NOT has_table_privilege('fixture_dispatch_login','kra_fixture.credential','SELECT')"
            " AND NOT has_table_privilege('fixture_dispatch_login','kra_fixture.reservation','INSERT')"
        )
        == "t",
        "Archive did not preserve restricted role function/table ACLs",
    )
    # Defense in depth: turn restored grants off while the role is on hold.
    target.sql(
        f"REVOKE EXECUTE ON FUNCTION {DISPATCH_SIGNATURE}, {FINISH_SIGNATURE} FROM fixture_dispatch_login;"
    )
    check(
        target.sql(
            f"SELECT NOT has_function_privilege('fixture_dispatch_login','{DISPATCH_SIGNATURE}','EXECUTE')"
            f" AND NOT has_function_privilege('fixture_dispatch_login','{FINISH_SIGNATURE}','EXECUTE')"
        )
        == "t",
        "Restore function hold failed",
    )
    persisted = json.loads(journal.read_text(encoding="ascii"))
    check(
        persisted["checkpoint_audit_id"] == max(row["id"] for row in restored["audit"]),
        "Checkpoint journal mismatch",
    )
    check(
        not any(
            row["idem_key"] == persisted["effect_id"] for row in restored["reservation"]
        ),
        "Expected post-checkpoint reservation gap missing",
    )
    check(
        sum(row["revoked_at"] is not None for row in restored["consent"])
        < sum(row["revoked_at"] is not None for row in after["consent"]),
        "Expected post-checkpoint authorization gap missing",
    )
    check(
        persisted["effect_id"] == post_idem
        and persisted["evidence"] == digest("synthetic-effect"),
        "Independent synthetic effect evidence mismatch",
    )

    # Hold must survive restart. There is NO promotion/unhold path in this
    # drill, no replay and no call to the mutation dispatch on restore target.
    checks += target.check_hold()
    target.stop()
    target.start()
    checks += target.check_hold()
    check(
        target.sql(
            f"SELECT NOT has_function_privilege('fixture_dispatch_login','{DISPATCH_SIGNATURE}','EXECUTE')"
        )
        == "t",
        "Function hold did not survive restart",
    )
    restore_seconds = time.monotonic() - restore_start
    return (
        checks,
        len(encrypted),
        backup_seconds,
        restore_seconds,
        len(before["audit"]),
        len(after["audit"]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", required=True, type=Path)
    parser.add_argument("--work-dir", type=Path, default=None)
    args = parser.parse_args()
    require(os.geteuid() != 0, "Run only as unprivileged disposable fixture user")
    for exe in ("pg_dump", "pg_restore"):
        require(
            (args.pg_bin / exe).is_file(), "Required fixture archive tool unavailable"
        )
    os.umask(0o077)
    with tempfile.TemporaryDirectory(
        prefix="kra-phase6-recovery-", dir=args.work_dir
    ) as temporary:
        work = Path(temporary)
        source_dir, target_dir = work / "source", work / "target"
        for folder in (source_dir, target_dir):
            folder.mkdir(mode=0o700)
        source, target = (
            Fixture(source_dir, args.pg_bin),
            EmptyRestoreFixture(target_dir, args.pg_bin),
        )
        # Free ephemeral ports are chosen independently; reject accidental collision.
        require(source.port != target.port, "Fixture port collision")
        try:
            result = run(source, target, work)
            checks, size, backup_time, restore_time, checkpoint_count, source_count = (
                result
            )
            print(
                f"PASS: {checks} synthetic recovery assertions; encrypted archive {size} bytes; "
                f"backup {backup_time:.3f}s; empty-cluster authenticated restore + negative checks + restart {restore_time:.3f}s; "
                f"checkpoint/source audit counts {checkpoint_count}/{source_count}; "
                "restored dispatch HELD; zero provider calls."
            )
        finally:
            try:
                target.stop()
            finally:
                source.stop()


if __name__ == "__main__":
    main()
