import concurrent.futures
import json

import pytest
from fastapi.testclient import TestClient

from app.config import ConfigError, Settings, validate_settings
from app.journal import Journal, request_fingerprint
from app.kra_client import KraError, parse_pin_response
from app.main import create_app
from app.policy import key_identity


@pytest.mark.parametrize(
    "settings",
    [
        Settings(environment="production", pin_key="fake", pin_secret="fake", proxy_api_keys=("k",)),
        Settings(mock=True, proxy_api_keys=("k",), include_raw=True),
        Settings(mock=True, proxy_api_keys=("k",), rate_limit_per_minute=0),
        Settings(mock=True, proxy_api_keys=("k",), etims_oscu_enabled=True),
        Settings(mock=True, proxy_api_keys=("k",), timeout_seconds=float("nan")),
    ],
)
def test_unsafe_settings(settings):
    with pytest.raises(ConfigError):
        validate_settings(settings)


def test_generic_message_is_not_a_pin_record():
    with pytest.raises(KraError):
        parse_pin_response(200, {"data": {"message": "not a taxpayer record"}})


def test_scopes_and_redacted_validation():
    client = TestClient(
        create_app(
            Settings(
                mock=True,
                proxy_api_keys=("key",),
                proxy_scopes_json=json.dumps(
                    {
                        key_identity("key"): ["pin-checker-by-pin"],
                    }
                ),
            )
        )
    )
    headers = {"X-API-Key": "key"}
    assert (
        client.post(
            "/v1/pin/verify-by-id", json={"consent": True, "taxpayer_id": "00000000"}, headers=headers
        ).status_code
        == 403
    )
    result = client.post(
        "/v1/pin/verify", json={"consent": "sensitive-invalid", "pin": "A000000000B"}, headers=headers
    )
    assert result.status_code == 422 and "sensitive-invalid" not in result.text
    assert result.headers["cache-control"] == "no-store"
    assert client.post("/v1/pin/verify", content=b"x" * 65537, headers=headers).status_code == 413


def test_two_connections_reserve_one_operation_and_persist_uncertainty(tmp_path):
    p = str(tmp_path / "journal.db")
    a, b = Journal(p), Journal(p)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda j: j.reserve("key", "fingerprint"), [a, b]))
    assert sorted(results) == ["pending", "reserved"]
    a.close()
    b.close()
    restarted = Journal(p)
    assert restarted.reserve("key", "fingerprint") == "pending"
    assert restarted.reserve("key", "other") == "conflict"
    restarted.finish("key", "fingerprint", "unknown")
    assert restarted.reserve("key", "fingerprint") == "unknown"
    restarted.close()


def test_context_changes_fingerprint():
    payload = {"item": "demo"}
    assert request_fingerprint(b"secret", payload, {"tenant": "a"}) != request_fingerprint(
        b"secret", payload, {"tenant": "b"}
    )


def test_duplicate_json_keys_and_nonfinite_are_rejected():
    client = TestClient(create_app(Settings(mock=True, proxy_api_keys=("key",))))
    headers = {"X-API-Key": "key", "Content-Type": "application/json"}
    for body in (b'{"consent":false,"consent":true,"pin":"A000000000B"}', b'{"consent":true,"pin":NaN}'):
        assert client.post("/v1/pin/verify", content=body, headers=headers).status_code == 422


def test_fixture_http_env_cannot_activate_normal_catalog(monkeypatch):
    monkeypatch.setenv("KRA_PHASE3_FIXTURE", "1")
    monkeypatch.setenv("KRA_PHASE3_HTTP", "1")
    with TestClient(create_app(Settings(mock=True, proxy_api_keys=("normal-key",)))) as client:
        url = "/v1/kra/nil-return-filing"
        body = {"consent": True, "payload": {}}
        headers = {"Idempotency-Key": "fixture-immutable-key"}
        assert (
            client.post(
                url, json=body, headers={**headers, "X-API-Key": "fixture-key-" + "a" * 64}
            ).status_code
            == 401
        )
        assert client.post(url, json=body, headers={**headers, "X-API-Key": "normal-key"}).status_code == 501
