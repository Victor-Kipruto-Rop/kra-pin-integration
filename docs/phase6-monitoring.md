# Phase 6: local mock liveness and redacted telemetry

The shared monitor is deliberately external to all nine backend templates. It performs one anonymous GET of each existing `/health` endpoint and never calls an operation, authentication route, KRA provider, or database. A successful response proves only that a local process returned the expected sandbox/mock identity at that time. It is **not** dependency readiness, authenticated account access, production health, eTIMS certification, or a provider availability measurement. Both provider and dependency health remain `unknown` in every report.

## Configure and run in a disposable local mock environment

Supply a trusted explicit local JSON port map containing all nine runtime names exactly once, with distinct integer ports that you allocated to the corresponding local mock processes. The monitor rejects missing or extra runtime names, strings, booleans, invalid port ranges and duplicate ports. It constructs only fixed loopback HTTP requests internally and accepts no URL, hostname, remote endpoint, query string, credential or authentication header. The runtime-to-port association is operator-provided; a health response does not cryptographically attest a specific runtime or process.

Use a trusted private directory for the map and state file. Do not monitor an arbitrary loopback service, a forwarded production port, or a tunnel. The monitor does not start, reconfigure or stop application processes. The operator should use isolated local mock processes with no real credentials, no public ingress and no production environment variables.

Example **illustration** (replace each port with the actual allocated local mock port; the listed ports do not represent a deployment):

```json
{
  "python": 18001,
  "javascript": 18002,
  "typescript": 18003,
  "go": 18004,
  "java": 18005,
  "php": 18006,
  "ruby": 18007,
  "rust": 18008,
  "dotnet": 18009
}
```

From the repository root, with Python 3.10 or later:

```sh
python3 scripts/phase6-monitor.py collect --ports ./local-monitor-ports.json --state ./local-monitor-state.json
python3 scripts/phase6-monitor.py report --state ./local-monitor-state.json --format prometheus
python3 -m unittest discover -s scripts -p test_phase6_monitor.py -v
```

The collection probes all nine local targets independently with a two-second absolute timeout including response-body reads. It rejects redirects without following them and ignores ambient HTTP proxies (direct loopback sockets only). Probes require exactly HTTP 200, JSON media type, strict UTF-8 and JSON with no duplicate keys, trailing material or nonfinite constants, a maximum 8 KiB response, and the expected `status: "ok"`, `environment: "sandbox"`, `mock: true` identity. The only optional fields allowed are catalog count 22 and `writes_enabled: false`, when present in a runtime's actual health response. No returned headers, raw bodies, identifiers, keys, URLs, ports or exception strings are retained or emitted.

Collection atomically replaces its previous snapshot of fixed runtime IDs and observation status, reason, duration and timestamp. The file is created with mode 0600. Use one collector per state file and a trusted directory. The report validates the snapshot's exact schema and rejects unexpected data rather than forwarding it. Missing, corrupted or future-dated observations cannot present a healthy state.

## Alert semantics

| State | Meaning | Alert |
|---|---|---|
| `healthy` | Fresh successful local mock HTTP observation | No |
| `failed` | Fresh failed probe, including timeout, connection failure, non-200, redirect, invalid response or identity mismatch | Yes |
| `stale` | Last observation is at least 120 seconds old, regardless of its previous result | Yes |
| `no_data` | No usable observation, invalid snapshot or future observation clock | Yes |

A fresh successful probe clears the local alert. A new failed probe replaces the previous success immediately. Suggested local sampling interval is 30–60 seconds, shorter than the 120-second freshness threshold. An explicit one-shot report reevaluates staleness; the tool does not schedule itself or send alerts. Exit code 0 means all nine fresh mock observations healthy; 1 means at least one local alert; 2 means invalid configuration or collection failure. If a collector fails to write a fresh snapshot, evaluate the previous snapshot on every report; it becomes stale rather than continuing to represent healthy state.

The Prometheus text output contains only fixed-series labels (`runtime` and the four enumerated states), one-hot state, an alert gauge, sample age, observation timestamp and probe duration. Age, timestamp and duration use -1 to indicate unavailable data; stale observations keep their original Unix observation timestamp but do not publish an old duration as fresh. The timestamp is a value, not a variable label or a scrape timestamp. There are deliberately no user, tenant, request, API key, URL, provider, database, status-code or arbitrary exception labels.

An optional existing, operator-controlled local Prometheus setup can load the example rules at `ops/prometheus/phase6-local-alerts.yml` using a dedicated scrape job named `kra-local-mock-monitor` with one trusted local monitor exporter. The rules cover:

- Missing timestamp series independently for each of the nine runtime IDs.
- Unusable timestamps (`-1` for no data, or future values).
- Stale observations: the expression `time() - kra_mock_probe_observed_at_seconds >= 120` uses Prometheus evaluation time and the original observation timestamp. A frozen textfile is therefore stale even if its scrape continues to succeed; the collector does not update the timestamp while merely re-rendering a snapshot.
- Fresh failed probes: the failed state is actionable only with a fresh, usable observation timestamp.

The report should still be regenerated regularly or at scrape time for current sample ages and states. A stale frozen textfile should not be treated as evidence of current healthy status based on its old state gauge. The local collector/scrape's own `up == 0` condition may additionally signal monitor unavailability. The optional rules require the exact job name; they are not a deployed Prometheus or Alertmanager configuration. No alert routing, remote send, paid service, provider health probe, or production deployment has been configured.

## Verification

The native standard-library suite exercises nine real local test listeners, strict response framing and identity, malformed and oversized JSON, redirects that are not followed, unreachable sockets, a trickling response exceeding the absolute timeout, stale/missing/failed/future observations, fixed cardinality, snapshot mode and secret-leak protection. The monitor has also been run against all nine actual local public mock runtime processes; all nine returned valid local mock liveness. Stopping one owned Java process produced one failed observation on the next collection. These tests use synthetic local credentials only where runtime startup requires them and no provider operations or remote sends.


Additional independent verification: downloaded official Prometheus v3.17.0
Linux amd64 archive, checked SHA-256 against official GitHub release asset
metadata (see [tool lock](../ops/prometheus/tool-lock.json)). Actual
`promtool check rules` and `promtool test rules` passed. The separate local
[Prometheus rehearsal](../scripts/run-phase6-prometheus.py) started the actual
binary with a disposable TSDB, local synthetic scrape and no Alertmanager or
remote write. Four scripted failed/missing/unusable/stale alerts were observed
to fire, then clear. No actual staging/production monitoring deployment or
outbound delivery was tested.
