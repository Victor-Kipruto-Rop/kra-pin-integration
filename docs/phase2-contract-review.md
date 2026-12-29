# Phase 2: contract review and synthetic conformance

**Status: partial contract preparation, not KRA acceptance.** The dated
[review registry](../contracts/phase2-contract-review.json) covers all 22 catalog
IDs. It is deliberately separate from every server and SDK dispatch table.
All entries forbid live invocation; the public API continues returning 501 for
unverified taxpayer routes. Phase 1 hosted CI and image scan gates remain open.

## Public example shapes and remaining contract gaps

| Service | Document | Local fixture support | Unresolved evidence |
|---|---|---|---|
| Tax obligations | [Official reference](https://developer.go.ke/apis/TaxPayer_Tax_Obligations_Fetcher) | Exact example request and positive/negative envelope. Only code/status pair and complete typed list accepted. | No echoed subject in response; authenticated subject binding and current version required. |
| Tax service office | [Official reference](https://developer.go.ke/apis/SUC-iTax-USSD_Know_Your_Station) | Exact positive envelope, including matching echoed PIN. | Negative result wire shape not shown; do not interpret 84002 without confirmation. |
| Excise license by PIN | [Official reference](https://developer.go.ke/apis/DTD_ExciseLicenseCheckerByPin) | Exact positive envelope with matched PIN, typed entries and valid dates. | Negative envelope and nonempty unrelated import-certificate list unverified; never infer current license validity. |
| VAT exemption | [Official reference](https://developer.go.ke/apis/VAT_Exemption_checker) | Field-level observations only; no projection. | Historical path mismatch, request vs example returned certificate identifiers need explanation. |
| TCC application | [Official reference](https://developer.go.ke/apis/TCC_Application) | Field-level observations only; no projection. | TCC/NIL prose conflict, example code whitespace and actual application acknowledgment semantics. |
| VAT withholding PRN | [Official reference](https://developer.go.ke/apis/VAT_Withholding) | Field-level observations only; no projection. | Header numeric fields are shown as strings in an example. Confirm types, currency/rounding, time zone, date rules and authoritative mutation reconciliation. |
| Other 15 non-OSCU catalog entries | [Redacted field evidence](../contracts/phase2-public-field-evidence.json) | Exact observed property names, types when shown, codes and contradictions; all remain disabled. | Complete provider artifacts, actual wire format, subject authority and exact outcome semantics. |
| eTIMS OSCU automated testing | [Official guide](https://developer.go.ke/apis/KRA-ETIMS-SBX) | Separate 23-operation fixture inventory. | Per-operation complete schemas, authorized test context and certification, tracked in Phase 4. |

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
The same 52 synthetic vectors now pass against the three reviewed projections
in all nine language templates. JavaScript is generated from the standalone
TypeScript oracle and tested separately; the other native implementations do
not invoke Python to obtain expected results. No runtime deployment imports
these evaluators. All nine HTTP service templates remain blocked for actual KRA
taxpayer operations.

| Runtime | Offline check (run from repository root) |
|---|---|
| Python | `python3 scripts/validate-phase2-contracts.py` |
| Go | `(cd languages/go && go test -race ./offline_review && go run ./cmd/offline-review --registry ../../contracts/phase2-contract-review.json --vectors ../../contracts/fixtures/phase2-vectors.json)` |
| Java | `(cd languages/java && mvn -B -Dtest=OfflineReviewTest test)` |
| JavaScript | `(cd languages/javascript && node fixture-review/conformance.js)` |
| TypeScript | `(cd languages/typescript && node_modules/.bin/tsc -p fixture-review/tsconfig.json && node dist/fixture-review/conformance.js && cmp dist/fixture-review/conformance.js ../javascript/fixture-review/conformance.js)` |
| PHP | `(cd languages/php && vendor/bin/phpunit tests/OfflineReviewTest.php)` |
| Ruby | `(cd languages/ruby && BUNDLE_FROZEN=true bundle exec rspec spec/offline_review_spec.rb)` |
| Rust | `(cd languages/rust && cargo test --locked --offline --test phase2_review)` |
| C#/.NET | `(cd languages/dotnet && dotnet run --project tests/Phase2Review/Phase2Review.csproj -c Release)` |

Install previously locked test dependencies in an isolated development
environment before running the matrix. The reference code remains separate from
API images and routes; only development checks and documentation were added.
The cross-language CI includes these checks. Hosted and image gates remain
unverified until the workflows actually execute.

### Additional public documentation observations

All 22 catalog pages have now been reviewed beyond endpoint discovery: 21
non-OSCU services have redacted field metadata in the
[evidence registry](../contracts/phase2-public-field-evidence.json); the OSCU
entry records the separate collection guide. This evidence is **not** a closed,
versioned provider schema. In particular: PIN by PIN distinguishes PIN validity
from active status; PIN by ID omits a success code and identifier echo; the
income tax exemption page mixes field casing and timestamp formats; TOT
documentation conflicts on gross turnover and computed tax semantics; rental
withholding uses contradictory obligation codes and types; customs calculator
contains four operations including an illustrated GET-body contract; invoice
examples have inconsistent date/item-count information. The records capture
these gaps without taxpayer values, example tokens, or guessed tax rates.
Do not promote any of these observations to a runtime integration.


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
