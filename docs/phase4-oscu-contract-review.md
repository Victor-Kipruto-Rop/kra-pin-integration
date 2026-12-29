# Phase 4: eTIMS OSCU contract review

**Status: offline example conformance only. No approved device, real sandbox
execution, successful provider response or KRA certification established.**

Reviewed 2026-12-28:

- [GavaConnect OSCU guide](https://developer.go.ke/apis/KRA-ETIMS-SBX), sections
  7–10, plus the actual JSON file returned by its public Postman Collection
  download button. The source fingerprint is recorded in
  [phase4-oscu-review.json](../contracts/phase4-oscu-review.json).
- [KRA OSCU v2.0 specification](https://www.kra.go.ke/images/publications/OSCU_Specification_Document_v2.0.pdf)
  (81 PDF pages) and [TIS v2.0 specification](https://www.kra.go.ke/images/publications/TIS-for-OSCU--VSCU-Technical-Specifications-v2.0.pdf)
  (28 pages). The older OSCU specification is simulation reference material;
  it is not proof of interface parity with the automated-test proxy.
- The public guide links for the simulation collection and test-case rules lead
  to placeholder routes. The top-level automated collection download worked.

## Contract comparison

All 23 automated operation methods (POST), paths and active context-header
sets agree with the existing canonical fixture manifest; token GET with Basic
authentication and client-credentials query also matches. The collection has
no saved response examples. Eleven raw request bodies contain comments that
break strict JSON parsing. Removing only comments outside strings permits
parsing all 23; no syntax or property-name repairs were made. The checked-in
[synthetic example corpus](../contracts/fixtures/phase4-oscu-examples.json)
retains structure and primitive types, replacing every scalar with a
conspicuously artificial value. It is not a legal taxpayer payload, complete
schema, permitted operation or example of a real provider success.

The separate route crosswalk records every guide row, simulation suffix,
automated suffix, provisional read/write classification and exact PDF page
where an older simulation interface section exists. Eighteen of the guide's
simulation suffixes directly match an explicit endpoint schema section; five
do not establish that relationship. The simulation reference remains useful
for review, but its field tables do not grant equivalence or permission.

| Unresolved evidence | Required resolution |
| --- | --- |
| Taxpayer information and customer write have the same simulation suffix in the guide | Confirm the actual read API and its subject semantics |
| Customer PIN information has no simulation suffix in the guide; older document describes a separate customer-query path and subject field | Obtain explicit current mapping and subject authorization |
| Three item composition / sales list / invoice detail paths lack an explicit matching endpoint schema section in the reviewed PDF | Obtain current versions of those schemas |
| Sales item key `isr ccCd` and fixed branch header vs variable body | KRA-confirmed property and scope rules; no silent correction |
| PDF context fields and automated headers differ | Confirm context placement and request types, lengths, nullability and requiredness independently |
| Older PDF lists `resultCd` codes (e.g. 000, 001), but automated collection contains zero response samples | Obtain exact response/error contracts for both contexts; do not set a write to completed from HTTP success, generic JSON or a guessed code |

## Offline implementation and verification

- Reproducible fail-closed extraction from the fingerprinted file with
  `scripts/review-oscu-collection.py`; changed source revision requires review.
  Original raw examples, credentials, token values and taxpayer data are not
  checked into this repository.
- `make validate` checks the 23-row crosswalk, source fingerprint, manifest
  parity, sanitized leaves, counts, preserved contradictions, and disabled
  live activation. Native tests exercise each SDK's actual synthetic callback,
  including method, exact fixed prefix and suffix, header presence and nested
  JSON example shape. All 11 provisional writes must require confirmation;
  uncertain transport or non-2xx/malformed/empty response never triggers
  an automatic second operation request.
- Native SDK responses remain raw fixture data, not confirmation of provider
  acceptance. A verified, provider-specific projection and independently
  justified outcome lookup remain required before any real dispatch. The
  protected Phase 3 authority contract is still synthetic.
- The simulation and automated credentials, device identity, communication key
  and branch scope are separate. No test runner in this repository is allowed
  to use either real context now.

## Authorized acceptance sequence (not executed)

1. Confirm integrator/business type with KRA and exact permitted service list,
   current documents, downloaded simulation collection and validation rules.
2. Complete the official taxpayer sandbox onboarding and device registration;
   use the secure provider-issued activation token and verified branch/device.
   A PIN-checker subscription does not imply OSCU authorization.
3. Prepare a disposable sandbox installation with bounded egress, reviewed
   secrets, scoped authority, immutable test evidence and synthetic data.
   Confirm current test context and applicable sequences before sending.
4. Run ordinary simulation only with the approved sandbox device; initialize
   before subsequent calls, retain the communication key securely, and
   retrieve reference data before item and transaction tests.
5. Start the separate automated cycle only when the test plan and artefact
   generation are ready. Use only the cycle's generated dummy context; the
   guide allocates 60 minutes for execution and a further 120 for artefacts.
6. Prepare genuine cycle-specific normal invoice PDF, credit note PDF, item
   registration UI and sales invoice UI evidence from an actual TIS. The TIS
   owns transaction logic and receipt presentation; this integration-template
   repository is not a completed POS or certified invoicing application.
   Never generate a final tax receipt from a transport success or local fixture.
7. Submit only real test artefacts via the approved portal and obtain KRA
   verification. Complete applicable KYC/due diligence, third-party SLA
   (self-integrators have a different approval path), and final production
   authorization. Do not self-certify or submit mock screenshots as evidence.

See issues [#38](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/issues/38),
[#39](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/issues/39) and
[#40](https://github.com/Victor-Kipruto-Rop/kra-pin-integration/issues/40).
Earlier CI, actual service contract, and production authority gates remain open.
