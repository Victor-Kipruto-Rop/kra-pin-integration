import json
from pathlib import Path

import pytest
import httpx

from kra_pin_oscu import DirectOscuClient, OscuError


def client():
    return DirectOscuClient(
        "consumer",
        "secret",
        "app-id",
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request")),
    )


def test_registry_has_23_operations():
    instance = client()
    try:
        assert len(instance._operations) == 23
    finally:
        instance.close()


def test_unknown_operation_fails_before_network():
    instance = client()
    try:
        with pytest.raises(ValueError, match="Unknown OSCU"):
            instance.invoke("not-real", {}, {})
    finally:
        instance.close()


def test_mutating_operation_requires_explicit_confirmation():
    instance = client()
    try:
        with pytest.raises(ValueError, match="mutate"):
            instance.invoke(
                "save-item", {}, {"tin": "P123", "bhfId": "00", "cmcKey": "x"}
            )
    finally:
        instance.close()


def test_initialization_manifest_requires_only_app_id_header():
    instance = client()
    try:
        operation = instance._operations["oscu-initialization"]
        assert operation["headers"] == ["apigee_app_id"]
        assert operation["mutates"] is True
    finally:
        instance.close()


@pytest.mark.parametrize(
    "operation_response",
    [
        httpx.Response(503, json={"error": "temporary"}),
        httpx.Response(200, text="not-json"),
        httpx.Response(401, json={}),
        httpx.Response(429, json={}),
        httpx.Response(200, text=""),
        httpx.Response(200, text="x" * 65537),
    ],
)
def test_mutation_ambiguous_response_is_marked_unknown(operation_response):

    def handler(request):
        if request.url.path == "/v1/token/generate":
            return httpx.Response(
                200, json={"access_token": "token", "expires_in": 3600}
            )
        return operation_response

    instance = DirectOscuClient(
        "consumer",
        "secret",
        "app-id",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(OscuError) as error:
            instance.invoke(
                "save-item",
                {"itemCd": "item-1"},
                {"tin": "P123", "bhfId": "00", "cmcKey": "x"},
                confirm_mutation=True,
            )
        assert error.value.code == "oscu_outcome_unknown"
        assert error.value.outcome_unknown is True
    finally:
        instance.close()


def test_network_default_is_rejected():
    with pytest.raises(ValueError, match="synthetic"):
        DirectOscuClient("fixture", "fixture", "fixture")


# Official collection example shape, not an approved KRA payload schema.
PHASE4 = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "contracts/fixtures/phase4-oscu-examples.json"
    ).read_text()
)
CONTEXT = {
    "tin": "fixture-value",
    "bhfId": "fixture-value",
    "cmcKey": "fixture-context",
}


@pytest.mark.parametrize("case", PHASE4["operations"], ids=lambda case: case["id"])
def test_phase4_collection_wire_shape(case):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/v1/token/generate":
            assert request.method == "GET"
            assert request.url.params["grant_type"] == "client_credentials"
            assert request.headers["authorization"].startswith("Basic ")
            return httpx.Response(
                200, json={"access_token": "fixture-token", "expires_in": 3600}
            )
        assert request.method == case["method"]
        assert str(request.url) == PHASE4["base_url"] + case["path"]
        assert json.loads(request.content) == case["payload"]
        assert request.headers["authorization"] == "Bearer fixture-token"
        assert request.headers["apigee_app_id"] == "fixture-app"
        for name, value in CONTEXT.items():
            assert request.headers.get(name) == (
                value if name in case["headers"] else None
            )
        return httpx.Response(200, json={"fixture": True})

    with DirectOscuClient(
        "fixture-key",
        "fixture-secret",
        "fixture-app",
        transport=httpx.MockTransport(handler),
    ) as instance:
        if case["mutates"]:
            with pytest.raises(ValueError, match="mutate"):
                instance.invoke(case["id"], case["payload"], CONTEXT)
            assert not calls
        assert instance.invoke(
            case["id"], case["payload"], CONTEXT, confirm_mutation=case["mutates"]
        ) == {"fixture": True}
        assert len(calls) == 2


@pytest.mark.parametrize(
    "case",
    [c for c in PHASE4["operations"] if c["mutates"]],
    ids=lambda case: case["id"],
)
@pytest.mark.parametrize(
    "status,body",
    [
        (401, "{}"),
        (429, "{}"),
        (503, "{}"),
        (200, "not-json"),
        (200, ""),
        (200, "x" * 65537),
    ],
)
def test_phase4_collection_unknown_never_replays(case, status, body):
    calls = []

    def handler(request):
        if request.url.path == "/v1/token/generate":
            return httpx.Response(
                200, json={"access_token": "fixture-token", "expires_in": 3600}
            )
        calls.append(request)
        return httpx.Response(status, text=body)

    with DirectOscuClient(
        "fixture-key",
        "fixture-secret",
        "fixture-app",
        transport=httpx.MockTransport(handler),
    ) as instance:
        with pytest.raises(OscuError) as exc:
            instance.invoke(case["id"], case["payload"], CONTEXT, confirm_mutation=True)
        assert exc.value.outcome_unknown and exc.value.code == "oscu_outcome_unknown"
        assert len(calls) == 1


TOKEN_VECTORS = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "contracts/fixtures/phase5-oscu-token-vectors.json"
    ).read_text()
)["cases"]


@pytest.mark.parametrize("vector", TOKEN_VECTORS, ids=lambda v: v["id"])
def test_phase5_token_contract(vector):
    calls = []

    def transport(request):
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(vector["http_status"], text=vector["body"])
        return httpx.Response(200, json={"fixture": True})

    with DirectOscuClient(
        "fixture-key",
        "fixture-secret",
        "fixture-app",
        transport=httpx.MockTransport(transport),
    ) as instance:
        if vector["accepted"]:
            assert instance.invoke("branch-list", {}, CONTEXT) == {"fixture": True}
            assert calls == ["GET", "POST"]
        else:
            with pytest.raises(OscuError) as exc:
                instance.invoke("save-item", {}, CONTEXT, confirm_mutation=True)
            assert exc.value.code == "oscu_auth_failed"
            assert calls == ["GET"]


def test_phase5_token_lifecycle_no_automatic_replay():
    calls = []
    tokens = iter(
        [("fixture-one", 3600), ("fixture-two", "1"), ("fixture-three", 3600)]
    )

    def transport(request):
        if request.method == "GET":
            token, ttl = next(tokens)
            calls.append(("GET", token))
            return httpx.Response(200, json={"access_token": token, "expires_in": ttl})
        calls.append(("POST", request.headers["authorization"]))
        if request.url.path.endswith("/saveItem"):
            return httpx.Response(401)
        return httpx.Response(200, json={"fixture": True})

    with DirectOscuClient(
        "fixture-key",
        "fixture-secret",
        "fixture-app",
        transport=httpx.MockTransport(transport),
    ) as instance:
        instance.invoke("branch-list", {}, CONTEXT)
        instance.invoke("branch-list", {}, CONTEXT)
        with pytest.raises(OscuError) as exc:
            instance.invoke("save-item", {}, CONTEXT, confirm_mutation=True)
        assert exc.value.outcome_unknown
        assert calls == [
            ("GET", "fixture-one"),
            ("POST", "Bearer fixture-one"),
            ("POST", "Bearer fixture-one"),
            ("POST", "Bearer fixture-one"),
        ]
        instance.invoke("branch-list", {}, CONTEXT)
        instance.invoke("branch-list", {}, CONTEXT)
        assert calls[-4:] == [
            ("GET", "fixture-two"),
            ("POST", "Bearer fixture-two"),
            ("GET", "fixture-three"),
            ("POST", "Bearer fixture-three"),
        ]


def test_phase5_concurrent_token_single_flight():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock

    counter = {"GET": 0, "POST": 0}
    lock = Lock()

    def transport(request):
        with lock:
            counter[request.method] += 1
        if request.method == "GET":
            return httpx.Response(
                200, json={"access_token": "fixture-token", "expires_in": 3600}
            )
        return httpx.Response(200, json={"fixture": True})

    with DirectOscuClient(
        "fixture-key",
        "fixture-secret",
        "fixture-app",
        transport=httpx.MockTransport(transport),
    ) as instance:
        with ThreadPoolExecutor(max_workers=8) as pool:
            assert (
                list(
                    pool.map(
                        lambda _: instance.invoke("branch-list", {}, CONTEXT), range(16)
                    )
                )
                == [{"fixture": True}] * 16
            )
    assert counter == {"GET": 1, "POST": 16}
