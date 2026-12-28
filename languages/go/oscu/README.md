# Go direct eTIMS OSCU fixture SDK

Package `oscu` contains the separate direct OSCU operation inventory and an
offline SDK fixture harness. It is **synthetic-only; never connect to KRA or
use real credentials or taxpayer data**. No public route exposes this package.
The fixed sandbox URL, token metadata and operation headers describe the
supplied, unverified manifest, not live request/response contracts.

Create a client with `oscu.NewClient("fixture", "fixture", "fixture", httpClient)`
where `httpClient.Transport` is explicitly an `oscu.SyntheticTransport` fixture
function, returning synthetic HTTP responses without making network calls.
Nil, default and ordinary network transports are rejected. Redirect following
and caller cookies are disabled. Then call `Invoke(ctx, operationID, payload,
tenantContext, confirmMutation)` with synthetic fixtures only. Mutating fixtures
require explicit confirmation; no request is automatically retried, including
ambiguous outcomes. Unknown simulated outcomes require reconciliation before
resubmission. Responses are bounded and malformed/empty mutation responses
fail closed.

Production and live sandbox use remain disabled until contracts, taxpayer
authorization, durable idempotency, KRA approval and reconciliation procedures
are verified. The direct OSCU catalog is distinct from the GavaConnect catalog.

Offline OAuth fixture lifecycle checks use one cached token per client, with
single-flight refresh when expiry is within 60 seconds. Synthetic token
metadata accepts a canonical integer or decimal-string expiry between 1 and
86400 seconds; no missing/default expiry is accepted. The access token is a
bounded (4096-byte maximum) bearer-safe ASCII string. Token metadata is limited to 16 KiB (separate from the operation response limit). Duplicate JSON fields at every nesting level,
malformed/oversized/invalid response metadata, or token endpoint failures
cannot reach an operation. An operation HTTP 401 clears only its own token
generation; the operation is never automatically retried, and a mutation
remains outcome-unknown. A later independent invocation may refresh. These
are local fixture controls, not evidence of actual KRA token issuance.
