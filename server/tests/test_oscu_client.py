import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.kra_client import KraError
from app.oscu_client import DirectOscuClient


def build(handler):
    settings = Settings(
        mock=True,
        proxy_api_keys=("local-test-key",),
        etims_oscu_enabled=True,
        etims_oscu_consumer_key="local-key",
        etims_oscu_consumer_secret="local-secret",
        etims_oscu_app_id="local-app",
    )
    return DirectOscuClient(settings, transport=httpx.MockTransport(handler))


async def test_token_and_operation_use_separate_direct_host():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/v1/token/generate":
            return httpx.Response(200, json={"access_token": "direct-token", "expires_in": 3600})
        return httpx.Response(200, json={"accepted": True})

    client = build(handler)
    result = await client.invoke(
        "branch-list",
        {},
        {
            "tin": "A123456789Z",
            "bhfId": "00",
            "cmcKey": "branch-context",
        },
    )
    assert seen[0].url.path == "/v1/token/generate"
    assert seen[1].url.path == "/etims-oscu/api/v1/branchList"
    assert seen[1].headers["authorization"] == "Bearer direct-token"
    assert seen[1].headers["apigee_app_id"] == "local-app"
    assert result["data"] == {"accepted": True}
    await client.aclose()


async def test_initialize_does_not_require_branch_headers():
    def handler(request):
        if request.url.path == "/v1/token/generate":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        assert request.url.path.endswith("/initialize")
        return httpx.Response(200, json={"ok": True})

    client = build(handler)
    await client.invoke("oscu-initialization", {"tin": "x"}, {})
    await client.aclose()


async def test_unknown_operation_is_rejected_without_network_call():
    calls = []
    client = build(lambda request: calls.append(request))
    with pytest.raises(KraError) as error:
        await client.invoke("not-listed", {}, {})
    assert error.value.code == "oscu_operation_not_found"
    assert calls == []
    await client.aclose()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(429),
        httpx.Response(503),
        httpx.Response(200, text=""),
        httpx.Response(200, text="not-json"),
    ],
)
async def test_mutation_unknown_never_retried(response):
    calls = []

    def fixture(request):
        if request.url.path == "/v1/token/generate":
            return httpx.Response(200, json={"access_token": "fixture", "expires_in": 3600})
        calls.append(request)
        return response

    client = build(fixture)
    try:
        with pytest.raises(KraError) as exc:
            await client.invoke("save-item", {}, {"tin": "fixture", "bhfId": "00", "cmcKey": "fixture"})
        assert exc.value.code == "oscu_outcome_unknown"
        assert len(calls) == 1
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "case",
    json.loads(
        (Path(__file__).resolve().parents[2] / "contracts/fixtures/phase4-oscu-examples.json").read_text()
    )["operations"],
    ids=lambda case: case["id"],
)
async def test_official_example_shape_through_async_mock_transport(case):
    context = {"tin": "fixture-value", "bhfId": "fixture-value", "cmcKey": "fixture-context"}
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/v1/token/generate":
            assert request.method == "GET"
            assert request.url.params["grant_type"] == "client_credentials"
            return httpx.Response(200, json={"access_token": "fixture-token", "expires_in": 3600})
        assert request.method == case["method"]
        assert str(request.url) == "https://sbx.kra.go.ke/etims-oscu/api/v1" + case["path"]
        assert request.headers["authorization"] == "Bearer fixture-token"
        assert request.headers["apigee_app_id"] == "local-app"
        assert json.loads(request.content) == case["payload"]
        for name, value in context.items():
            assert request.headers.get(name) == (value if name in case["headers"] else None)
        return httpx.Response(200, json={"fixture": True})

    client = build(handler)
    try:
        response = await client.invoke(case["id"], case["payload"], context)
        assert response["data"] == {"fixture": True}
        assert len(calls) == 2
    finally:
        await client.aclose()
