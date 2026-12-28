# Kenya privacy and operational compliance review

**Preparation only.** This is a technical compliance checklist against
public Kenyan sources reviewed 2026-12-28, not legal advice, registration,
a completed DPIA, or certification. No actual taxpayer processing is enabled
by the current templates. Obtain Kenyan legal and operational review before
production; KRA contractual and product approval is independently mandatory.

## Legal and data-handling gates

| Review item | Required evidence and action |
| --- | --- |
| Controller/processor role | Identify the deploying legal entity, who determines purpose and means, which clients give instructions, and the role of KRA. Record applicable written controller/processor arrangements (Data Protection Act sections 2, 41–42). |
| Registration | Assess ODPC registration under section 18 and the 2021 registration regulations, including thresholds and mandatory categories such as financial services. Document determination and any required registration certificate; no registration claim is made. |
| Legitimate purpose and authority | Identify lawful basis per service (sections 25, 29–32), actual taxpayer/branch/device authority, notices and consent proof when relied on. A request field `consent:true` alone proves nothing. |
| DPIA | Assess risk before processing. A high-risk activity requires prior DPIA (section 31), with the statutory report submission timing and any required consultation. Confirm the applicable process with counsel/ODPC. The Act states a 60-day submission period before processing and consultation when relevant high risk remains. No DPIA has been submitted. |
| Individual rights | Implement authenticated access, correction/erasure, objection and applicable restriction/portability requests (sections 26–27, 34, 36, 38, 40) without disclosing another taxpayer's record. |
| Minimization and retention | Use only fields required by a verified service contract; avoid full raw response storage. Set purpose-based retention/deletion schedules for audit, idempotency, backups and operational evidence (sections 25, 39). Do not choose arbitrary retention for legal data. |
| Disclosures and transfer | Document any processor, storage location, backup location and cross-border safeguard under sections 48–50. No external destinations selected. |
| Security | Document least privilege, encryption, independent authority, key management, monitoring, restore, testing and incident procedure under sections 41–43. A local fixture or vulnerability scan does not certify the organization. |
| KRA terms | Confirm exact API subscriptions, permitted application type and purpose, authorized taxpayer context, published rate limits, data reuse and applicable test/certification requirements; no scraping, resale of records or bypass of authorization. |

Sources: [Kenya Data Protection Act, 2019](https://odpc.go.ke/wp-content/uploads/2024/02/TheDataProtectionAct__No24of2019.pdf),
[Registration Regulations 2021](https://odpc.go.ke/wp-content/uploads/2024/03/THE-DATA-PROTECTION-REGISTRATION-OF-DATA-CONTROLLERS-AND-DATA-PROCESSORS-REGULATIONS-2021.pdf),
[ODPC registration guidance](https://www.odpc.go.ke/faqs/),
[ODPC rights guidance](https://www.odpc.go.ke/rights-of-a-data-subject/),
and [KRA eTIMS OSCU guide](https://developer.go.ke/apis/KRA-ETIMS-SBX).
Verify the actual applicability with the deploying organization and counsel;
these sources describe obligations, not proof of Victor's compliance.

## Data inventory and proposed handling

| Data class | Needed only after authorization | Required treatment before release |
| --- | --- | --- |
| API/proxy credentials, bearer and OSCU communication keys | Authentication only | Secret store; never in logs, frontend, raw backup export or public links. Separate scopes/contexts and rotation. |
| Taxpayer identifiers, branch/device, invoices and declarations | Approved operation only | Minimize and authorize per purpose. No raw real data in test fixtures, metrics, screenshots or Git. |
| Consent, authority and audit evidence | Proof of approved action | Restricted purpose-bound evidence. Digest values may still be linkable personal data; do not label them anonymous. |
| Mutation reservation/outcome | Replay and reconciliation | Durable limited state, external evidence, reviewed retention; do not delete unresolved effects to make retry possible. |
| Monitoring | Operational availability | Low-cardinality status and timing, no taxpayer/user IDs, payloads or keys. Distinguish local liveness and actual provider readiness. |
| Recovery copies | Recovery within approved retention | Independent encrypted backups, key recovery, access controls, verified restore and secure deletion. Temporary fixture artifacts are not long-term backups. |

Actual retention intervals, subprocessors, storage geography, access
review ownership, independent backup location, and controller/processor
contracts remain unresolved. Keep actual record processing denied.

## Incident response

For suspected credentials or data exposure: stop affected ingress and
dispatch; revoke/rotate affected keys and sessions through approved operator
channels; preserve minimal evidence, identify affected records and
recipients, and determine applicable reporting obligations with the
controller, security lead and counsel.

Under section 43, if unauthorized access/acquisition presents a real risk
of harm, a controller must notify the Data Commissioner promptly and
within 72 hours of awareness; if late, document why. The processor must
notify its controller promptly, within 48 hours where reasonably practicable.
Assess appropriate notification to affected people and preserve the breach
record. Use the [official ODPC breach reporting portal](https://odpc.go.ke/report-a-data-breach/)
only with required authority and legally reviewed facts. No notification
is warranted by a synthetic fixture or intentionally rejected mock request.

After containment, reconcile actual effects and current authority before
restoring writes, independently review the incident and corrective actions,
and test safe recovery. Do not erase security/audit evidence to reset a
service. These requirements must be rehearsed with a named operational
owner before release.

## Product wording

Say only what was observed: a mock lookup, an authorized provider lookup,
an accepted/rejected operation according to a verified contract, or an
unknown outcome. Do not advertise verified identity, tax compliance,
certified invoicing, or government approval on the basis of a PIN response,
a generic success code, the README, or an offline fixture.
