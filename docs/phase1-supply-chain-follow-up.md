# Phase 1 follow-up: actual upstream OS security and dependency compatibility

Review date: 2026-12-28. Previous integrated draft #24 head was `5ee7178a5e92676f59a024c98da8f41fd3c37a6a` and tree `1d710653d77b4944238c6455d749b081e51c050b`. Production is still disabled.

## Confirmed hosted CI blocker

[CI run 52235525276](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/actions/runs/52235525276) displayed: “The job was not started because your account is locked due to a billing issue.” The two other Python jobs were cancelled by the matrix after the first failed. At this exact preceding head, all five workflows concluded failure and all 25 individual job step lists were empty; representative job log downloads returned 404 BlobNotFound. This is not a failed application test. Do not pay, change billing/limits, repeatedly retry, or switch repositories to evade the account lock. Need CI execution restored and fresh exact-head evidence. No Docker Engine, Podman, Buildah, or supported rootless builder/UID mapper was available in the local test environment. No final image was built.

## Upstream manifests and actual upstream base-image OS scans

Fetched official Docker Hub, Google Distroless and Microsoft registry manifest bytes over HTTPS. Independently hashed manifest indexes, the amd64 child manifests and their image config bytes; checked declared platform and digests. All original 12 distinct base references were verified. Nine were floating tags; they are now pinned where retained. Replacement Rust and Python Alpine bases were verified separately; shared Distroless runtime was already verified. The selected [base lock](../ops/container-base-lock.json) has 11 distinct immutable base identities covering nine Dockerfiles. This records upstream manifest/config identity, not a final built image.

Used the hash-verified official Trivy v0.77.0 release. Its vulnerability DB was updated at 2026-12-28 01:20:46 UTC. Scanned exact **remote linux/amd64 upstream base image manifests** with OS package analyzer, no severity filtering or ignore-unfixed, and produced 14 verified CycloneDX OS inventories. See [machine-readable evidence](evidence/phase1-upstream-os.json) for exact hash, package counts, vulnerable package occurrences, scanner database timestamp, and SBOM hashes. An occurrence is not necessarily a distinct CVE. Library/build/runtime dependencies and final application images must be scanned independently, and unknown severity findings need review.

| Upstream base | HIGH | CRITICAL | HIGH/CRITICAL with fix listed | Disposition |
|---|---:|---:|---:|---|
| Previous Python 3.12 slim (Debian 13.8) | 53 | 0 | 0 | Removed from candidate; no vendor fixes listed in this snapshot. |
| Replacement Python 3.12 Alpine 3.25 | 4 | 0 | 4 | Require patched BusyBox family and sqlite-libs; local musl runtime acceptance below. |
| .NET SDK 10.0 | 0 | 0 | 0 | Pin exact base; full image remains unverified. |
| .NET ASP.NET 10.0 | 0 | 0 | 0 | Pin exact base; full image remains unverified. |
| Go 1.26.12 Alpine | 3 | 0 | 3 | Require patched BusyBox family at build. |
| Distroless static Debian 12 nonroot | 0 | 0 | 0 | Shared Go/Rust runtime; four UNKNOWN findings still require review. |
| Maven Java 21 builder (Ubuntu 24.04) | 10 | 0 | 10 | Signed apt package upgrades and minimum-version checks at build. |
| Temurin Java 21 JRE (Ubuntu 26.04) | 6 | 0 | 6 | Signed apt package upgrades and minimum-version checks at build. |
| Node 24.24.0 Alpine | 3 | 0 | 3 | Required BusyBox patches in both Node templates and TS builder. |
| PHP 8.3 Alpine CLI | 3 | 0 | 3 | Required BusyBox patches; CLI server remains a development-only template. |
| Ruby 3.3 Alpine | 3 | 0 | 3 | Required BusyBox patches. |
| Previous Rust 1.89.0 Bookworm builder | 2805 | 230 | 2404 | Removed from candidate. |
| Previous Debian Bookworm slim Rust runtime | 11 | 1 | 0 | Removed from candidate. |
| Replacement Rust 1.100.1 Alpine 3.25 builder | 3 | 0 | 3 | Require patched BusyBox family; exact Rust build and tests below. |

The 11 selected upstream bases together have 35 HIGH findings, all with vendor fix versions listed, zero CRITICAL and five UNKNOWN. These are package occurrences from the upstream OS-only scan, not final image findings or verified remediation. Do not mark an advisory resolved or weaken production severity thresholds. The replacement Python upstream base reduces 53 HIGH with no fixes listed to four fixable HIGH findings. The actual package installs and final-image rescans remain mandatory. Rust replacement builder changes the upstream base findings from 3,035 HIGH/CRITICAL to three fixable HIGH and zero CRITICAL, and switches runtime from the twelve HIGH/CRITICAL Bookworm findings to zero in the shared Distroless OS scan (four UNKNOWN are still open).

### Patch floor preparation

The OS-level packages remain **unverified inside built images**. Added explicit BusyBox minimum `1.38.0-r12` for each Alpine builder/runtime and signed package repository installation during Docker build. Official Alpine v3.25 x86_64 repository publicly lists all three packages at `1.38.0-r13` and sqlite-libs at `3.54.1-r1` (required for Python) ([index observation](evidence/phase1-alpine-package-index.json)). For Java's Ubuntu stages, build-time `apt-get` upgrades and exact `dpkg --compare-versions` checks fail the build if patch floors are not met. All 16 package/version floors were observed in official HTTPS Ubuntu security/updates amd64 package indexes ([observations](evidence/phase1-ubuntu-package-index.json)). These are public catalog observations, not signed-index installation evidence; the actual builds must enforce the signed package repositories and full post-build scan.

## Compiler and deferred dependency PRs

- Python: verified the replacement official Alpine manifest/config and each of its four compressed layer byte hashes. In a disposable file extraction, ran the exact public base CPython 3.12.16 through the musl loader (not a container or chroot). All 22 runtime dependencies and the dev lock resolved to hash-verified binary musllinux/universal wheels. Real extension imports and OpenSSL/SQLite imports passed. 76 mock HTTP checks, three readiness/denial cases, 173 server tests including required local PostgreSQL/Redis fixtures, and 159 SDK tests passed. Dockerfile uses hash-locked binary-only install, fixed nonroot UID and the patch floors. Actual patched image construction and scan remain open.
- #22 TypeScript 7.1.2: an actual independent unmodified-major-upgrade compile failed because Node ambient types are no longer implicitly included. Added explicit `types: ["node"]` and `noEmitOnError: true`, re-resolved the lock on Node 24.24.0 with matching @types/node 24.19.5. All 163 tests passed, 52 fixture vectors plus nine malformed and four extra cases passed, both fixture builds passed; generated public server, SDK, test and state-fixture JavaScript remained byte-identical. npm audit returned zero known advisories. Updated candidate compiler and lock; no runtime dependency change.
- #21 Node types 26.6.12: isolated Node 24 suite and fixture compile passed, but these are types for a different major runtime and do not prove Node 26-only APIs are supported on Node 24. Keep matching Node 24 declarations.
- #20 PHPUnit ^13.5: actual Composer dry-run solving against declared PHP 8.2 failed; all 13.5.0–13.5.6 candidates require PHP >=8.4.1, while current template supports 8.2 and uses an 8.3 image. Retain previously audited PHPUnit 11.5 lock; a separately scoped supported PHP baseline migration is required. No major PR directly merged.
- Rust: official December 24 stable compiler 1.101.0 was available as official distribution metadata but its corresponding official Alpine container tag was not published in registry at review time. Selected the official available 1.100.1 Alpine 3.25 image instead. Verified Rust distributions 1.100.1 and 1.101.0 compiler/cargo/fmt and GNU/musl std tarballs against official manifest hashes. 1.100.1 passed 22 locked offline Rust tests (including eight fixture-example tests), cross-built the public musl binary, ELF static PIE with no interpreter/NEEDED entries, 76 actual loopback mock checks and three readiness/denial checks. 1.101.0 also compiled and passed its 14 regular tests and musl linking. Candidate CI and builder use the same 1.100.1 compiler; native fixture dependencies excluded from public static executable. Final container ELF guard checks the executable is static before copying into Distroless.
- Repeated native 393, protected HTTP 402 shared state assertions and 342 actual bounded loopback requests with upgraded TypeScript and Rust native adapters, passing all stages; zero provider calls. No new production provider capability.

## Exact image evidence pipeline (prepared, not executed)

Enhanced the image security workflow to build an explicit linux/amd64 final image and each applicable intermediate builder target. Record checked-out source commit, PR head/base, local immutable Docker image identity and platform. Verify report image identity before producing vulnerability-only JSON and CycloneDX SBOMs; preserve a seven-day evidence artifact with pinned official upload action v7.0.2. Scan both final and builder for HIGH/CRITICAL vulnerabilities and secrets; no raw secret report is uploaded, no severity suppression and no registry push. Actual registry digests must be independently verified after an authorized release push. The hosted workflow remains blocked; source and shell syntax validation is not execution.

Remaining Phase 1 gates: restore CI, build and scan all nine actual final application images and five builder-stage images with all application/library/OS dependencies, confirm fresh vulnerability DB and actual installed patched package versions, confirm actual patch versions and resolve or formally review every remaining blocking finding, verify each release artifact/SBOM and test complete containerized runtime integration. Earlier KRA, actual sandbox, certification, operational/legal and owner approval gates also remain open. No main merge, real KRA call, or deployment was performed.
