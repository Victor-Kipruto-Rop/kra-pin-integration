#!/usr/bin/env python3
"""Local-only verification of PR #24 at the reviewed December 28 source tree."""

import argparse
import collections
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess as sp
import sys
import tarfile
import tempfile
from pathlib import Path

HEAD = "7bd3b619eb1922a2bddb1868072263656f1d3b6a"
TREE = "8b849a6d722ae7586ce59761579f0509d97e1943"
BASE = "907dda273cf0fd2012704f0f4f07d6e2c794898b"
PLATFORM = "linux/amd64"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
TOOLS = {
    "trivy": (
        "aquasecurity/trivy",
        "0.77.0",
        "trivy_0.77.0_Linux-64bit.tar.gz",
        "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6",
    ),
    "gitleaks": (
        "gitleaks/gitleaks",
        "8.30.1",
        "gitleaks_8.30.1_linux_x64.tar.gz",
        "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    ),
}
TIME = dt.UTC
ERRORS = (
    ValueError,
    KeyError,
    TypeError,
    OSError,
    RuntimeError,
    sp.SubprocessError,
    tarfile.TarError,
)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def now():
    return dt.datetime.now(TIME).isoformat()


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    part = path.with_suffix(".tmp")
    part.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    part.replace(path)


def run(
    *argv, cwd=None, stdin=None, timeout=120, output=sp.PIPE, allow=(0,), extra=None
):
    # Never print arguments, environment, container logs or scanner output on error.
    try:
        p = sp.run(
            argv,
            cwd=cwd,
            env={**os.environ, **(extra or {})},
            input=stdin,
            stdout=output,
            stderr=sp.PIPE,
            timeout=timeout,
            check=False,
        )
    except sp.TimeoutExpired:
        raise RuntimeError(f"{Path(argv[0]).name} timed out after {timeout}s") from None
    if p.returncode not in allow:
        raise RuntimeError(f"{Path(argv[0]).name} exited {p.returncode}")
    return p


def out(*args, **kwargs):
    return run(*args, **kwargs).stdout.decode().strip()


def snapshot(root):
    require(
        out("git", "rev-parse", "HEAD") == HEAD
        and out("git", "rev-parse", "HEAD^{tree}") == TREE,
        f"Check out PR #24 at {HEAD}",
    )
    require(
        run("git", "diff", "--quiet", "HEAD", "--", allow=(0, 1)).returncode == 0,
        "Tracked changes detected. Use a clean, detached checkout.",
    )
    # Never send untracked/ignored local files or the checkout's .git to the builder.
    source = run("git", "archive", "--format=tar", HEAD).stdout
    run("tar", "-xf", "-", "-C", root, stdin=source)
    for script in ("validate-container-bases.py", "validate-phase7-release.py"):
        print(out(sys.executable, "-I", root / "scripts" / script), flush=True)
    denial = run(
        sys.executable,
        "-I",
        root / "scripts/validate-phase7-release.py",
        "--require-release",
        allow=(1,),
    )
    require(
        b"BLOCKED: mandatory release approval" in denial.stderr,
        "Release denial changed",
    )


def plan(root):
    workflow = (root / ".github/workflows/security-images.yml").read_text()
    for _, _, archive, checksum in TOOLS.values():
        require(checksum in workflow and archive in workflow, "Scanner pin drift")
    rows = re.findall(
        r"- \{name: (\w+), context: ([\w/]+)(?:, builder: (\w+))?\}", workflow
    )
    require(
        len(rows) == 9
        and {n: b for n, _, b in rows if b}
        == {
            "go": "build",
            "java": "build",
            "typescript": "build",
            "dotnet": "build",
            "rust": "builder",
        },
        "Unexpected CI matrix",
    )
    ev = root / "docs/evidence"
    bases = {
        b["reference"]: b["linux_amd64"]
        for b in read(root / "ops/container-base-lock.json")["bases"]
    }
    upstream = read(ev / "phase1-upstream-os.json")["bases"]
    selected = [b for b in upstream if b["selected_for_candidate"]]
    require(
        len(upstream) == 14
        and len(selected) == len(bases) == 11
        and {(r.split("@")[1], b["manifest_digest"]) for r, b in bases.items()}
        == {(b["index_digest"], b["linux_amd64_manifest_digest"]) for b in selected},
        "Upstream evidence mismatch",
    )
    alpine = read(ev / "phase1-alpine-package-index.json")["packages"]
    ubuntu = read(ev / "phase1-ubuntu-package-index.json")["comparison"]
    targets = {}
    for name, context, builder in rows:
        path = root / context / "Dockerfile"
        stages = re.split("^FROM ", path.read_text(), flags=re.MULTILINE)[1:]
        require(len(stages) == 1 + bool(builder), "Unexpected stage count")
        for i, stage in enumerate(stages):
            kind = "final" if i == len(stages) - 1 else "builder"
            target = builder if kind == "builder" else ""
            ref = stage.split()[0]
            require(
                stage.splitlines()[0] == ref + (" AS " + target if target else ""),
                "Stage changed",
            )
            packages, manager = {}, None
            if "alpine" in ref:
                manager = "apk"
                packages = {
                    p["package"]: p["minimum"]
                    for p in alpine
                    if name == "python" or p["package"] != "sqlite-libs"
                }
                require(
                    all(f"'{k}>={v}'" in stage for k, v in packages.items()),
                    "APK floor drift",
                )
            elif name == "java":
                manager = "dpkg"
                series = "noble" if target else "resolute"
                packages = {
                    p["package"]: p["minimum"] for p in ubuntu if p["series"] == series
                }
                require(
                    all(f"'{k}={v}'" in stage for k, v in packages.items()),
                    "Ubuntu floor drift",
                )
            targets[name + "-" + kind] = {
                "name": name,
                "context": context,
                "kind": kind,
                "target": target,
                "dockerfile_sha256": sha(path),
                "base_reference": ref,
                "locked_base": bases[ref],
                "manager": manager,
                "floors": packages,
            }
    require(
        len(targets) == 14 and sum(len(t["floors"]) for t in targets.values()) == 41,
        "Incomplete target or floor coverage",
    )
    return targets


def install(folder):
    folder.mkdir(exist_ok=True)
    for tool, (repo, version, archive, digest) in TOOLS.items():
        path = folder / archive
        if not path.exists():
            url = f"https://github.com/{repo}/releases/download/v{version}/{archive}"
            tmp = folder / (archive + ".part")
            run(
                "curl",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "-fsSL",
                "--retry",
                "3",
                "--output",
                tmp,
                url,
                timeout=900,
            )
            require(sha(tmp) == digest, "Download failed SHA-256 check")
            tmp.replace(path)
        require(sha(path) == digest, f"Remove corrupt archive {path}")
        with tarfile.open(path) as tar:
            member = tar.getmember(tool)
            require(member.isfile(), "Invalid tool archive")
            tmp = folder / (tool + ".new")
            with tmp.open("wb") as dest:
                shutil.copyfileobj(tar.extractfile(member), dest)
            tmp.chmod(0o700)
            tmp.replace(folder / tool)
        require(version in out(folder / tool, "--version"), "Unexpected tool version")


def fresh(meta):
    updated, expires = (
        dt.datetime.fromisoformat(meta[k]) for k in ("UpdatedAt", "NextUpdate")
    )
    require(
        updated <= dt.datetime.now(TIME) < expires, "Database stale or clock invalid"
    )


def prepare(root, state):
    install(state / "bin")
    run(
        state / "bin/gitleaks",
        "dir",
        "--redact",
        "--no-banner",
        "--exit-code",
        "1",
        root,
        timeout=600,
    )
    print("Pinned tools verified. Gitleaks passed on git archive.", flush=True)
    db = {}
    for name in ("db", "java-db"):
        print("Refreshing Trivy " + name, flush=True)
        run(
            *trivy(state),
            "--download-" + name + "-only",
            timeout=1900,
            output=sp.DEVNULL,
        )
        meta = read(state / "db" / name / "metadata.json")
        fresh(meta)
        db[name] = meta
    result = {
        "trivy": TOOLS["trivy"][1],
        "archives": {k: v[-1] for k, v in TOOLS.items()},
        "databases": db,
        "verifier_sha256": sha(Path(__file__)),
        "source_gitleaks": "pass",
    }
    write(state / "tools.json", result)
    return result


def trivy(state):
    return (
        state / "bin/trivy",
        "image",
        "--cache-dir",
        state / "db",
        "--timeout",
        "30m",
        "--quiet",
        "--disable-telemetry",
        "--skip-version-check",
        "--config",
        "",
    )


def docker_setup(state):
    # Empty per-run client config. Do not select a remote daemon, cloud builder or proxy.
    config = state / "client"
    config.mkdir(exist_ok=True)
    os.environ["DOCKER_CONFIG"] = str(config)
    os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    require(
        shutil.which("docker"), "Docker CLI missing. Install Docker Engine and Buildx."
    )
    require(Path("/var/run/docker.sock").is_socket(), "Local Docker socket missing")
    version = out(
        "docker",
        "version",
        "--format",
        "{{.Server.Os}}/{{.Server.Arch}} {{.Server.Version}}",
    )
    require(version.startswith(PLATFORM + " "), "Expected local linux/amd64 engine")
    bx = out("docker", "buildx", "version")
    config_path = state / "buildkitd.toml"
    config_path.write_text("[worker.oci]\n  max-parallelism = 1\n")
    builder = "kra24-" + hashlib.sha256(str(state).encode()).hexdigest()[:12]
    if run("docker", "buildx", "inspect", builder, allow=(0, 1)).returncode:
        run(
            "docker",
            "buildx",
            "create",
            "--name",
            builder,
            "--driver",
            "docker-container",
            "--driver-opt",
            "memory=5g,cpu-period=100000,cpu-quota=200000",
            "--buildkitd-config",
            config_path,
            "unix:///var/run/docker.sock",
        )
    info = out("docker", "buildx", "inspect", "--bootstrap", builder, timeout=600)
    require(
        re.search(r"^[ \t]*Driver:\s+docker-container\s*$", info, re.MULTILINE)
        and re.findall(r"^[ \t]*Endpoint:\s+(\S+)", info, re.MULTILINE)
        == ["unix:///var/run/docker.sock"],
        "Builder must use only the local Docker socket",
    )
    write(
        state / "engine.json",
        {"docker": version, "buildx": bx, "builder": builder, "details": info},
    )
    return builder


def inspect(tag):
    fields = out(
        "docker",
        "image",
        "inspect",
        "--format",
        "{{.Id}} {{.Os}}/{{.Architecture}}",
        tag,
    ).split()
    require(
        len(fields) == 2 and DIGEST.fullmatch(fields[0]) and fields[1] == PLATFORM,
        "Invalid local image ID or platform",
    )
    return fields[0]


def identity(root, folder, builder, key, spec, rebuild):
    tag = f"kra-{key}:{HEAD}"
    expected = dict(
        **spec,
        checked_out_commit=HEAD,
        pr_head_commit=HEAD,
        pr_base_commit=BASE,
        tree=TREE,
        platform=PLATFORM,
        registry_digest=None,
        local_tag=tag,
    )
    path = folder / "identity.json"
    if path.exists() and not rebuild:
        try:
            cached = read(path)
            if (
                all(cached[k] == v for k, v in expected.items())
                and inspect(tag) == cached["local_image_id"]
            ):
                return cached
        except ERRORS:
            pass
    path.unlink(missing_ok=True)
    cmd = [
        "docker",
        "buildx",
        "build",
        "--builder",
        builder,
        "--load",
        "--pull",
        "--platform",
        PLATFORM,
        "--progress",
        "plain",
        "--tag",
        tag,
    ]
    if spec["target"]:
        cmd.extend(["--target", spec["target"]])
    if rebuild:
        cmd.append("--no-cache")
    cmd.append(root / spec["context"])
    with (folder / "build.log").open("wb") as stream:
        rc = sp.run(
            cmd, stdout=stream, stderr=sp.STDOUT, timeout=5400, check=False
        ).returncode
    require(rc == 0, "Build failed, see private build.log")
    record = dict(**expected, local_image_id=inspect(tag), built_at=now())
    write(path, record)
    return record


def report_summary(report, iid):
    require(
        report["Metadata"]["ImageID"] == iid and report["Results"],
        "Trivy image mismatch or empty report",
    )
    os_pkgs = {}
    counts = collections.Counter()
    for result in report["Results"]:
        require(not result.get("Secrets"), "Unexpected secrets in inventory")
        if result.get("Class") == "os-pkgs":
            for pkg in result.get("Packages", []):
                # Trivy splits Debian epochs and revisions, unlike dpkg-query.
                epoch = str(pkg["Epoch"]) + ":" if pkg.get("Epoch") else ""
                release = "-" + pkg["Release"] if pkg.get("Release") else ""
                os_pkgs[pkg["Name"]] = epoch + pkg["Version"] + release
        for v in result.get("Vulnerabilities", []):
            level = v["Severity"]
            require(
                level in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"),
                "Invalid severity",
            )
            counts[level] += 1
    require(os_pkgs, "No OS package inventory")
    return os_pkgs, dict(counts)


def validate_bom(bom, iid):
    props = bom["metadata"]["component"]["properties"]
    require(
        bom["bomFormat"] == "CycloneDX"
        and bom["components"]
        and [p["value"] for p in props if p["name"] == "aquasecurity:trivy:ImageID"]
        == [iid],
        "Empty or mismatched CycloneDX inventory",
    )


def scan(state, folder, record):
    iid = record["local_image_id"]
    tag = record["local_tag"]
    require(inspect(tag) == iid, "Tag drift before scan")
    common = (
        *trivy(state),
        "--image-src",
        "docker",
        "--platform",
        PLATFORM,
        "--parallel",
        "2",
        "--ignorefile",
        "",
        "--skip-db-update",
        "--skip-java-db-update",
        "--pkg-types",
        "os,library",
        "--format",
        "json",
    )
    report = folder / "vulnerabilities.json"
    run(
        *common,
        "--scanners",
        "vuln",
        "--list-all-pkgs",
        "--exit-code",
        "0",
        "--output",
        report,
        tag,
        timeout=1900,
    )
    pkgs, counts = report_summary(read(report), iid)
    bom = folder / "sbom.cdx.json"
    run(
        state / "bin/trivy",
        "convert",
        "--format",
        "cyclonedx",
        "--output",
        bom,
        report,
        timeout=600,
    )
    validate_bom(read(bom), iid)
    require(inspect(tag) == iid, "Tag drift before gate")
    # A distinct exit code separates policy failures from scanner errors.
    # This second JSON response may include secret material. Never write or print it.
    gate = run(
        *common,
        "--scanners",
        "vuln,secret",
        "--severity",
        "HIGH,CRITICAL",
        "--exit-code",
        "42",
        tag,
        allow=(0, 42),
        timeout=1900,
    )
    data = json.loads(gate.stdout)
    require(
        data["Metadata"]["ImageID"] == iid
        and inspect(tag) == iid
        and data.get("Results"),
        "Gate image mismatch or empty results",
    )
    findings = sum(len(row.get("Secrets", [])) for row in data.get("Results", []))
    passed = not (
        gate.returncode
        or findings
        or counts.get("HIGH")
        or counts.get("CRITICAL")
        or any(r.get("Vulnerabilities") for r in data["Results"])
    )
    summary = {
        "vulnerabilities": counts,
        "high_critical_secrets": findings,
        "gate_passed": passed,
        "gate_exit": gate.returncode,
        "os_packages": len(pkgs),
    }
    write(folder / "gate.json", summary)
    return pkgs, summary


CHECK_FLOOR = r"""
set -eu
if [ "$1" = apk ]; then
    apk info -e "$2" >/dev/null
    actual=$(awk -v name="$2" '/^P:/{found=(substr($0,3)==name)} /^V:/ && found{print substr($0,3);exit}' /lib/apk/db/installed)
    test -n "$actual"
    case "$(apk version -t "$actual" "$3")" in
        '>'|'=') verdict=pass ;;
        '<') verdict=fail ;;
        *) exit 2 ;;
    esac
else
    test "$(dpkg-query -W -f='${db:Status-Status}' "$2")" = installed
    actual=$(dpkg-query -W -f='${Version}' "$2")
    if dpkg --compare-versions "$actual" ge "$3"; then verdict=pass; else verdict=fail; fi
fi
printf '%s %s\n' "$actual" "$verdict"
"""
LIMITS = (
    "--pull",
    "never",
    "--platform",
    PLATFORM,
    "--cpus",
    "1",
    "--memory",
    "1g",
    "--pids-limit",
    "192",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
    "--ulimit",
    "core=0:0",
)


def floors(folder, record, packages):
    rows = []
    for name, minimum in record["floors"].items():
        actual, verdict = out(
            "docker",
            "run",
            "--rm",
            *LIMITS,
            "--network",
            "none",
            "--read-only",
            "--user",
            "0:0",
            "--entrypoint",
            "/bin/sh",
            record["local_image_id"],
            "-c",
            CHECK_FLOOR,
            "check",
            record["manager"],
            name,
            minimum,
        ).split()
        rows.append(
            {
                "package": name,
                "minimum": minimum,
                "installed": actual,
                "trivy": packages.get(name),
                "passed": verdict == "pass" and packages.get(name) == actual,
            }
        )
        write(folder / "patches.json", rows)
    if not rows:
        write(
            folder / "patches.json",
            {"applicable": False, "reason": "No PR floor for this stage"},
        )
    require(
        all(r["passed"] for r in rows), "Installed floor or scanner package mismatch"
    )


# Run the unchanged repository contract within the isolated service's loopback namespace.
PROBE = r"""
import http.client, json, os, runpy, sys, tempfile, time
from pathlib import Path
end=time.monotonic()+45
while True:
    conn=http.client.HTTPConnection('127.0.0.1',8000,timeout=2)
    try:
        conn.request('GET','/health')
        response=conn.getresponse()
        payload=json.loads(response.read(16385))
        break
    except OSError:
        if time.monotonic()>=end:
            raise SystemExit(1)
        time.sleep(0.25)
    finally:
        conn.close()
if denial:
    if response.status!=503 or payload.get('error',{}).get('code')!='configuration_unavailable':
        raise SystemExit(1)
    print('http_configuration_rejected')
else:
    if response.status!=200 or payload.get('mock') is not True or payload.get('environment')!='sandbox':
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        (root/'contracts').mkdir()
        (root/'scripts').mkdir()
        (root/'contracts/kra-services.json').write_text(catalog)
        script=root/'scripts/contract-smoke.py'
        script.write_text(contract)
        sys.argv=[str(script),'--base','http://127.0.0.1:8000']+(['--legacy'] if legacy else [])
        runpy.run_path(str(script),run_name='__main__')
"""


def client_code(root, legacy, denial):
    files = {
        "catalog": (root / "contracts/kra-services.json").read_text(),
        "contract": (root / "scripts/contract-smoke.py").read_text(),
        "legacy": legacy,
        "denial": denial,
    }
    return ("".join(f"{k}={v!r}\n" for k, v in files.items()) + PROBE).encode()


def mock_env(root, environment, mock):
    keys = [secrets.token_hex(32) for _ in range(4)]
    services = [s["id"] for s in read(root / "contracts/kra-services.json")["services"]]
    require(len(set(services)) == 22, "Service inventory changed")
    scopes = {hashlib.sha256(k.encode()).hexdigest(): services for k in keys}
    return {
        "KRA_ENVIRONMENT": environment,
        "KRA_MOCK": mock,
        "PORT": "8000",
        "PROXY_API_KEYS": ",".join(keys),
        "PROXY_API_KEY_SCOPES_JSON": json.dumps(scopes),
        "REQUIRE_CONSENT": "true",
        "ALLOW_UNAUTHENTICATED": "false",
        "KRA_PIN_CONSUMER_KEY": "",
        "KRA_PIN_CONSUMER_SECRET": "",
        "ETIMS_OSCU_ENABLED": "false",
        "KRA_SERVICE_PATHS_JSON": "{}",
        "KRA_SERVICE_METHODS_JSON": "{}",
        "RATE_LIMIT_PER_MINUTE": "30",
        "INCLUDE_RAW_RESPONSE": "false",
    }


def probe_image(spec):
    ref = spec["base_reference"]
    iid = spec["locked_base"]["config_digest"]
    try:
        require(inspect(iid) == iid, "Probe identity mismatch")
    except ERRORS:
        run("docker", "pull", "--platform", PLATFORM, ref, timeout=900)
        require(inspect(iid) == iid, "Pinned Python probe missing")
    return iid


def denied(code, log):
    markers = (
        b"production is gated",
        b"production disabled pending",
        b"production is disabled pending",
        b"only sandbox mode is available",
        b"only sandbox is supported",
        b"only offline sandbox mock mode",
    )
    require(
        code.isdecimal() and int(code) > 0 and any(s in log.lower() for s in markers),
        "Unverified production refusal",
    )
    return "startup_rejected"


def smoke(root, folder, record, helper):
    checks = []
    for environment, mock in [
        ("sandbox", "true"),
        ("production", "true"),
        ("production", "false"),
    ]:
        env = mock_env(root, environment, mock)
        name = "kra24-test-" + secrets.token_hex(12)
        production = environment == "production"
        flags = [part for k in env for part in ("--env", k)]
        legacy = record["name"] != "go"
        try:
            cid = out(
                "docker",
                "run",
                "-d",
                "--name",
                name,
                *LIMITS,
                "--network",
                "none",
                "--log-driver",
                "local",
                "--log-opt",
                "max-size=1m",
                *flags,
                record["local_image_id"],
                extra=env,
            )
            require(re.fullmatch("[0-9a-f]{64}", cid), "Missing test container ID")
            if production and record["name"] != "php":
                code = out("docker", "wait", cid, timeout=50)
                log = run("docker", "logs", "--tail", "100", cid)
                result = denied(code, log.stdout + log.stderr)
            else:
                result = out(
                    "docker",
                    "run",
                    "--rm",
                    "-i",
                    *LIMITS,
                    "--network",
                    "container:" + cid,
                    "--log-driver",
                    "none",
                    "--read-only",
                    "--tmpfs",
                    "/tmp:rw,nosuid,size=8m",
                    "--user",
                    "10001:10001",
                    "--env",
                    "PROXY_API_KEYS",
                    "--entrypoint",
                    "python",
                    helper,
                    "-I",
                    "-",
                    stdin=client_code(root, legacy, production),
                    extra=env,
                    timeout=120,
                )
                expected = (
                    "http_configuration_rejected"
                    if production
                    else (
                        "Common mock catalog contract passed: 22 services, "
                        + ("76" if legacy else "74")
                        + " checks, zero provider calls"
                    )
                )
                require(result == expected, "Unexpected container contract result")
            checks.append({"environment": environment, "mock": mock, "outcome": result})
            write(
                folder / "smoke.json",
                {
                    "image": record["local_image_id"],
                    "probe": helper,
                    "network": "none",
                    "checks": checks,
                },
            )
        finally:
            run("docker", "rm", "--force", name, timeout=30, allow=(0, 1))


def builder_smoke(folder, record):
    artifact = {
        "go": "/app",
        "java": "/app/target/kra-pin-service-1.0.0.jar",
        "typescript": "/app/dist/server.js",
        "dotnet": "/out/KraProxy.dll",
        "rust": "/build/target/release/kra-proxy",
    }[record["name"]]
    result = out(
        "docker",
        "run",
        "--rm",
        *LIMITS,
        "--network",
        "none",
        "--read-only",
        "--entrypoint",
        "/bin/sh",
        record["local_image_id"],
        "-c",
        'test -f "$1" && test -s "$1" && sha256sum "$1"',
        "artifact",
        artifact,
    )
    digest, path = result.split()
    require(
        path == artifact and re.fullmatch("[a-f0-9]{64}", digest),
        "Missing builder output",
    )
    write(
        folder / "smoke.json",
        {
            "image": record["local_image_id"],
            "network": "none",
            "artifact": artifact,
            "sha256": digest,
        },
    )


EVIDENCE = (
    "vulnerabilities.json",
    "sbom.cdx.json",
    "patches.json",
    "gate.json",
    "smoke.json",
)


def reusable(folder, record, tools):
    try:
        done = read(folder / "result.json")
        return (
            done["passed"] is True
            and done["identity"] == record
            and done["tools"] == tools
            and done["sha256"] == {f: sha(folder / f) for f in EVIDENCE}
            and read(folder / "gate.json")["gate_passed"] is True
            and inspect(record["local_tag"]) == record["local_image_id"]
        )
    except ERRORS:
        return False


def verify(root, state, targets, builder, key, tools, rebuild):
    dest = state / "evidence" / key
    dest.mkdir(parents=True, exist_ok=True)
    record = identity(root, dest, builder, key, targets[key], rebuild)
    if not rebuild and reusable(dest, record, tools):
        return dict(status="passed", resumed=True, **read(dest / "gate.json"))
    attempt = dest / ("attempt-" + secrets.token_hex(6))
    attempt.mkdir()
    print("  " + str(attempt), flush=True)
    problems = []
    summary = {}
    packages = {}
    try:
        packages, summary = scan(state, attempt, record)
        if not summary["gate_passed"]:
            problems.append("HIGH/CRITICAL vulnerability or secret gate")
    except ERRORS as exc:
        problems.append("scan: " + error(exc))
    try:
        floors(attempt, record, packages)
    except ERRORS as exc:
        problems.append("patches: " + error(exc))
    try:
        if record["kind"] == "final":
            smoke(root, attempt, record, probe_image(targets["python-final"]))
        else:
            builder_smoke(attempt, record)
    except ERRORS as exc:
        problems.append("smoke: " + error(exc))
    require(
        inspect(record["local_tag"]) == record["local_image_id"],
        "Tag drift at completion",
    )
    for name, meta in tools["databases"].items():
        fresh(meta)
        require(
            meta == read(state / "db" / name / "metadata.json"),
            "Scanner DB changed during run",
        )
    hashes = {f: sha(attempt / f) for f in EVIDENCE if (attempt / f).is_file()}
    if len(hashes) != len(EVIDENCE):
        problems.append("incomplete evidence")
    result = {
        "passed": not problems,
        "identity": record,
        "tools": tools,
        "sha256": hashes,
        "finished": now(),
        "errors": problems,
        "attempt": attempt.name,
    }
    write(attempt / "result.json", result)
    # Publish the completion marker last. Keep older attempts for diagnosis.
    for f in set(EVIDENCE) - hashes.keys():
        (dest / f).unlink(missing_ok=True)
    for f in hashes:
        tmp = dest / (f + ".new")
        tmp.unlink(missing_ok=True)
        os.link(attempt / f, tmp)
        tmp.replace(dest / f)
    write(dest / "result.json", result)
    return dict(status="failed" if problems else "passed", errors=problems, **summary)


def error(exc):
    # Omit raw JSON, scanner data, synthetic request parameters and subprocess details.
    if type(exc) in (RuntimeError, ValueError):
        return str(exc)
    return type(exc).__name__


def execute(args, root, state):
    snapshot(root)
    targets = plan(root)
    chosen = set(args.only or targets)
    require(
        chosen <= targets.keys(), "Unknown target. Use --plan to list all target names."
    )
    if args.plan:
        for k, t in targets.items():
            print(
                f"{k:21s} {t['context']:23s} {t['target'] or 'final':8s} {len(t['floors']):2d} floors"
            )
        print("Plan only. No image verification or release approval.")
        return 0
    if args.prepare:
        prepare(root, state)
        print("Preparation only. No built-image verification.")
        return 0
    print("Evidence directory: " + str(state), flush=True)
    report = {
        "commit": HEAD,
        "tree": TREE,
        "started": now(),
        "status": "incomplete",
        "release_allowed": False,
        "targets": {k: {"status": "pending"} for k in targets},
    }
    path = state / "summary.json"
    write(path, report)
    try:
        builder = docker_setup(state)
        tools = prepare(root, state)
    except ERRORS as exc:
        report.update(error=error(exc), finished=now())
        write(path, report)
        raise
    for key in targets:
        if key not in chosen:
            continue
        print(key, flush=True)
        report["targets"][key] = {"status": "running"}
        write(path, report)
        try:
            result = verify(root, state, targets, builder, key, tools, args.rebuild)
        except ERRORS as exc:
            result = {"status": "failed", "errors": [error(exc)]}
        report["targets"][key] = result
        write(path, report)
        print(" ", result, flush=True)
    for meta in tools["databases"].values():
        fresh(meta)
    for key, outcome in report["targets"].items():
        if outcome["status"] == "passed":
            dest = state / "evidence" / key
            require(
                reusable(dest, read(dest / "identity.json"), tools),
                "Final evidence recheck failed: " + key,
            )
    passed = sum(v["status"] == "passed" for v in report["targets"].values())
    report.update(
        finished=now(), status="local_checks_passed" if passed == 14 else "incomplete"
    )
    write(path, report)
    print(f"{passed}/14 local checks passed. Release blocked. Summary: {path}")
    return 0 if passed == 14 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan",
        action="store_true",
        help="validate the pinned source and list targets offline",
    )
    mode.add_argument(
        "--prepare",
        action="store_true",
        help="verify tool archives, scan source and update databases",
    )
    parser.add_argument(
        "--only", nargs="+", metavar="TARGET", help="run a subset; partial runs exit 1"
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="force uncached builds for selected targets",
    )
    args = parser.parse_args()
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    require(
        sys.version_info >= (3, 11)
        and sys.platform == "linux"
        and os.uname().machine == "x86_64",
        "Use Linux x86_64 with Python 3.11+",
    )
    # Ignore any Trivy/Docker overrides, credential variables, CI settings and proxy credentials.
    safe = {
        k: v
        for k, v in os.environ.items()
        if k in ("HOME", "PATH", "LANG", "SSL_CERT_FILE")
    }
    os.environ.clear()
    os.environ.update(
        safe,
        GOMAXPROCS="2",
        GOMEMLIMIT="2GiB",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
    )
    repo = Path(out("git", "rev-parse", "--show-toplevel"))
    os.chdir(repo)
    state = Path.home() / ".local/state/kra-pr24" / HEAD
    require(
        not state.resolve().is_relative_to(repo.resolve()),
        "Keep evidence outside repository",
    )
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        (state / "run.lock").open("a") as lock,
        tempfile.TemporaryDirectory(dir=state) as tmp,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return execute(args, Path(tmp), state)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except ERRORS as exc:
        sys.exit("BLOCKED: " + error(exc))
