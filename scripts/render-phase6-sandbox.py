#!/usr/bin/env python3
"""Render isolated, non-live mock staging configuration; never launch containers.

The output uses only pre-built local image tags and never pulls or builds.
All credentials are newly created synthetic per-instance keys. The separate
production record is non-executable and remains denied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIMES = {
    "python": ("appuser", "256m"),
    "go": ("65532:65532", "128m"),
    "java": ("10001:10001", "384m"),
    "javascript": ("node", "256m"),
    "typescript": ("node", "256m"),
    "php": ("www-data", "128m"),
    "ruby": ("10001:10001", "256m"),
    "rust": ("65534:65534", "128m"),
    "dotnet": ("1654:1654", "512m"),
}
INSTANCE = re.compile("[a-z][a-z0-9-]{2,23}")
SHA = re.compile("[0-9a-f]{40}")
SCOPES = ["pin-checker-by-pin", "pin-checker-by-id"]
PUBLIC_FIELDS = {
    "KRA_ENVIRONMENT": "sandbox",
    "KRA_MOCK": "true",
    "REQUIRE_CONSENT": "true",
    "RATE_LIMIT_PER_MINUTE": "30",
    "INCLUDE_RAW_RESPONSE": "false",
    "ALLOW_UNAUTHENTICATED": "false",
    "KRA_TIMEOUT_SECONDS": "15",
    "KRA_PIN_CONSUMER_KEY": "",
    "KRA_PIN_CONSUMER_SECRET": "",
    "KRA_PIN_BY_ID_CONSUMER_KEY": "",
    "KRA_PIN_BY_ID_CONSUMER_SECRET": "",
    "ETIMS_OSCU_ENABLED": "false",
    "ETIMS_OSCU_CONSUMER_KEY": "",
    "ETIMS_OSCU_CONSUMER_SECRET": "",
    "ETIMS_OSCU_APP_ID": "",
    "KRA_SERVICE_PATHS_JSON": "{}",
    "KRA_SERVICE_METHODS_JSON": "{}",
    "CORS_ORIGINS": "",
    "PORT": "8000",
}


def secure_write(path: Path, content: str):
    # Never overwrite, follow symlinks, or create a world-readable artifact,
    # even when the invoking process has a permissive umask.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(content)


def render(
    output: Path, instance: str, revision: str, base_port: int, names: list[str]
):
    if not INSTANCE.fullmatch(instance) or not SHA.fullmatch(revision):
        raise ValueError(
            "invalid fixture instance or reviewed 40-hex candidate revision"
        )
    if not names or len(names) != len(set(names)) or not set(names) <= set(RUNTIMES):
        raise ValueError("select one or more distinct known runtimes")
    if not 20_000 <= base_port <= 59_991 or base_port + len(names) - 1 > 59_999:
        raise ValueError("use a reserved local rehearsal port range 20000-59999")
    if output.exists() or output.is_symlink():
        raise ValueError("new dedicated output directory required")
    # Refuse output in the source repository: generated credentials are never
    # checked in, and separate bundles cannot implicitly share secrets.
    parent = output.parent.resolve(strict=True)
    if parent == ROOT or ROOT in parent.parents:
        raise ValueError("render output outside the source checkout")
    output = parent / output.name
    output.mkdir(mode=0o700)
    os.chmod(output, 0o700)
    project = "kra-rehearsal-" + instance
    compose = {
        "name": project,
        "services": {},
        "networks": {"isolated": {"internal": True}},
    }
    records = {}
    for offset, runtime in enumerate(names):
        user, mem = RUNTIMES[runtime]
        key = "fixture-local-" + secrets.token_hex(32)
        scopes = json.dumps(
            {hashlib.sha256(key.encode()).hexdigest(): SCOPES}, separators=(",", ":")
        )
        # .env format is deterministic, values generated here are restricted to
        # safe alphabet/JSON; no interpolation, user values, or provider secret.
        fields = {
            **PUBLIC_FIELDS,
            "PROXY_API_KEYS": key,
            "PROXY_API_KEY_SCOPES_JSON": scopes,
        }
        secure_write(
            output / f"{runtime}.env", "".join(f"{k}={v}\n" for k, v in fields.items())
        )
        port = base_port + offset
        tag = f"kra-rehearsal-{runtime}:{revision}"
        compose["services"][runtime] = {
            "image": tag,
            "pull_policy": "never",
            "user": user,
            "read_only": True,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "env_file": [f"./{runtime}.env"],
            "ports": [f"127.0.0.1:{port}:8000"],
            "networks": ["isolated"],
            "tmpfs": ["/tmp:rw,nosuid,nodev,size=64m"],
            "mem_limit": mem,
            "cpus": 0.75,
            "pids_limit": 160,
            "restart": "no",
            # Staging fixtures are synthetic-only. Do not export the framework's
            # uncontrolled access logs (which could contain paths or inputs).
            # External fixed-schema health telemetry is separate.
            "logging": {"driver": "none"},
            "labels": {"kra.mode": "synthetic-rehearsal", "kra.candidate": revision},
        }
        records[runtime] = {
            "image_tag": tag,
            "host_port": port,
            "image_id": None,
            "scan_evidence": None,
        }
    meta = {
        "schema_version": 1,
        "mode": "local-mock-rehearsal",
        "candidate": revision,
        "project": project,
        "provider_calls_allowed": False,
        "deploy_allowed": False,
        "runtime_images": records,
    }
    secure_write(output / "compose.mock.json", json.dumps(compose, indent=2) + "\n")
    secure_write(output / "rehearsal.json", json.dumps(meta, indent=2) + "\n")
    secure_write(
        output / "health-ports.json",
        json.dumps({n: r["host_port"] for n, r in records.items()}, indent=2) + "\n",
    )
    # No automatic image verification or Docker invocation is performed.
    return output


def verify(output: Path):
    """Prove the static security configuration; not a Docker runtime assertion."""
    if (
        output.is_symlink()
        or not output.is_dir()
        or stat.S_IMODE(output.stat().st_mode) != 0o700
        or output.stat().st_uid != os.getuid()
    ):
        raise ValueError("private rehearsal directory required")

    def local(name):
        p = output / name
        if (
            p.is_symlink()
            or not p.is_file()
            or stat.S_IMODE(p.stat().st_mode) != 0o600
            or p.stat().st_uid != os.getuid()
        ):
            raise ValueError("invalid private rehearsal file")
        if p.stat().st_size > 65_536:
            raise ValueError("oversized rehearsal file")
        return p.read_text(encoding="utf-8")

    def unique(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate rehearsal member")
            result[k] = v
        return result

    parse = lambda text: json.loads(text, object_pairs_hook=unique)
    c = parse(local("compose.mock.json"))
    m = parse(local("rehearsal.json"))
    ports = parse(local("health-ports.json"))
    if set(m) != {
        "schema_version",
        "mode",
        "candidate",
        "project",
        "provider_calls_allowed",
        "deploy_allowed",
        "runtime_images",
    }:
        raise ValueError("unexpected rehearsal metadata")
    if (
        m["schema_version"] != 1
        or m["mode"] != "local-mock-rehearsal"
        or m["provider_calls_allowed"] is not False
        or m["deploy_allowed"] is not False
        or not isinstance(m["candidate"], str)
        or not SHA.fullmatch(m["candidate"])
        or not isinstance(m["project"], str)
        or not m["project"].startswith("kra-rehearsal-")
        or not INSTANCE.fullmatch(m["project"].removeprefix("kra-rehearsal-"))
    ):
        raise ValueError("rehearsal gate must remain closed")
    if (
        set(c) != {"name", "services", "networks"}
        or c["name"] != m["project"]
        or c["networks"] != {"isolated": {"internal": True}}
    ):
        raise ValueError("project/network isolation changed")
    names = set(c["services"])
    if (
        not names
        or not names <= set(RUNTIMES)
        or names != set(ports)
        or names != set(m["runtime_images"])
    ):
        raise ValueError("runtime scope changed")
    if len(set(ports.values())) != len(names) or any(
        type(p) is not int or not 20000 <= p <= 59999 for p in ports.values()
    ):
        raise ValueError("port isolation changed")
    keys = set()
    for n, service in c["services"].items():
        user, mem = RUNTIMES[n]
        record = m["runtime_images"][n]
        tag = f"kra-rehearsal-{n}:{m['candidate']}"
        if record != {
            "image_tag": tag,
            "host_port": ports[n],
            "image_id": None,
            "scan_evidence": None,
        }:
            raise ValueError("unverified image metadata changed")
        expected = {
            "image": tag,
            "pull_policy": "never",
            "user": user,
            "read_only": True,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "env_file": [f"./{n}.env"],
            "ports": [f"127.0.0.1:{ports[n]}:8000"],
            "networks": ["isolated"],
            "tmpfs": ["/tmp:rw,nosuid,nodev,size=64m"],
            "mem_limit": mem,
            "cpus": 0.75,
            "pids_limit": 160,
            "restart": "no",
            "logging": {"driver": "none"},
            "labels": {
                "kra.mode": "synthetic-rehearsal",
                "kra.candidate": m["candidate"],
            },
        }
        if service != expected:
            raise ValueError("unsafe rehearsal service override")
        lines = local(f"{n}.env").splitlines()
        pairs = [line.split("=", 1) for line in lines]
        if any(len(pair) != 2 for pair in pairs):
            raise ValueError("invalid fixture env format")
        fields = unique(pairs)
        key = fields.pop("PROXY_API_KEYS", None)
        scope = fields.pop("PROXY_API_KEY_SCOPES_JSON", None)
        if (
            fields != PUBLIC_FIELDS
            or not isinstance(key, str)
            or not re.fullmatch("fixture-local-[a-f0-9]{64}", key)
            or key in keys
            or scope is None
            or parse(scope) != {hashlib.sha256(key.encode()).hexdigest(): SCOPES}
        ):
            raise ValueError("unsafe or duplicate fixture key/configuration")
        keys.add(key)
    if {p.name for p in output.iterdir()} != {
        "compose.mock.json",
        "rehearsal.json",
        "health-ports.json",
        *(f"{n}.env" for n in names),
    }:
        raise ValueError("unexpected files in rehearsal bundle")
    return len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("render")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--instance", required=True)
    create.add_argument("--candidate", required=True)
    create.add_argument("--base-port", type=int, required=True)
    create.add_argument("--runtime", action="append", choices=RUNTIMES)
    validate = sub.add_parser("verify")
    validate.add_argument("--output", type=Path, required=True)
    sub.add_parser("require-production")
    args = parser.parse_args()
    if args.action == "require-production":
        parser.exit(
            1,
            "BLOCKED: KRA production, security, and deployment approval are unverified. No executable production configuration generated.\n",
        )
    try:
        if args.action == "render":
            directory = render(
                args.output,
                args.instance,
                args.candidate,
                args.base_port,
                args.runtime or list(RUNTIMES),
            )
        else:
            directory = args.output
        n = verify(directory)
        print(
            f"Validated {n} static mock service(s); private local-only bundle. Image build, scan and deployment are NOT verified."
        )
    except (OSError, ValueError, KeyError, TypeError):
        # Never echo values or path content which may contain credentials.
        parser.exit(1, "Rehearsal configuration rejected. No launch performed.\n")


if __name__ == "__main__":
    main()
