# Phase 2: contract review and synthetic conformance

**Status: partial contract preparation, not KRA acceptance.** The dated
[review registry](../contracts/phase2-contract-review.json) covers all 22 catalog
IDs. It is deliberately separate from every server and SDK dispatch table.
All entries forbid live invocation; the public API continues returning 501 for
unverified taxpayer routes. Phase 1 hosted CI and image scan gates remain open.

## Public example shapes reviewed in more depth

| Service | Document | Local fixture support | Unresolved evidence |
|---|---|---|---|
| Tax obligations | [Official reference](https://developer.go.ke/apis/TaxPayer_Tax_Obligations_Fetcher) | Exact example request and positive/negative envelope. Only code/status pair and complete typed list accepted. | No echoed subject in response; authenticated subject binding and current version required. |
| Tax service office | [Official reference](https://developer.go.ke/apis/SUC-iTax-USSD_Know_Your_Station) | Exact positive envelope, including matching echoed PIN. | Negative result wire shape not shown; do not interpret 84002 without confirmation. |
| Excise license by PIN | [Official reference](https://developer.go.ke/apis/DTD_ExciseLicenseCheckerByPin) | Exact positive envelope with matched PIN, typed entries and valid dates. | Negative envelope and nonempty unrelated import-certificate list unverified; never infer current license validity. |
| VAT exemption | [Official reference](https://developer.go.ke/apis/VAT_Exemption_checker) | Field-level observations only; no projection. | Historical path mismatch, request vs example returned certificate identifiers need explanation. |
| TCC application | [Official reference](https://developer.go.ke/apis/TCC_Application) | Field-level observations only; no projection. | TCC/NIL prose conflict, example code whitespace and actual application acknowledgment semantics. |
| VAT withholding PRN | [Official reference](https://developer.go.ke/apis/VAT_Withholding) | Field-level observations only; no projection. | Header numeric fields are shown as strings in an example. Confirm types, currency/rounding, time zone, date rules and authoritative mutation reconciliation. |
| Other 16 catalog entries | [Catalog inventory](public-contract-discovery.md) | Endpoint and available public metadata only. | Need current versioned request/response schemas and meaning of each status, including all nested fields and multi-operation API subroutes. |

The three reviewed example contracts are a **closed, conservative subset**.
Case-sensitive keys, length/size bounds, restricted local PIN pattern, unknown
field denial and exact HTTP 200 are local fixture safeguards, not KRA-certified
limits. Observations do not prove all possible valid provider responses.
Unknown extra fields, codes, type differences, contradictory statuses, response
correlation failures and malformed JSON are intentionally unresolved.
The only detailed negative example supported is the documented obligations
code/status pair. Do not use an unknown response as a negative tax result.

## Running the offline conformance oracle

```bash
python3 scripts/validate-phase2-contracts.py
make validate
```

[Portable test vectors](../contracts/fixtures/phase2-vectors.json) carry raw JSON
strings so future language implementations can test duplicate-member behavior
before parsing, as well as casing, unexpected fields, non-finite numbers,
dates, unknown outcomes, subject mismatch and deny-by-default behavior. The
[reference oracle](../contracts/offline_review.py) has no HTTP transport,
environment credentials or provider endpoint invocation. Its output explicitly says
synthetic. It projects only selected fields; it does not return names, PINs,
certificate identifiers, source messages or a legal/tax-compliance determination.
The three reviewed projections are implemented only in the Python reference
oracle. The corpus is intended for subsequent independent implementations in the
other eight runtimes; it is **not** evidence that those runtimes implement these
new projections. All nine existing HTTP service templates remain blocked.

## Mandatory provider handoff before runtime integration

For **each service/sub-operation**, obtain the versioned provider artifact,
approved application subscription and scopes, confirmed request/response and
error schema including HTTP status, exact authorization binding, and permitted
test-context identifiers. Independently reconcile code/status conflicts and
identifier echo semantics. For mutations, obtain official evidence of submission
idempotency, status/outcome lookup and safe recovery; never retry an unknown
outcome automatically.

Once the owner authorizes a dedicated test account and provider-supplied dummy
data, run only the expressly approved sandbox operations. Save redacted results
with artifact version, request/response field types, status and correlation
outcome; never collect real taxpayer records, raw credentials or bearer tokens
in fixtures, logs, screenshots or commits. No credentials or sandbox operations
were used in this review. Separate OSCU certification and GavaConnect automated
testing are distinct gates, not interchangeable.
