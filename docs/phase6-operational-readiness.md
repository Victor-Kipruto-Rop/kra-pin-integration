# Phase 6 — operational readiness

**Local operational rehearsals completed; actual staging and production
remain gated.** The nine language templates are still mock-only for
unverified taxpayer operations. No real KRA service, real customer data,
paid infrastructure, or production credential is required by these
rehearsals.

## 1. Isolation and environment configuration

The normal API and developer Docker Compose examples were not a hardened
production deployment. Use [the mock renderer](../scripts/render-phase6-sandbox.py)
to prepare a new private bundle outside the checkout, for a dedicated clean
test host and a free, nonoverlapping loopback port range:

```sh
python scripts/render-phase6-sandbox.py render \
  --output /path/to/private/new-rehearsal \
  --instance isolated-sandbox \
  --candidate REVIEWED_40_HEX_COMMIT \
  --base-port 23000

python scripts/render-phase6-sandbox.py verify \
  --output /path/to/private/new-rehearsal
```

Replace the candidate placeholder with the reviewed exact revision. The
renderer can restrict the bundle with repeated `--runtime` choices. It creates
a distinct project name, 0700 directory, 0600 files, independent synthetic
credentials and minimal PIN mock scopes per runtime, local image tags with
pull disabled, explicit non-root users, dropped capabilities, read-only root,
private tmpfs, bounded process/memory/CPU settings, internal network and
loopback port bindings only. App logs are not exported because generic
framework access logs may include arbitrary request paths. Redacted health
metrics are separate. No build, Docker command, or deployment is executed.

Both independent nine-runtime bundles also passed the official Docker Compose v5.8.1 CLI `config --quiet` parser after verifying its release-asset SHA-256 (see [tool lock](../ops/compose-tool-lock.json)). **The file is a static local mock configuration preview.** Metadata
`deploy_allowed` remains false; no verified image ID or container scan is
invented. Before any actual staging execution, provision a dedicated
isolated host independent of PesaGuard or other existing workloads, build
nine reviewed images, verify actual IDs, tested non-root operation,
read-only filesystem compatibility, firewall and no outbound route
(including Docker DNS/bridge behavior), TLS enforcement and resource
envelopes on that host. Multiple services may need over 2 GiB RAM; inspect
host capacity and test smaller selected sets first. No Docker daemon or
socket was available here; these **actual container properties have not
been measured**.

The [production example](../ops/phase6-production.example.json) is
deliberately non-executable. It holds eleven evidence prerequisites and
no production endpoint or secret. Both `render-phase6-sandbox.py require-production`
and `validate-phase6-operations.py --require-deployment` explicitly reject
activation. A production profile cannot be obtained by changing an
environment flag, writing an approval string or reusing the local mock
bundle. Separate provider-authorized staging and production networks,
identity roles, keys, secrets stores, DNS, certificates, storage and audit
streams must be approved and provisioned independently.

## 2. TLS, keys and telemetry

### Local evidence

- 22 static renderer tests covered new output-only directories, private
  file modes, two distinct bundles, no inherited provider variables and
  rejection of unsafe network, mounts, privileges, root users, image pulls,
  metadata changes, duplicate env keys and provider secrets.
- Nine real loopback mock HTTP checks ran across separately rendered Python
  bundles: own key succeeds, foreign key denied, fresh rotated mock
  instance accepts only its new key, independent instance remains unchanged.
  This is a synthetic restart/isolated credential rotation rehearsal, not
  a production secret-store integration.
- Ten actual TLS/health-only checks passed against a local Python mock
  backend behind an ephemeral CA/leaf and loopback TLS listener. Verified
  certificate/hostname and TLSv1.3, rejected wrong-name/untrusted CA,
  refused paths and mutation methods, and observed 503 after stopping
  the backend. No system CA installation, public listener or secret
  retention. This is a test of the health-only fixture, not a deployed
  authenticated API ingress.
- All nine actual mock runtimes passed anonymous local liveness. Stopping
  one owned mock process caused precisely one failed observation. The
  monitor refuses redirects and caps response/time, uses bounded snapshots,
  reports stale/no-data instead of healthy, and labels provider/dependency
  status as unknown. Eleven native tests passed.
- Four local Prometheus rules validated with the official Prometheus
  v3.17.0 Linux/amd64 release archive whose SHA-256 matched the official
  release asset metadata. Rule unit tests and an actual temporary
  Prometheus scrape/evaluation process passed: healthy sample set → failed,
  stale/frozen timestamp, missing, unusable observations → recovery. No real
  Prometheus deployment or external alert delivery is configured.

See the [monitor runbook](phase6-monitoring.md).
The reproducible commands are in
[the isolated Phase 6 workflow](../.github/workflows/phase6-operations.yml);
its existence does not prove a successful hosted run.

### Required production controls (not installed)

- Valid service certificates from an approved CA, scoped DNS and private
  origins, TLS 1.2+ and endpoint verification. Separate trust stores per
  environment; no disabling certificate checks, broad egress or redirects.
  Restrict outbound only to authorized KRA service contracts, not caller URLs.
- A managed secrets store with least-privilege instance identities, access
  audit, rotation/revocation runbook, independent recovery keys and controlled
  operator access. Never put secrets in Git, image build args, URL queries,
  browser code, logs, dashboards, screenshots or unredacted environment
  dumps. Production credentials must not be exported as the rehearsal's
  synthetic env files; container env/inspect is visible to engine administrators.
- Real liveness versus dependency and provider readiness. Use evidence-based
  states and separate provider health from process health. An approved
  external monitor must re-evaluate freshness, absence and collector failure,
  use fixed low-cardinality metrics and send only redacted alerts to an
  explicitly approved on-call destination. Test delivery and recovery
  without introducing paid services or real taxpayer traffic.
- Approved retention, deletion, tenant boundaries and safe export policy.
  No raw taxpayer records in tracing/metrics/logs. Audit digests can still
  be linked to individuals; restrict and protect them rather than claiming
  anonymity.

## 3. Backup, restore and rollback

The [recovery drill](phase6-recovery.md) passed 41 actual native PostgreSQL
assertions in a distinct empty cluster with an authenticated encrypted
custom-format backup. It rejects wrong keys and tampering, preserves all
nine digest-only fixture tables, and detects a later effect and consent
revocation absent from the snapshot. The restored dispatch login, database
connect and function privileges are held across restart. No replay or
promotion is permitted. Three further isolated runs with the dedicated hash-locked optional recovery wheel set passed the same 41-check drill.

This proves local recovery mechanics and an important rollback hazard,
**not** a durable or off-site production backup, RPO/RTO, provider
reconciliation, actual image rollback or disaster recovery. Production
requires independent encryption/key recovery, storage isolation and
verification of fresh backups, approved retention and deletion, measured
restore drills with named RPO/RTO, and independent audit/effect evidence.

Operational rollback sequence for a future reviewed release:

1. Freeze ingress and outbound dispatch, retain current credentials,
   audit trails and uncertain reservations; record the exact release image
   digests and incident/change reference.
2. Check backward-compatible schema and configuration path on a clone.
   Do not run destructive down migrations, reset keys, or restore an older
   snapshot into the current database.
3. If rolling back an application image, retain current authorization,
   revocations, HMAC context and durable reservations. Verify prior image
   digest and security approval; do not resurrect old credential files.
4. If database restoration is necessary, restore into separate held
   infrastructure with dispatch disabled. Compare independent upstream
   evidence and all post-checkpoint security changes. If evidence is
   incomplete, keep the hold; no retry or implicit resubmission.
5. Require independent reviewer and owner approval, check exact artifact
   readiness, then resume only permitted routes and monitor. Preserve
   audit evidence and recovery decision. The actual production procedure
   has not been exercised.

## 4. Privacy/legal and operational security review

See the [Kenyan compliance review](compliance.md). It identifies statutory
questions and mandatory evidence, not an ODPC registration, approved DPIA,
legal opinion or security certification.

| Risk | Local evidence | Still required before production |
| --- | --- | --- |
| Unauthorized taxpayer or cross-tenant access | Shared native/HTTP fixture authority and revocation | Actual provider-approved subject authority, lawful purpose and per-tenant enforcement |
| Credential theft or reuse | Synthetic independent keys, no inherited provider vars, source scan | Approved secret-store isolation, rotation, review and incident response |
| SSRF/public ingress | Loopback-only renderer, internal network declaration, fixed synthetic endpoints and health-only TLS test | Measured container firewall/egress, reviewed real gateway and trust policy |
| Incorrect write replay | Local idempotency, crash, unknown-state, held restore | Authoritative independent outcome queries/reconciliation with durable shared state |
| Sensitive logs and metrics | Fixed-schema redacted probe, no app log export in mock renderer | Review native framework/access/error logging and deployed telemetry retention |
| Supply-chain compromise | Locked tests/dependency audits, source scans | Exact images, SBOM, OS/runtime/build scans, hosted CI and independent review |
| Unrecoverable backup or lost authorization | Verified disposable encrypted restore and durable hold | Off-host archives, escrowed keys, production RPO/RTO and recovery/rollback exercise |
| Privacy/contract violation | Data-flow and control checklist | Actual controller/processor determination, KRA approval, applicable registration/DPIA/legal sign-off |

All eleven production prerequisites remain blank because there is no approved
live environment, actual provider acceptance/certification, hosted build/scan
or signed release evidence. The local monitoring, TLS and backup drills
cannot close earlier mandatory gates. No provider calls or external
communications were made during this phase.
