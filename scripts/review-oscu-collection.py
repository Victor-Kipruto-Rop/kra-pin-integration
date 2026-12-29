#!/usr/bin/env python3
"""Extract *field-shape evidence only* from the official public Postman file.

Do not store original values, scripts, credential material or raw bodies.
Comment removal understands quoted strings; never repair names or infer schemas.
This tool is offline; output cannot authorize any API call.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "contracts/etims-oscu-direct.endpoints.json"
EXPECTED_SHA = "2b8cddeab5529a85d90846d8537000ef49f5fdf6b808774a81eb14c8923f1626"
COMMENT = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\r\n]*')


def pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON member")
        obj[key] = value
    return obj


def parse(raw):
    return json.loads(
        raw,
        object_pairs_hook=pairs,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-JSON number")),
    )


def walk(items):
    for item in items:
        if "item" in item:
            yield from walk(item["item"])
        else:
            yield item


def fixture(value):
    # All leaves are replaced, even placeholders and non-sensitive constants.
    if isinstance(value, dict):
        return {key: fixture(child) for key, child in value.items()}
    if isinstance(value, list):
        return [fixture(child) for child in value]
    if isinstance(value, str):
        return "fixture-value"
    if value is None:
        return None
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 1
    if isinstance(value, float):
        return 1.25
    raise ValueError("unsupported example value")


def review(blob):
    if hashlib.sha256(blob).hexdigest() != EXPECTED_SHA:
        raise ValueError(
            "Collection revision changed; review manually before repinning"
        )
    original = parse(blob)
    canonical = parse(CANONICAL.read_bytes())
    variables = {row["key"]: row.get("value") for row in original["variable"]}
    if variables.get("url") != canonical["base_url"]:
        raise ValueError("Unexpected base URL")
    ops = {row["path"]: row for row in canonical["operations"]}
    rows = []
    token_seen = False
    for item in walk(original["item"]):
        request = item["request"]
        url = request["url"]
        path = "/" + "/".join(url["path"])
        if request["method"] == "GET":
            if (
                token_seen
                or path != "/v1/token/generate"
                or request["auth"]["type"] != "basic"
            ):
                raise ValueError("Unexpected token request")
            if url["host"] != ["sbx", "kra", "go", "ke"] or url["query"] != [
                {"key": "grant_type", "value": "client_credentials"}
            ]:
                raise ValueError("Unexpected token URL/query")
            token_seen = True
            continue
        row = ops.pop(path)
        headers = [h for h in request["header"] if not h.get("disabled")]
        if (
            request["method"] != row["method"]
            or url["host"] != ["{{url}}"]
            or request["auth"]["type"] != "bearer"
            or set(h["key"] for h in headers) != set(row["headers"])
            or len(headers) != len(row["headers"])
        ):
            raise ValueError(f"Method/auth/context mismatch for {row['id']}")
        raw = request["body"]["raw"]
        try:
            parsed = parse(raw)
            raw_valid = True
        except ValueError:
            parsed = parse(
                COMMENT.sub(
                    lambda match: "" if match[0].startswith("//") else match[0], raw
                )
            )
            raw_valid = False
        if not isinstance(parsed, dict):
            raise ValueError("Expected example object")
        rows.append(
            {
                "id": row["id"],
                "method": row["method"],
                "path": path,
                "headers": row["headers"],
                "mutates": row["mutates"],
                "raw_json_valid": raw_valid,
                "non_variable_headers": sorted(
                    h["key"]
                    for h in headers
                    if h.get("value") != "{{" + h["key"] + "}}"
                ),
                "response_examples": len(item.get("response", [])),
                "payload": fixture(parsed),
            }
        )
    if ops or not token_seen:
        raise ValueError("Missing collection operation/token")
    return {
        "version": 1,
        "scope": "offline-example-shape-only",
        "source": "https://developer.go.ke/apis/KRA-ETIMS-SBX",
        "source_sha256": EXPECTED_SHA,
        "base_url": canonical["base_url"],
        "operations": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(review(args.collection.read_bytes()), indent=2, ensure_ascii=True)
        + "\n"
    )


if __name__ == "__main__":
    main()
