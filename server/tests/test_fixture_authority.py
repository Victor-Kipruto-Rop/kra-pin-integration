from __future__ import annotations

import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.fixture_authority import AuthorizationDenied, Context, FixtureAuthority
from app.kra_client import KraError
from app.main import create_app

TENANT, PRINCIPAL = "fixture-company", "fixture-member"
CTX = Context("fixture-taxpayer", "fixture-branch", "fixture-device")
PURPOSE, WRITE, READ = "fixture-stock", "oscu:save-item", "oscu:branch-list"
IDEMPOTENCY = "fixture-reservation-001"


def cutoff():
    return int(time.time()) + 1200


def provision(store, operation=WRITE, tenant=TENANT, principal=PRINCIPAL, context=CTX):
    store.create_principal(tenant, principal, {operation})
    key = store.issue_key(tenant, principal, cutoff())
    expires = cutoff()
    grant = store.grant(tenant, principal, operation, context, PURPOSE, "fixture-authority", expires)
    store.record_consent(grant, "fixture-consent", expires - 1)
    return key, grant


@pytest.fixture
def state(tmp_path):
    secret = secrets.token_bytes(32)
    path = tmp_path / "authority.db"
    return FixtureAuthority(path, secret, limit=100), secret


def dispatch(store, key, context=CTX, payload=None, idem=IDEMPOTENCY, purpose=PURPOSE, op=WRITE):
    return store.dispatch(key, op, context, purpose, payload or {"item": "fixture-item"}, idem)


@pytest.mark.parametrize(
    "context,purpose,operation",
    [
        (Context("fixture-other", CTX.branch, CTX.device), PURPOSE, WRITE),
        (Context(CTX.taxpayer, "fixture-other", CTX.device), PURPOSE, WRITE),
        (Context(CTX.taxpayer, CTX.branch, "fixture-other"), PURPOSE, WRITE),
        (CTX, "fixture-other-purpose", WRITE),
        (CTX, PURPOSE, READ),
    ],
)
def test_grant_is_exact_and_denies_cross_context(state, context, purpose, operation):
    store, _ = state
    key, _ = provision(store)
    assert dispatch(store, key, context=context, purpose=purpose, op=operation).state == "denied"
    assert dispatch(store, key).state == "reserved"


def test_subject_authority_without_recorded_consent_is_denied(state):
    store, _ = state
    store.create_principal(TENANT, PRINCIPAL, {WRITE})
    key = store.issue_key(TENANT, PRINCIPAL, cutoff())
    expires = cutoff()
    grant = store.grant(TENANT, PRINCIPAL, WRITE, CTX, PURPOSE, "fixture-proof", expires)
    assert dispatch(store, key).state == "denied"
    with pytest.raises(AuthorizationDenied):
        store.record_consent(grant, "fixture-consent", expires + 1)
    store.record_consent(grant, "fixture-consent", expires - 1)
    assert dispatch(store, key).state == "reserved"
    store.revoke_consent(grant)
    assert dispatch(store, key).state == "denied"


def test_grant_expiration_revocation_and_key_expiry(state, monkeypatch):
    store, _ = state
    key, grant = provision(store)
    store.revoke_grant(grant)
    assert dispatch(store, key).state == "denied"
    now = int(time.time())
    monkeypatch.setattr("app.fixture_authority.time.time", lambda: now + 1800)
    with pytest.raises(AuthorizationDenied):
        dispatch(store, key)


def test_rotation_rechecks_grants_and_stable_reservations(state):
    store, secret = state
    key, _ = provision(store)
    reservation = dispatch(store, key)
    store.finish(reservation, "completed")
    new = store.rotate_key(key, cutoff())
    with pytest.raises(AuthorizationDenied):
        dispatch(store, key)
    reopened = FixtureAuthority(store.path, secret)
    assert dispatch(reopened, new).state == "completed"
    assert dispatch(reopened, new, payload={"item": "fixture-different"}).state == "conflict"
    store.revoke_key(new)
    with pytest.raises(AuthorizationDenied):
        dispatch(reopened, new)


def test_tenant_isolation_and_cross_principal_idempotency(state):
    store, _ = state
    key, _ = provision(store)
    other_key, _ = provision(store, tenant="fixture-other-tenant")
    same_tenant_key, _ = provision(store, principal="fixture-second-member")
    first = dispatch(store, key)
    other = dispatch(store, other_key)
    assert first.state == other.state == "reserved"
    assert first.reservation != other.reservation
    assert dispatch(store, same_tenant_key).state == "pending"


def test_atomic_reservation_rate_limit_and_crash_recovery(state):
    store, secret = state
    key, _ = provision(store)
    peer = FixtureAuthority(store.path, secret, limit=100)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda i: dispatch(store if i % 2 else peer, key), range(24)))
    assert [r.state for r in results].count("reserved") == 1
    pending = next(r for r in results if r.state == "reserved")
    reopened = FixtureAuthority(store.path, secret, limit=100)
    assert dispatch(reopened, key).state == "pending"
    with pytest.raises(AuthorizationDenied):
        reopened.finish(replace(pending, ticket=secrets.token_hex(32)), "completed")
    reopened.finish(pending, "unknown")
    assert dispatch(reopened, key).state == "unknown"
    with pytest.raises(AuthorizationDenied):
        store.finish(pending, "completed")
    reopened.reconcile(
        pending.reservation, applied=False, evidence="fixture-status-proof", reviewer="fixture-reviewer"
    )
    assert dispatch(reopened, key).state == "reconciled-not-applied"
    with pytest.raises(AuthorizationDenied):
        reopened.reconcile(
            pending.reservation, applied=True, evidence="fixture-proof", reviewer="fixture-reviewer"
        )


def test_quota_persists_across_rotation_and_concurrent_connections(tmp_path):
    secret = secrets.token_bytes(32)
    store = FixtureAuthority(tmp_path / "security.db", secret, limit=3)
    key, _ = provision(store, operation=READ)
    peer = FixtureAuthority(store.path, secret, limit=3)
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda i: dispatch(store if i % 2 else peer, key, op=READ), range(12)))
    assert [r.state for r in results].count("authorized") == 3
    key = store.rotate_key(key, cutoff())
    assert dispatch(peer, key, op=READ).state == "rate-limited"


def test_digest_only_store_audit_chain_and_secret_mismatch(state):
    store, _ = state
    key, grant = provision(store)
    r = dispatch(store, key)
    store.finish(r, "unknown")
    store.revoke_consent(grant)
    count, head = store.audit_head()
    assert count >= 6 and len(head) == 64
    data = store.path.read_bytes()
    for raw in (
        key,
        TENANT,
        PRINCIPAL,
        CTX.taxpayer,
        CTX.branch,
        CTX.device,
        PURPOSE,
        IDEMPOTENCY,
        "fixture-item",
    ):
        assert raw.encode() not in data
    with pytest.raises(ValueError):
        FixtureAuthority(store.path, secrets.token_bytes(32))
    with sqlite3.connect(store.path) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM audit")
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE audit SET event='modified' WHERE seq=1")
    with pytest.raises(RuntimeError, match="integrity"):
        store.audit_head()


class SyntheticOscu:
    def __init__(self, *, errors=False):
        self.calls = 0
        self.errors = errors

    def operation(self, operation_id):
        return {"id": operation_id, "mutates": operation_id == "save-item"}

    async def invoke(self, operation_id, payload, context):
        self.calls += 1
        if self.errors:
            raise KraError(502, "fixture_unknown", "Synthetic uncertain outcome")
        return {"operation": operation_id, "mock": True, "outcome": "fixture-accepted"}

    async def aclose(self):
        pass


def make_app(store, oscu):
    return create_app(
        Settings(mock=True, proxy_api_keys=("legacy-fixture",)), oscu_client=oscu, fixture_authority=store
    )


def http_headers(key):
    return {
        "X-API-Key": key,
        "X-ETIMS-TIN": CTX.taxpayer,
        "X-ETIMS-BHF-ID": CTX.branch,
        "X-ETIMS-CMC-KEY": "fixture-cmc",
        "X-Fixture-Device": CTX.device,
        "X-Fixture-Purpose": PURPOSE,
        "Idempotency-Key": IDEMPOTENCY,
    }


def test_actual_fastapi_route_enforces_authority_rotation_and_durable_replay(state):
    store, secret = state
    key, grant = provision(store)
    oscu = SyntheticOscu()
    body = {"consent": True, "payload": {"item": "fixture-item"}}
    route = "/v1/etims/oscu/save-item"
    with TestClient(make_app(store, oscu)) as client:
        assert client.post(route, json=body, headers=http_headers("legacy-fixture")).status_code == 401
        assert (
            client.post(
                route, json=body, headers={**http_headers(key), "X-Fixture-Device": "fixture-other"}
            ).status_code
            == 403
        )
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 200
        assert oscu.calls == 1
    new = store.rotate_key(key, cutoff())
    peer = FixtureAuthority(store.path, secret)
    second = SyntheticOscu()
    with TestClient(make_app(peer, second)) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 401
        replay = client.post(route, json=body, headers=http_headers(new))
        assert replay.status_code == 200 and replay.json()["replayed"]
        assert (
            client.post(
                route,
                json={"consent": True, "payload": {"item": "fixture-different"}},
                headers=http_headers(new),
            ).status_code
            == 409
        )
        store.revoke_consent(grant)
        assert client.post(route, json=body, headers=http_headers(new)).status_code == 403
        assert second.calls == 0


def test_http_uncertain_outcome_is_never_replayed_after_restart(state):
    store, secret = state
    key, _ = provision(store)
    body = {"consent": True, "payload": {}}
    route = "/v1/etims/oscu/save-item"
    with TestClient(make_app(store, SyntheticOscu(errors=True))) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 502
    other = SyntheticOscu()
    with TestClient(make_app(FixtureAuthority(store.path, secret), other)) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 409
        assert other.calls == 0


def test_store_unavailable_never_dispatches(state, monkeypatch):
    store, _ = state
    key, _ = provision(store)
    oscu = SyntheticOscu()

    def unavailable(*_args):
        raise sqlite3.OperationalError("fixture internal error")

    monkeypatch.setattr(store, "dispatch", unavailable)
    with TestClient(make_app(store, oscu)) as client:
        response = client.post(
            "/v1/etims/oscu/save-item", json={"consent": True, "payload": {}}, headers=http_headers(key)
        )
    assert response.status_code == 503
    assert "fixture internal error" not in response.text
    assert oscu.calls == 0


def test_scoped_legacy_fixture_cannot_bypass_oscu_scope():
    import json

    from app.policy import key_identity

    with TestClient(
        create_app(
            Settings(
                mock=True,
                proxy_api_keys=("fixture-token",),
                proxy_scopes_json=json.dumps({key_identity("fixture-token"): ["pin-checker-by-pin"]}),
            ),
            oscu_client=SyntheticOscu(),
        )
    ) as client:
        assert (
            client.post(
                "/v1/etims/oscu/branch-list",
                json={"consent": True, "payload": {}},
                headers={"X-API-Key": "fixture-token"},
            ).status_code
            == 403
        )


def test_unclassified_nonempty_response_is_not_completed(state):
    store, secret = state
    key, _ = provision(store)

    class Ambiguous(SyntheticOscu):
        async def invoke(self, operation_id, payload, context):
            self.calls += 1
            return {"status": "unknown"}

    route = "/v1/etims/oscu/save-item"
    body = {"consent": True, "payload": {}}
    with TestClient(make_app(store, Ambiguous())) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 502
    next_transport = SyntheticOscu()
    with TestClient(make_app(FixtureAuthority(store.path, secret), next_transport)) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 409
    assert next_transport.calls == 0


def test_abandoned_pending_review_is_audited_and_never_replays(state, monkeypatch):
    store, secret = state
    key, _ = provision(store)
    oscu = SyntheticOscu()
    body = {"consent": True, "payload": {}}
    route = "/v1/etims/oscu/save-item"

    def fail_finish(*_args):
        raise sqlite3.OperationalError("fixture finalization unavailable")

    # Simulate a worker losing durable finalization after the synthetic effect.
    monkeypatch.setattr(store, "finish", fail_finish)
    with TestClient(make_app(store, oscu)) as client:
        response = client.post(route, json=body, headers=http_headers(key))
        assert response.status_code == 503 and oscu.calls == 1
    reopened = FixtureAuthority(store.path, secret)
    with sqlite3.connect(store.path) as db:
        reservation, status = db.execute("SELECT id,state FROM reservations").fetchone()
    assert status == "pending"
    second = SyntheticOscu()
    with TestClient(make_app(reopened, second)) as client:
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 409
        with pytest.raises(ValueError):
            reopened.abandon_pending(
                reservation, confirmed_abandoned=False, evidence="fixture-proof", reviewer="fixture-reviewer"
            )
        reopened.abandon_pending(
            reservation, confirmed_abandoned=True, evidence="fixture-proof", reviewer="fixture-reviewer"
        )
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 409
        reopened.reconcile(
            reservation, applied=False, evidence="fixture-provider-proof", reviewer="fixture-reviewer"
        )
        assert client.post(route, json=body, headers=http_headers(key)).status_code == 409
    assert second.calls == 0
    with sqlite3.connect(store.path) as db:
        assert (
            db.execute("SELECT count(*) FROM audit WHERE event='reservation.abandoned-pending'").fetchone()[0]
            == 1
        )
    assert reopened.audit_head()[0] >= 1
