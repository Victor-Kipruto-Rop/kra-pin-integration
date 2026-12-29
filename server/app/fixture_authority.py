"""Durable, transactionally enforced security for isolated synthetic exercises.

No provider credentials or real taxpayer identifiers are accepted. This module
is injected explicitly by tests, not configured through the public server.
SQLite is a single-host reference store, not the production deployment database.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .journal import digest
from .policy import SERVICES, valid_idempotency_key

_OSCU = json.loads(Path(__file__).with_name("etims_oscu_endpoints.json").read_text(encoding="utf-8"))
_OPERATIONS = {"kra:" + key: mutates for key, mutates in SERVICES.items()}
_OPERATIONS.update({"oscu:" + row["id"]: row["mutates"] for row in _OSCU["operations"]})
_FIXTURE = re.compile(r"fixture-[a-zA-Z0-9_-]{1,64}")
_KEY = re.compile(r"fixture_key_[a-f0-9]{64}")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS principals (
    id TEXT PRIMARY KEY, tenant TEXT NOT NULL, disabled INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS credentials (
    id TEXT PRIMARY KEY, principal TEXT NOT NULL REFERENCES principals(id),
    expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS scopes (
    principal TEXT NOT NULL REFERENCES principals(id), operation TEXT NOT NULL,
    PRIMARY KEY (principal, operation)
);
CREATE TABLE IF NOT EXISTS grants (
    id TEXT PRIMARY KEY, principal TEXT NOT NULL REFERENCES principals(id),
    operation TEXT NOT NULL, context TEXT NOT NULL, purpose TEXT NOT NULL,
    evidence TEXT NOT NULL, expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS consents (
    grant_id TEXT PRIMARY KEY REFERENCES grants(id), evidence TEXT NOT NULL,
    expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS quota (
    principal TEXT NOT NULL REFERENCES principals(id), hit INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS quota_lookup ON quota(principal, hit);
CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, owner TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','completed','unknown',
        'reconciled-applied','reconciled-not-applied'))
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY, created INTEGER NOT NULL, event TEXT NOT NULL,
    actor TEXT NOT NULL, object TEXT NOT NULL, previous TEXT NOT NULL, signature TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'Append only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'Append only'); END;
"""


class AuthorizationDenied(Exception):
    """A redacted denial; no request values are included."""


@dataclass(frozen=True)
class Context:
    taxpayer: str
    branch: str = ""
    device: str = ""

    def data(self) -> list[str]:
        _fixture(self.taxpayer)
        for value in (self.branch, self.device):
            if value:
                _fixture(value)
        if bool(self.branch) != bool(self.device):
            raise ValueError("Branch and device must be supplied together")
        return [self.taxpayer, self.branch, self.device]


@dataclass(frozen=True)
class Dispatch:
    state: str
    reservation: str | None = None
    ticket: str | None = None


def _fixture(value: str) -> str:
    if not isinstance(value, str) or not _FIXTURE.fullmatch(value):
        raise ValueError("Synthetic fixture identifier required")
    return value


def _expiry(value: int, now: int) -> int:
    if type(value) is not int or not now < value <= now + 86400 * 30:
        raise ValueError("Fixture expiry must be within 30 days")
    return value


class FixtureAuthority:
    """Single-host durable authorization boundary, with no network transport.

    Provisioning methods are trusted test-harness operations. Never expose them
    as unauthenticated endpoints, infer grants from caller headers, or use this
    fixture as proof of official KRA authorization.
    """

    def __init__(self, path: Path, secret: bytes, *, limit: int = 30):
        if (
            not isinstance(secret, bytes)
            or len(secret) < 32
            or type(limit) is not int
            or not 1 <= limit <= 10000
        ):
            raise ValueError("Stable 32-byte secret and bounded positive rate limit required")
        if not isinstance(path, Path) or not path.is_absolute() or path.is_symlink() or path.suffix != ".db":
            raise ValueError("Explicit absolute fixture database path required")
        self.path, self._secret, self.limit = path, secret, limit
        with self._connection() as db:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            marker = self._digest("store", "fixture-authority-v1")
            db.execute("INSERT OR IGNORE INTO meta VALUES ('key-check', ?)", (marker,))
            existing = db.execute("SELECT value FROM meta WHERE name='key-check'").fetchone()[0]
            if not hmac.compare_digest(existing, marker):
                raise ValueError("Fixture state secret mismatch; refusing to open")
            db.commit()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _digest(self, domain: str, value: object) -> str:
        return digest(self._secret, [domain, value])

    def _audit(self, db: sqlite3.Connection, event: str, actor: str, obj: str) -> None:
        row = db.execute("SELECT seq,signature FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        seq, previous = (row[0] + 1, row[1]) if row else (1, "0" * 64)
        now = int(time.time())
        signature = self._digest("audit", [seq, now, event, actor, obj, previous])
        db.execute(
            "INSERT INTO audit VALUES (?,?,?,?,?,?,?)", (seq, now, event, actor, obj, previous, signature)
        )

    def audit_head(self) -> tuple[int, str]:
        """Check chain integrity; external trusted anchoring is still required."""
        previous, count = "0" * 64, 0
        with self._connection() as db:
            for seq, ts, event, actor, obj, prev, signature in db.execute("SELECT * FROM audit ORDER BY seq"):
                expected = self._digest("audit", [seq, ts, event, actor, obj, prev])
                if seq != count + 1 or prev != previous or not hmac.compare_digest(expected, signature):
                    raise RuntimeError("Audit chain integrity failure")
                count, previous = seq, signature
        return count, previous

    def create_principal(self, tenant: str, principal: str, operations: set[str]) -> None:
        _fixture(tenant)
        _fixture(principal)
        if not operations or not operations <= _OPERATIONS.keys():
            raise ValueError("Unknown or empty operation scope")
        pid, tid = self._digest("principal", [tenant, principal]), self._digest("tenant", tenant)
        with self._transaction() as db:
            db.execute("INSERT INTO principals(id, tenant) VALUES (?,?)", (pid, tid))
            db.executemany("INSERT INTO scopes VALUES (?,?)", [(pid, op) for op in sorted(operations)])
            self._audit(db, "principal.created", tid, pid)

    def _principal(self, tenant: str, principal: str) -> str:
        return self._digest("principal", [_fixture(tenant), _fixture(principal)])

    def _new_key(self, db: sqlite3.Connection, pid: str, expires: int) -> str:
        if db.execute("SELECT 1 FROM principals WHERE id=? AND disabled=0", (pid,)).fetchone() is None:
            raise AuthorizationDenied("Principal unavailable")
        key = "fixture_key_" + secrets.token_hex(32)
        identifier = self._digest("credential", key)
        db.execute("INSERT INTO credentials(id,principal,expires) VALUES (?,?,?)", (identifier, pid, expires))
        self._audit(db, "credential.issued", pid, identifier)
        return key

    def issue_key(self, tenant: str, principal: str, expires: int) -> str:
        pid = self._principal(tenant, principal)
        with self._transaction() as db:
            return self._new_key(db, pid, _expiry(expires, int(time.time())))

    def rotate_key(self, key: str, expires: int) -> str:
        with self._transaction() as db:
            cid, pid, _ = self._identity(db, key, int(time.time()))
            replacement = self._new_key(db, pid, _expiry(expires, int(time.time())))
            db.execute("UPDATE credentials SET revoked=1 WHERE id=?", (cid,))
            self._audit(db, "credential.rotated", pid, cid)
            return replacement

    def revoke_key(self, key: str) -> None:
        with self._transaction() as db:
            cid, pid, _ = self._identity(db, key, int(time.time()))
            db.execute("UPDATE credentials SET revoked=1 WHERE id=?", (cid,))
            self._audit(db, "credential.revoked", pid, cid)

    def _identity(self, db: sqlite3.Connection, key: str, now: int) -> tuple[str, str, str]:
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise AuthorizationDenied("Credential unavailable")
        cid = self._digest("credential", key)
        row = db.execute(
            """SELECT c.principal,p.tenant FROM credentials c JOIN principals p ON p.id=c.principal
               WHERE c.id=? AND c.revoked=0 AND c.expires>? AND p.disabled=0""",
            (cid, now),
        ).fetchone()
        if row is None:
            raise AuthorizationDenied("Credential unavailable")
        return cid, row[0], row[1]

    def grant(
        self,
        tenant: str,
        principal: str,
        operation: str,
        context: Context,
        purpose: str,
        evidence: str,
        expires: int,
    ) -> str:
        pid = self._principal(tenant, principal)
        if operation not in _OPERATIONS:
            raise ValueError("Unknown operation")
        ctx = self._digest("context", context.data())
        if operation.startswith("oscu:") and not context.branch:
            raise ValueError("OSCU requires approved synthetic branch and device")
        purpose_digest = self._digest("purpose", _fixture(purpose))
        evidence_digest = self._digest("evidence", _fixture(evidence))
        gid = self._digest("grant", [pid, operation, ctx, purpose_digest])
        with self._transaction() as db:
            if (
                db.execute(
                    "SELECT 1 FROM scopes WHERE principal=? AND operation=?", (pid, operation)
                ).fetchone()
                is None
            ):
                raise AuthorizationDenied("Operation outside principal scope")
            db.execute(
                "INSERT INTO grants(id,principal,operation,context,purpose,evidence,expires) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    gid,
                    pid,
                    operation,
                    ctx,
                    purpose_digest,
                    evidence_digest,
                    _expiry(expires, int(time.time())),
                ),
            )
            self._audit(db, "grant.recorded", pid, gid)
        return gid

    def record_consent(self, grant_id: str, evidence: str, expires: int) -> None:
        with self._transaction() as db:
            row = db.execute(
                "SELECT principal,expires,revoked FROM grants WHERE id=?", (grant_id,)
            ).fetchone()
            if row is None or row[2] or not int(time.time()) < expires <= row[1]:
                raise AuthorizationDenied("Grant unavailable")
            db.execute(
                "INSERT INTO consents(grant_id,evidence,expires) VALUES (?,?,?)",
                (
                    grant_id,
                    self._digest("consent-evidence", _fixture(evidence)),
                    _expiry(expires, int(time.time())),
                ),
            )
            self._audit(db, "consent.recorded", row[0], grant_id)

    def revoke_consent(self, grant_id: str) -> None:
        self._revoke_record("consents", "grant_id", grant_id, "consent.revoked")

    def revoke_grant(self, grant_id: str) -> None:
        self._revoke_record("grants", "id", grant_id, "grant.revoked")

    def _revoke_record(self, table: str, column: str, grant_id: str, event: str) -> None:
        with self._transaction() as db:
            row = db.execute("SELECT principal FROM grants WHERE id=?", (grant_id,)).fetchone()
            if (
                row is None
                or db.execute(
                    f"UPDATE {table} SET revoked=1 WHERE {column}=? AND revoked=0", (grant_id,)
                ).rowcount
                != 1
            ):
                raise AuthorizationDenied("Grant or consent unavailable")
            self._audit(db, event, row[0], grant_id)

    def dispatch(
        self,
        key: str,
        operation: str,
        context: Context,
        purpose: str,
        payload: Mapping,
        idempotency_key: str | None = None,
    ) -> Dispatch:
        if operation not in _OPERATIONS or not isinstance(payload, Mapping):
            raise ValueError("Unknown operation or invalid payload")
        data = context.data()
        if operation.startswith("oscu:") and not context.branch:
            raise ValueError("OSCU context required")
        ctx = self._digest("context", data)
        purpose_hash = self._digest("purpose", _fixture(purpose))
        mutates = _OPERATIONS[operation]
        if mutates and not valid_idempotency_key(idempotency_key):
            raise ValueError("Idempotency key required")
        with self._transaction() as db:
            now = int(time.time())
            _, pid, tid = self._identity(db, key, now)
            grant_id = self._digest("grant", [pid, operation, ctx, purpose_hash])
            granted = db.execute(
                """SELECT 1 FROM grants g JOIN consents c ON c.grant_id=g.id
                   JOIN scopes s ON s.principal=g.principal AND s.operation=g.operation
                   WHERE g.id=? AND g.principal=? AND g.revoked=0 AND c.revoked=0
                   AND g.expires>? AND c.expires>?""",
                (grant_id, pid, now, now),
            ).fetchone()
            if granted is None:
                self._audit(db, "dispatch.denied", pid, grant_id)
                return Dispatch("denied")
            db.execute("DELETE FROM quota WHERE principal=? AND hit<=?", (pid, now - 60))
            count = db.execute("SELECT count(*) FROM quota WHERE principal=?", (pid,)).fetchone()[0]
            if count >= self.limit:
                self._audit(db, "dispatch.rate-limited", pid, grant_id)
                return Dispatch("rate-limited")
            db.execute("INSERT INTO quota VALUES (?,?)", (pid, now))
            if not mutates:
                self._audit(db, "dispatch.read", pid, grant_id)
                return Dispatch("authorized")
            reservation = self._digest("reservation", [tid, operation, idempotency_key])
            fingerprint = self._digest("fingerprint", [ctx, purpose_hash, dict(payload)])
            row = db.execute(
                "SELECT fingerprint,state FROM reservations WHERE id=?", (reservation,)
            ).fetchone()
            if row:
                state = row[1] if hmac.compare_digest(row[0], fingerprint) else "conflict"
                self._audit(db, "dispatch." + state, pid, reservation)
                return Dispatch(state, reservation)
            ticket = secrets.token_hex(32)
            db.execute(
                "INSERT INTO reservations VALUES (?,?,?,'pending')",
                (reservation, fingerprint, self._digest("ticket", ticket)),
            )
            self._audit(db, "dispatch.reserved", pid, reservation)
            return Dispatch("reserved", reservation, ticket)

    def finish(self, dispatch: Dispatch, state: str) -> None:
        if dispatch.state != "reserved" or not dispatch.ticket or state not in {"completed", "unknown"}:
            raise ValueError("Owned pending reservation and conservative outcome required")
        with self._transaction() as db:
            result = db.execute(
                "UPDATE reservations SET state=? WHERE id=? AND owner=? AND state='pending'",
                (state, dispatch.reservation, self._digest("ticket", dispatch.ticket)),
            )
            if result.rowcount != 1:
                raise AuthorizationDenied("Reservation unavailable")
            self._audit(db, "reservation." + state, self._digest("worker", "fixture"), dispatch.reservation)

    def abandon_pending(
        self, reservation: str, *, confirmed_abandoned: bool, evidence: str, reviewer: str
    ) -> None:
        """Synthetic reviewer attestation only; does not establish real worker quiescence."""
        if confirmed_abandoned is not True:
            raise ValueError("Confirmed abandonment required")
        actor = self._digest("reviewer", _fixture(reviewer))
        proof = self._digest("abandonment-evidence", _fixture(evidence))
        with self._transaction() as db:
            result = db.execute(
                "UPDATE reservations SET state='unknown' WHERE id=? AND state='pending'", (reservation,)
            )
            if result.rowcount != 1:
                raise AuthorizationDenied("Only abandoned pending outcomes may be reviewed")
            self._audit(
                db, "reservation.abandoned-pending", actor, self._digest("resolution", [reservation, proof])
            )

    def reconcile(self, reservation: str, *, applied: bool, evidence: str, reviewer: str) -> None:
        """Synthetic independent evidence; neither outcome permits automatic re-dispatch."""
        if type(applied) is not bool:
            raise ValueError("Explicit outcome required")
        actor = self._digest("reviewer", _fixture(reviewer))
        proof = self._digest("reconciliation-evidence", _fixture(evidence))
        state = "reconciled-applied" if applied else "reconciled-not-applied"
        with self._transaction() as db:
            result = db.execute(
                "UPDATE reservations SET state=? WHERE id=? AND state='unknown'", (state, reservation)
            )
            if result.rowcount != 1:
                raise AuthorizationDenied("Only unknown outcomes may be reconciled")
            self._audit(db, "reservation." + state, actor, self._digest("resolution", [reservation, proof]))
