"""Documentation-derived fixture oracle, deliberately not imported by any API.

Does not accept a network transport, credentials, or provider URL. The schemas
are an explicitly bounded local subset of the published examples, not a full
or approved provider contract. Unknown responses can never become successes.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_JSON_BYTES = 65_536
REGISTRY = Path(__file__).with_name("phase2-contract-review.json")
REVIEWED = {
    "fetch-taxpayer-obligations": "obligation-list",
    "know-kra-tax-service-office": "station",
    "excise-license-checker-by-pin": "excise-list",
}


class InvalidFixture(ValueError):
    """A generic error; never disclose raw fixture values."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidFixture("Duplicate JSON member")
        result[key] = value
    return result


def _invalid_number(_: str) -> None:
    raise InvalidFixture("Non-finite number")


def decode(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_JSON_BYTES:
        raise InvalidFixture("Fixture size")
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_invalid_number)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidFixture("Invalid JSON") from exc
    if type(body) is not dict:
        raise InvalidFixture("Object required")
    return body


def _check_schema(schema: dict | bool) -> None:
    """Reject unsupported schema keywords instead of silently ignoring them."""
    if schema is False:
        return
    if not isinstance(schema, dict):
        raise InvalidFixture("Unsupported schema")
    kind = schema.get("type")
    supported = {
        "object": {"type", "properties", "required", "additionalProperties"},
        "array": {"type", "items", "maxItems"},
        "string": {"type", "minLength", "maxLength", "pattern", "enum", "const"},
    }
    if kind not in supported or set(schema) - supported[kind]:
        raise InvalidFixture("Unsupported schema")
    if kind == "object":
        if (
            schema.get("additionalProperties") is not False
            or not isinstance(schema.get("properties"), dict)
            or not isinstance(schema.get("required"), list)
            or set(schema["required"]) - schema["properties"].keys()
        ):
            raise InvalidFixture("Object schema must be closed")
        for child in schema["properties"].values():
            _check_schema(child)
    elif kind == "array":
        if type(schema.get("maxItems")) is not int or schema["maxItems"] < 0:
            raise InvalidFixture("Array schema must be bounded")
        _check_schema(schema.get("items"))
    else:
        if "pattern" in schema:
            re.compile(schema["pattern"])


def _matches(value: Any, schema: dict | bool) -> bool:
    if schema is False:
        return False
    kind = schema["type"]
    if kind == "object":
        props = schema["properties"]
        return (
            type(value) is dict
            and set(schema["required"]) <= value.keys() <= props.keys()
            and all(_matches(v, props[k]) for k, v in value.items())
        )
    if kind == "array":
        return (
            type(value) is list
            and len(value) <= schema["maxItems"]
            and all(_matches(item, schema["items"]) for item in value)
        )
    if kind == "string":
        return (
            type(value) is str
            and len(value) >= schema.get("minLength", 0)
            and len(value) <= schema.get("maxLength", 65536)
            and bool(value.strip())
            and all(
                ord(c) >= 32 and not 127 <= ord(c) <= 159 and not 0xD800 <= ord(c) <= 0xDFFF for c in value
            )
            and ("pattern" not in schema or re.fullmatch(schema["pattern"], value) is not None)
            and ("enum" not in schema or value in schema["enum"])
            and ("const" not in schema or value == schema["const"])
        )
    return False


def load_registry() -> dict[str, dict]:
    records = json.loads(REGISTRY.read_text(encoding="utf-8"))
    if records.get("version") != "2026-12-28.fixture.1":
        raise InvalidFixture("Unrecognized registry version")
    services: dict[str, dict] = {}
    reviewed = set()
    for service in records["services"]:
        key = service["id"]
        if key in services or service.get("live_enabled") is not False:
            raise InvalidFixture("Unsafe registry")
        if service["review_status"] == "example_shape_testable":
            for field in ("request", "response", "negative_response"):
                if field in service:
                    _check_schema(service[field])
            if REVIEWED.get(key) != service.get("projection") or key not in REVIEWED:
                raise InvalidFixture("Unknown projection")
            reviewed.add(key)
            if "request" not in service or "response" not in service:
                raise InvalidFixture("Incomplete fixture")
        services[key] = service
    if len(services) != 22 or reviewed != REVIEWED.keys():
        raise InvalidFixture("Incomplete registry")
    return services


def evaluate_fixture(service_id: str, request: bytes, status: int, response: bytes) -> dict:
    """Evaluate synthetic example bytes; return only allowlisted data.

    No result constitutes an authenticated subject association, actual KRA
    response, compliance determination, or permission to send a request.
    """
    service = load_registry().get(service_id)
    if service is None or service["review_status"] != "example_shape_testable":
        return {"outcome": "contract_unreviewed", "synthetic": True}
    try:
        req = decode(request)
        if not _matches(req, service["request"]):
            raise InvalidFixture("Request schema mismatch")
    except InvalidFixture:
        return {"outcome": "invalid_request", "synthetic": True}
    try:
        if type(status) is not int or status != 200:
            raise InvalidFixture("Unknown HTTP outcome")
        body = decode(response)
        if "negative_response" in service and _matches(body, service["negative_response"]):
            return {"outcome": "documented_negative_example", "synthetic": True}
        if not _matches(body, service["response"]):
            raise InvalidFixture("Response schema mismatch")
        projection = service["projection"]
        if projection == "obligation-list":
            items = body["ObligationsList"]
            if len({item["obligationId"] for item in items}) != len(items):
                raise InvalidFixture("Duplicate obligation")
            result = {
                "obligations": [
                    {
                        "id": item["obligationId"],
                        "name": item["obligationName"],
                        "type": item["obligationType"],
                    }
                    for item in items
                ],
                "subject_echo_verified": False,
            }
        elif projection == "station":
            station = body["STATIONDATA"]
            if station["kraPin"] != req["kraPin"]:
                raise InvalidFixture("Subject mismatch")
            result = {"station_name": station["stationName"], "subject_echo_verified": True}
        elif projection == "excise-list":
            if body["PIN_Details"]["PINNo"] != req["PINNo"]:
                raise InvalidFixture("Subject mismatch")
            items = body["ExciseLicenceDetails"]
            if len({item["ExciseLicenceNo"] for item in items}) != len(items):
                raise InvalidFixture("Duplicate licence")
            # Avoid returning identifiers, names, free-text messages or asserting
            # a licence's validity/current status from this example alone.
            result = {
                "licence_records": [
                    {
                        "class_of_goods": item["ClassOfGoods"],
                        "issue_date": datetime.strptime(item["DateOfIssue"], "%d/%m/%Y").date().isoformat(),
                        "small_brewer": item["isSmallBrewer"] == "Y",
                    }
                    for item in items
                ],
                "subject_echo_verified": True,
            }
        else:
            raise InvalidFixture("Unsupported projection")
    except (InvalidFixture, ValueError):
        return {"outcome": "unrecognized_response", "synthetic": True}
    return {"outcome": "documented_positive_example", "synthetic": True, "data": result}
