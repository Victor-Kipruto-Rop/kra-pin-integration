# PR 24 local container verification

This companion verifies commit `7bd3b619eb1922a2bddb1868072263656f1d3b6a`, tree `8b849a6d722ae7586ce59761579f0509d97e1943`, against the December 28 security workflow. The recorded PR base is `907dda273cf0fd2012704f0f4f07d6e2c794898b`. The PR head and any future merge commit require separate evidence.

## Ubuntu setup

Use a local x86-64 Ubuntu workstation with Python 3.11+, Git, curl, tar, Docker Engine and a system-installed Docker Buildx plugin. The account running the verifier must already be authorized to use the local Unix socket. Docker access grants powerful host privileges. Use a trusted machine and inspect the script before execution. The script never installs system packages or changes group membership.

On a new Ubuntu system without Docker or conflicting container packages, the following commands configure the official Docker apt repository. Skip this block if Docker and Buildx already work. Review the [Docker Ubuntu installation guide](https://docs.docker.com/engine/install/ubuntu/) before changing an existing installation.

```bash
sudo apt update
sudo apt install -y ca-certificates curl git python3 tar unzip
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
printf '%s\n' 'Types: deb' 'URIs: https://download.docker.com/linux/ubuntu' \
  "Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}" 'Components: stable' \
  "Architectures: $(dpkg --print-architecture)" \
  'Signed-By: /etc/apt/keyrings/docker.asc' | sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin
sudo systemctl start docker
```

Check the actual account and engine before running. For a permission error, use the machine's authorized Docker account or follow the [Linux post-install guide](https://docs.docker.com/engine/install/linux-postinstall/). Avoid running the whole verifier under sudo.

```bash
python3 --version
docker -H unix:///var/run/docker.sock version
docker buildx version
docker -H unix:///var/run/docker.sock system df
df -h "$HOME" /var/lib/docker
free -h
```

Allow roughly 30 GiB of free space as a planning estimate. Actual usage depends on image layers, BuildKit caches and database updates. Check both filesystems if Docker and home use different volumes. AC power and a stable connection are useful for the initial downloads. Builds download public images and dependencies. Scanner downloads include both vulnerability and Java databases. No KRA account, provider secrets, project .env file, registry push or hosted CI is needed.

## Run from main

Start in a local clone of this repository on main. The verifier lives on main and checks the pinned PR source in a separate detached worktree. The tests use the same commit from the local Git object database. Fetch it before running them. If the PR head has moved, stop and review the change.

```bash
(
  set -e
  repo=$(git rev-parse --show-toplevel)
  cd "$repo"
  git fetch origin refs/pull/24/head
  test "$(git rev-parse FETCH_HEAD)" = 7bd3b619eb1922a2bddb1868072263656f1d3b6a
  python3 -I scripts/tests/test_local_images.py
  git worktree add --detach "$HOME/kra-pr24-local" FETCH_HEAD
  cd "$HOME/kra-pr24-local"
  python3 -I "$repo/scripts/verify-local-images.py" --plan
  python3 -I "$repo/scripts/verify-local-images.py"
)
```

If the directory already contains a clean checkout of the pinned commit, use the resume commands below. The verifier rejects a different commit or tree and tracked modifications. Docker contexts come from a temporary Git archive, excluding ignored files, untracked additions, local build outputs and Git credentials.

The `--plan` and `--prepare` commands are optional. The full run performs both phases. The first is offline. The second checks the workflow-pinned Trivy 0.77.0 and Gitleaks 8.30.1 archive hashes, scans the tracked source and refreshes Trivy databases. The full run also requires a local Docker daemon. Running the verifier from a different path is fine if the file contents are identical.

## Resume and diagnose

Start in the main checkout and rerun the full command after interruption. Progress is checkpointed separately for each target. To retry one build without layer cache, use the second command and then run all targets again. Partial verification deliberately returns a nonzero exit code.

```bash
repo=$(git rev-parse --show-toplevel)
cd "$HOME/kra-pr24-local"
python3 -I "$repo/scripts/verify-local-images.py"
# Optional forced rebuild of a specific target
python3 -I "$repo/scripts/verify-local-images.py" --only rust-builder --rebuild
```

The state path is fixed for this source. The summary is replaced at the start of each verification run. A partial selection leaves unselected entries pending, even if earlier evidence exists. Review the full run's summary for the final result.

```bash
state="$HOME/.local/state/kra-pr24/7bd3b619eb1922a2bddb1868072263656f1d3b6a"
cat "$state/summary.json"
cat "$state/tools.json"
cat "$state/engine.json"
find "$state/evidence" -mindepth 2 -maxdepth 2 -name result.json -print
cat "$state/evidence/python-final/patches.json"
```

A cached build requires the recorded SHA, Dockerfile, target, tag, exact image ID and platform. Successful checkpoints also require the same verifier, scanner archives, database metadata and SHA-256 of all five evidence files. Changed or expired databases trigger fresh scans or a blocked run. A stale tag causes a rebuild. A failed scan retries on the same verified image. If a package mirror previously supplied vulnerable layers, use `--rebuild` for fresh builds of the affected stages. Retain earlier evidence for comparison. An interruption before identity capture may require a rebuild. BuildKit can reuse layers. No global cache pruning occurs.

The verifier requests one BuildKit operation at a time, 5 GiB memory and two CPU equivalents on a dedicated local builder. Trivy runs with two workers and a 2 GiB Go memory target. Each test container has a 1 GiB limit. These settings do not cap total host usage. The isolated Docker client config ignores user contexts, registries and proxy settings. Restricted networks or anonymous registry rate limits may require waiting for connectivity or quota recovery.

Inspect the private per-target build.log for build errors. Check the Docker daemon, Buildx plugin, registry availability, disk space and clock if preparation fails. A scanner error blocks the target. Never share raw logs without reviewing them. The script discards raw secret scan output. Attempts and build caches are retained locally. After an interrupted run, inspect any remaining test containers with `docker ps -a --filter name=kra24-test-`. To stop only the dedicated builder after verification, run the following from the same account. Buildx can start it again on resume.

```bash
state="$HOME/.local/state/kra-pr24/7bd3b619eb1922a2bddb1868072263656f1d3b6a"
builder=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["builder"])' "$state/engine.json")
DOCKER_CONFIG="$state/client" DOCKER_HOST=unix:///var/run/docker.sock docker buildx stop "$builder"
```

## Coverage and interpretation

| Context | Builder target | Final floor checks | Builder floor checks |
| --- | --- | ---: | ---: |
| server (Python) | — | 4 | — |
| languages/go | build | 0 | 3 |
| languages/java | build | 6 | 10 |
| languages/javascript | — | 3 | — |
| languages/typescript | build | 3 | 3 |
| languages/php | — | 3 | — |
| languages/ruby | — | 3 | — |
| languages/dotnet | build | 0 | 0 |
| languages/rust | builder | 0 | 3 |

All 14 targets require the full OS and library scan, including targets without a PR-specific floor. The 41 minimum checks cover the BusyBox family at 1.38.0-r12, Python sqlite-libs at 3.54.1-r1 and all 16 Java Ubuntu requirements in the December index. Installed versions must pass native APK or dpkg comparisons and match the Trivy OS inventory. A repository index observation cannot satisfy this requirement.

Each target records the following files under evidence/target-name.

- identity.json records the source, stage, locked upstream reference, local tag, Docker image ID and linux/amd64 platform. Registry digest remains null.
- vulnerabilities.json retains the unrestricted vulnerability inventory. sbom.cdx.json is the CycloneDX conversion of that same report. The verifier checks the Trivy image ID in both.
- gate.json records severity counts and the HIGH/CRITICAL vulnerability and secret gate. No ignore file or unfixed exclusion is applied. UNKNOWN findings require manual review. Missing or failed scans cannot pass.
- patches.json records the installed versions, minimums and outcomes or an explicit inapplicable result.
- smoke.json records 22-service contract and production denial checks on final images, or the nonempty output file and its SHA-256 in each builder. The latter checks artifact presence and identity only.
- result.json ties these five artifacts to the image and tools with hashes. Earlier attempt directories support troubleshooting. Only a completed result with matching hashes is eligible for reuse.

Each application starts with its original image entrypoint and no external network or published port. A digest-pinned Python probe shares only that container's loopback namespace, supplies the unchanged contract script via stdin and tests synthetic consent, authentication and mutation denials. Go runs 74 checks. The other eight run 76 each, including legacy PIN routes. Each also has two production-denial cases. Those cases set production flags only inside the offline container, supply empty provider credentials, and require a specific rejection. PHP must return the expected 503 response. An arbitrary crash cannot satisfy a denial.

The complete run exits zero only for 14 successful local targets. Any failure, partial selection or missing prerequisite returns nonzero. The [release checklist](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/blob/7bd3b619eb1922a2bddb1868072263656f1d3b6a/RELEASE_CHECKLIST.md) remains binding. Hosted CI, exact release security review, registry identities after any authorized push, actual provider acceptance, legal and operational review and owner approvals remain open. No phase is automatically closed.
