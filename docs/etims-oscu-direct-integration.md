# OSCU automated-testing inventory and fixture adapters

The supplied 23-operation manifest describes an OSCU-related API collection at the GavaConnect automated-testing prefix. The [official developer guide](https://developer.go.ke/apis/KRA-ETIMS-SBX) explicitly distinguishes this prefix from the ordinary simulation endpoint under etims-api-sbx.kra.go.ke and from production. Test-engine context/credentials must not be reused across those environments. No real provider operation is enabled by this repository.

The packaged manifest and OpenAPI inventory are transcriptions, not certified schemas. The known malformed example property `isr ccCd` stays unresolved. Confirm that field with KRA before adding a validated model; do not silently infer its meaning. Mutability classifications are provisional. All fixture SDKs reject default/live networking or use closure-only synthetic transport, and do not automatically replay uncertain writes.

Use the [offline validation runbook](oscu-sandbox-validation-runbook.md) and actual official [eTIMS integration requirements](https://www.kra.go.ke/business/etims-electronic-tax-invoice-management-system/learn-about-etims/etims-system-to-system-integration) for future authorized sandbox acceptance.
