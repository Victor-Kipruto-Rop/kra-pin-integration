#!/usr/bin/env python3
"""Validate checked-in upstream image references; not an application image scan."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "server/Dockerfile",
    *(
        f"languages/{name}/Dockerfile"
        for name in (
            "javascript",
            "typescript",
            "go",
            "java",
            "php",
            "ruby",
            "rust",
            "dotnet",
        )
    ),
}
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
REGISTRIES = {"registry-1.docker.io", "gcr.io", "mcr.microsoft.com"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate base inventory field")
        result[key] = value
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inventory(root):
    references = {}
    # A bare tag, build-arg override, external COPY source or unexpected stage
    # is not part of the reviewed base inventory.
    for name in FILES:
        stages = set()
        for line in (root / name).read_text().splitlines():
            if line.startswith("FROM "):
                parts = line.split()
                require(len(parts) in (2, 4), "Unsupported FROM syntax")
                ref = parts[1]
                require(
                    "@" in ref and DIGEST.fullmatch(ref.rsplit("@", 1)[1]),
                    "Unpinned FROM",
                )
                references.setdefault(ref, set()).add(name)
                if len(parts) == 4:
                    require(
                        parts[2] == "AS" and parts[3] not in stages, "Invalid stage"
                    )
                    stages.add(parts[3])
            elif line.startswith("COPY --from="):
                stage = line.split()[1].split("=", 1)[1]
                require(stage in stages, "Unreviewed external COPY source")
    return references


def validate(root, record):
    require(
        type(record) is dict
        and set(record) == {"schema_version", "verified_on", "scope", "bases"},
        "Invalid base inventory",
    )
    require(record["schema_version"] == 1, "Unsupported base inventory schema")
    observed = inventory(root)
    expected = {}
    for item in record["bases"]:
        ref = item["reference"]
        require(ref not in expected, "Duplicate base identity")
        require(item["registry"] in REGISTRIES, "Unreviewed registry")
        digest = item["digest"]
        require(
            DIGEST.fullmatch(digest) and ref.endswith("@" + digest),
            "Base digest mismatch",
        )
        files = item["files"]
        require(
            len(files) == len(set(files)) and set(files) <= FILES,
            "Invalid base file list",
        )
        amd64 = item["linux_amd64"]
        require(
            DIGEST.fullmatch(amd64["manifest_digest"])
            and DIGEST.fullmatch(amd64["config_digest"])
            and type(amd64["layer_count"]) is int
            and amd64["layer_count"] > 0
            and type(amd64["compressed_layer_bytes"]) is int
            and amd64["compressed_layer_bytes"] > 0,
            "Invalid amd64 descriptor",
        )
        matched = [
            v
            for v in item["platforms"]
            if v["os"] == "linux" and v["architecture"] == "amd64"
        ]
        require(
            len(matched) == 1 and matched[0]["digest"] == amd64["manifest_digest"],
            "amd64 manifest missing or mismatched",
        )
        expected[ref] = set(files)
    require(expected == observed, "Dockerfile references and base inventory differ")
    require(set().union(*observed.values()) == FILES, "Missing runtime base")
    return len(expected)


def main():
    try:
        record = json.loads(
            (ROOT / "ops/container-base-lock.json").read_text(),
            object_pairs_hook=unique,
        )
        count = validate(ROOT, record)
    except (OSError, TypeError, ValueError, KeyError):
        raise SystemExit(
            "Base identity validation failed; inspect the reviewed inventory."
        ) from None
    print(
        f"{count} immutable upstream base identities cover nine Dockerfiles; final builds/scans not established."
    )


if __name__ == "__main__":
    main()
