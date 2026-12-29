"""Atomic local request journal for synthetic acceptance, not a distributed production store.

It persists only keyed digests and a minimal outcome state. Pending/unknown entries
are never automatically cleared or retried. No taxpayer records or credentials are stored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
from collections.abc import Mapping


def digest(secret: bytes, data: object) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hmac.new(secret, encoded, hashlib.sha256).hexdigest()


class Journal:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS request_journal (
            key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('pending', 'completed', 'unknown'))
        )""")

    def reserve(self, key: str, fingerprint: str) -> str:
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                row = self.db.execute(
                    "SELECT fingerprint,state FROM request_journal WHERE key=?", (key,)
                ).fetchone()
                if row is not None:
                    result = row[1] if hmac.compare_digest(row[0], fingerprint) else "conflict"
                else:
                    self.db.execute(
                        "INSERT INTO request_journal VALUES (?, ?, ?)", (key, fingerprint, "pending")
                    )
                    result = "reserved"
                self.db.commit()
                return result
            except BaseException:
                self.db.rollback()
                raise

    def finish(self, key: str, fingerprint: str, state: str) -> None:
        if state not in {"completed", "unknown"}:
            raise ValueError("Invalid outcome")
        with self._lock:
            cursor = self.db.execute(
                "UPDATE request_journal SET state=? WHERE key=? AND fingerprint=? AND state='pending'",
                (state, key, fingerprint),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Journal reservation unavailable")

    def close(self) -> None:
        self.db.close()


def request_fingerprint(secret: bytes, payload: Mapping, context: Mapping) -> str:
    return digest(secret, {"payload": payload, "context": context})
