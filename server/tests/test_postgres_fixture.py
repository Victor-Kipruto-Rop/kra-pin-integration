"""Real PostgreSQL integration, disposable localhost cluster only; no shared DSN."""

from __future__ import annotations

import hashlib
import os
import secrets
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

MIGRATION = Path(__file__).resolve().parents[2] / "database/migrations/001_fixture_control_plane.sql"


def d(name: str) -> str:
    return hashlib.sha256(("synthetic:" + name).encode()).hexdigest()


@pytest.fixture
def postgres_fixture(tmp_path):
    binary = os.environ.get("KRA_POSTGRES_FIXTURE_BIN")
    if not binary:
        if os.environ.get("KRA_REQUIRE_POSTGRES_FIXTURE") == "1":
            pytest.fail("Real PostgreSQL fixture tooling required")
        pytest.skip("Dedicated PostgreSQL fixture run required")
    root = Path(binary).resolve()
    if not all((root / name).is_file() for name in ("initdb", "postgres", "pg_ctl", "psql")):
        pytest.fail("Incomplete PostgreSQL fixture binaries")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    data, password_file = tmp_path / "data", tmp_path / "pw"
    password_file.write_text(secrets.token_hex(32))
    password_file.chmod(0o600)
    password = password_file.read_text()
    # Deliberately construct connection environment rather than inheriting any
    # production PG* variables, service names, DSNs, or SQL init files.
    env = {key: val for key, val in os.environ.items() if not key.startswith("PG")}
    env.update(PGHOST="127.0.0.1", PGPORT=str(port), PGPASSWORD=password, PGUSER="fixture_owner")
    subprocess.run(
        [
            str(root / "initdb"),
            "-D",
            str(data),
            "-U",
            "fixture_owner",
            "-A",
            "scram-sha-256",
            "--pwfile",
            str(password_file),
            "--no-locale",
            "--encoding=UTF8",
        ],
        env=env,
        check=True,
        capture_output=True,
        timeout=30,
    )
    password_file.unlink()

    def start():
        subprocess.run(
            [
                str(root / "pg_ctl"),
                "-D",
                str(data),
                "-l",
                str(tmp_path / "pg.log"),
                "-o",
                f"-c listen_addresses=127.0.0.1 -c unix_socket_directories='' -p {port}",
                "-w",
                "start",
            ],
            check=True,
            env=env,
            capture_output=True,
            timeout=30,
        )

    def stop():
        subprocess.run(
            [str(root / "pg_ctl"), "-D", str(data), "-w", "-m", "fast", "stop"],
            check=True,
            env=env,
            capture_output=True,
            timeout=30,
        )

    def sql(statement, *, role=None, expected_failure=False):
        if role is not None:
            assert role in {"fixture_dispatch", "fixture_review", "fixture_provision"}
            statement = f"SET ROLE {role};\n" + statement
        result = subprocess.run(
            [str(root / "psql"), "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-d", "postgres"],
            input=statement,
            text=True,
            env=env,
            capture_output=True,
            timeout=30,
        )
        if expected_failure:
            assert result.returncode != 0 and "permission denied" in result.stderr
            return None
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    start()
    try:
        sql(MIGRATION.read_text())
        sql("""
        CREATE ROLE fixture_dispatch NOLOGIN;
        CREATE ROLE fixture_review NOLOGIN;
        CREATE ROLE fixture_provision NOLOGIN;
        GRANT USAGE ON SCHEMA kra_fixture TO fixture_dispatch,fixture_review,fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.dispatch(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,
          kra_fixture.digest,kra_fixture.digest,kra_fixture.digest) TO fixture_dispatch;
        GRANT EXECUTE ON FUNCTION kra_fixture.finish(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,kra_fixture.digest,text)
          TO fixture_dispatch;
        GRANT EXECUTE ON FUNCTION kra_fixture.abandon_pending(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,boolean,kra_fixture.digest,kra_fixture.digest)
          TO fixture_review;
        GRANT EXECUTE ON FUNCTION kra_fixture.reconcile(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,boolean,kra_fixture.digest,kra_fixture.digest)
          TO fixture_review;
        GRANT EXECUTE ON FUNCTION kra_fixture.add_principal(
          kra_fixture.digest,kra_fixture.digest,integer,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.add_scope(
          kra_fixture.digest,kra_fixture.operation,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.issue_credential(
          kra_fixture.digest,kra_fixture.digest,timestamptz,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.record_authority(
          kra_fixture.digest,kra_fixture.digest,kra_fixture.operation,kra_fixture.digest,
          kra_fixture.digest,kra_fixture.digest,timestamptz,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.record_consent(
          kra_fixture.digest,kra_fixture.digest,timestamptz,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.revoke_authority(kra_fixture.digest,kra_fixture.digest)
          TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.disable_principal(kra_fixture.digest,kra_fixture.digest)
          TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.rotate_credential(
          kra_fixture.digest,kra_fixture.digest,timestamptz,kra_fixture.digest) TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.revoke_credential(kra_fixture.digest,kra_fixture.digest)
          TO fixture_provision;
        GRANT EXECUTE ON FUNCTION kra_fixture.revoke_consent(kra_fixture.digest,kra_fixture.digest)
          TO fixture_provision;
        """)
        yield sql, start, stop
    finally:
        stop()


def test_postgres_authority_and_immutable_reservations(postgres_fixture):
    sql, start, stop = postgres_fixture
    tenant, other_tenant = d("tenant"), d("other-tenant")
    principal, other_principal, second = d("principal"), d("other-principal"), d("second")
    key, other_key, second_key, replacement = d("key"), d("other-key"), d("second-key"), d("new-key")
    context, purpose, authority, other_authority, second_authority = (
        d("context"),
        d("purpose"),
        d("authority"),
        d("other-authority"),
        d("second-authority"),
    )
    mutation, read = "oscu:save-item", "oscu:branch-list"
    idem, fingerprint, actor = d("idem"), d("fingerprint"), d("actor")
    sql(f"INSERT INTO kra_fixture.operation_catalog VALUES ('{mutation}',true),('{read}',false)")
    for pid, tid, cid, gid, quota in (
        (principal, tenant, key, authority, 100),
        (other_principal, other_tenant, other_key, other_authority, 3),
        (second, tenant, second_key, second_authority, 100),
    ):
        sql(
            f"""
            SELECT kra_fixture.add_principal('{pid}','{tid}',{quota},'{actor}');
            SELECT kra_fixture.add_scope('{pid}','{mutation}','{actor}');
            SELECT kra_fixture.issue_credential('{pid}','{cid}',now()+interval '1 hour','{actor}');
            SELECT kra_fixture.record_authority('{gid}','{pid}','{mutation}','{context}','{purpose}',
                '{d("proof")}',now()+interval '1 hour','{actor}');
            SELECT kra_fixture.record_consent('{gid}','{d("consent")}',now()+interval '59 minutes','{actor}');
        """,
            role="fixture_provision",
        )

    default_ticket = d("ticket")

    def request(k=key, ctx=context, pur=purpose, fp=fingerprint, t=default_ticket, operation=mutation):
        return sql(
            f"SELECT decision FROM kra_fixture.dispatch('{k}','{operation}','{ctx}',"
            f"'{pur}','{idem}','{fp}','{t}')",
            role="fixture_dispatch",
        )

    assert request(k=d("bad-key")) == "unauthenticated"
    assert request(ctx=d("different-context")) == "denied"
    assert request(pur=d("different-purpose")) == "denied"
    assert request(operation=read) == "denied"
    tickets = [d("ticket-" + str(i)) for i in range(16)]
    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(lambda i: request(k=key if i % 2 else second_key, t=tickets[i]), range(16)))
    assert outcomes.count("reserved") == 1 and outcomes.count("pending") == 15
    ticket = tickets[outcomes.index("reserved")]
    assert request(k=other_key) == "reserved"
    assert request(fp=d("other-fingerprint")) == "conflict"

    def finish(t, state):
        return sql(
            f"SELECT kra_fixture.finish('{tenant}','{mutation}','{idem}','{t}','{state}')",
            role="fixture_dispatch",
        )

    assert finish(d("bad-ticket"), "completed") == "f"
    assert finish(ticket, "unknown") == "t"
    assert finish(ticket, "completed") == "f"
    assert sql("SELECT count(*) FROM kra_fixture.reservation WHERE state='unknown'") == "1"
    stop()
    start()
    assert request() == "unknown"
    assert (
        sql(
            f"SELECT kra_fixture.rotate_credential('{key}','{replacement}',"
            f"now()+interval '1 hour','{actor}')",
            role="fixture_provision",
        )
        == "t"
    )
    assert request() == "unauthenticated"
    assert request(k=replacement) == "unknown"
    reconcile = (
        f"SELECT kra_fixture.reconcile('{tenant}','{mutation}','{idem}',false,'{actor}','{d('evidence')}')"
    )
    sql(reconcile, role="fixture_dispatch", expected_failure=True)
    assert sql(reconcile, role="fixture_review") == "t"
    assert request(k=replacement) == "reconciled-not-applied"
    assert sql(reconcile, role="fixture_review") == "f"
    sql("DELETE FROM kra_fixture.audit", role="fixture_dispatch", expected_failure=True)
    sql("SELECT * FROM kra_fixture.credential", role="fixture_dispatch", expected_failure=True)
    sql(f"SELECT kra_fixture.revoke_consent('{authority}','{actor}')", role="fixture_provision")
    assert request(k=replacement) == "denied"
    assert (
        sql(f"SELECT kra_fixture.revoke_credential('{replacement}','{actor}')", role="fixture_provision")
        == "t"
    )
    assert request(k=replacement) == "unauthenticated"
    assert request(k=other_key) == "pending"
    assert request(k=other_key) == "pending"
    assert request(k=other_key) == "rate-limited"
    assert (
        sql(f"SELECT kra_fixture.revoke_authority('{second_authority}','{actor}')", role="fixture_provision")
        == "t"
    )
    assert request(k=second_key) == "denied"
    assert (
        sql(f"SELECT kra_fixture.disable_principal('{other_principal}','{actor}')", role="fixture_provision")
        == "t"
    )
    assert request(k=other_key) == "unauthenticated"
    sql(
        f"SELECT kra_fixture.add_principal('{d('caller')}','{tenant}',3,'{actor}')",
        role="fixture_dispatch",
        expected_failure=True,
    )
    assert int(sql("SELECT count(*) FROM kra_fixture.audit")) >= 40
