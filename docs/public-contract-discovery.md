# Public KRA contract discovery (December 28, 2026)

All 22 catalog detail pages were located on the official portal. Factual endpoint and field metadata are recorded as **observations**, not verified live contracts. No sample credentials, bearer tokens or taxpayer records were copied into the repository.

| Service | Official documentation | Sandbox path or pattern |
|---|---|---|
| authorization | [KRA](<https://developer.go.ke/apis/Authorization>) | GET /v1/token/generate?grant_type=client_credentials |
| pin-checker-by-pin | [KRA](<https://developer.go.ke/apis/PIN_Validation_by_PIN>) | POST /checker/v1/pinbypin |
| pin-checker-by-id | [KRA](<https://developer.go.ke/apis/DTD_PINChecker>) | POST /checker/v1/pin |
| fetch-taxpayer-obligations | [KRA](<https://developer.go.ke/apis/TaxPayer_Tax_Obligations_Fetcher>) | POST /dtd/checker/v1/obligation |
| know-kra-tax-service-office | [KRA](<https://developer.go.ke/apis/SUC-iTax-USSD_Know_Your_Station>) | POST /dtd/checker/v1/station |
| tax-compliance-certificate-application | [KRA](<https://developer.go.ke/apis/TCC_Application>) | POST /application/v1/tcc |
| tax-compliance-certificate-checker | [KRA](<https://developer.go.ke/apis/KRA-TCC-Validation-Sbx>) | POST /v1/kra-tcc/validate |
| vat-exemption-checker | [KRA](<https://developer.go.ke/apis/VAT_Exemption_checker>) | POST /checker/v1/vatexemption |
| it-exemption-checker | [KRA](<https://developer.go.ke/apis/IT-Exemption-checker>) | POST /checker/v1/itexemption |
| nil-return-filing | [KRA](<https://developer.go.ke/apis/iTax_NIL_Return>) | POST /dtd/return/v1/nil |
| tot-return-filing | [KRA](<https://developer.go.ke/apis/TOT_Return_Filing>) | POST /filing/v1/tot/paymentregistration |
| income-tax-withholding-prn-generation | [KRA](<https://developer.go.ke/apis/IT_Withholding>) | POST /generate/v1/prn/whtit |
| vat-withholding-prn-generation | [KRA](<https://developer.go.ke/apis/VAT_Withholding>) | POST /generate/v1/prn/whtvat |
| rental-withholding-prn-generation | [KRA](<https://developer.go.ke/apis/Rental_Withholding>) | POST /generate/v1/prn/whtrental |
| excise-license-checker-by-pin | [KRA](<https://developer.go.ke/apis/DTD_ExciseLicenseCheckerByPin>) | POST /checker/v1/ExciseLicenseByPin |
| excise-license-checker-by-certificate-number | [KRA](<https://developer.go.ke/apis/DTD_ExciseLicenseCheckerByNumber>) | POST /checker/v1/ExciseLicenseByNum |
| customs-declaration-status-checker | [KRA](<https://developer.go.ke/apis/CBC_SimpleDeclarationChecker>) | POST /checker/v1/simple/declaration |
| customs-tax-calculator | [KRA](<https://developer.go.ke/apis/CustomsTaxCalculator>) | POST /api/v1/taxCalculator/searchByHSCode<br>POST /api/v1/taxCalculator/searchByDesc<br>GET /api/v1/taxCalculator/details<br>POST /api/v1/taxCalculator/calculate |
| import-certificate-checker-by-pin | [KRA](<https://developer.go.ke/apis/KRA_Import_Certificate_Checker_By_Pin>) | POST /cbc/checker/v1/importcertificate/pin |
| import-certificate-checker-by-cert-number | [KRA](<https://developer.go.ke/apis/KRA_Import_Certificate_Checker_By_Number>) | POST /cbc/checker/v1/importcertificate/num |
| invoice-checker | [KRA](<https://developer.go.ke/apis/Invoice-Checker>) | POST /checker/v1/invoice |
| etims-oscu-integrator-automated-testing | [KRA](<https://developer.go.ke/apis/KRA-ETIMS-SBX>) | /etims-oscu/api/v1/{service} |

## Important discrepancies and gates

- VAT exemption: public documentation shows /checker/v1/vatexemption while the previously supplied request mapping says /dtd/checker/v1/vatexemption. Retain the old inventory as historical evidence only; do not enable either until confirmed.
- TCC application official page mixes TCC and NIL-filing prose; clarify result semantics and fields with KRA before enabling.
- Customs calculator is a suite of four distinct POST/GET routes and OSCU a collection of operations, not single generic mappings.
- GavaConnect automated testing and ordinary OSCU simulation require different contexts and prefixes. Do not reuse credentials.
- Numeric response codes listed in the inventory are observed examples, not a normalized success/error decision table.
- All taxpayer routes remain blocked until full request/response schemas, approved scoped credentials, authenticated taxpayer authority, real sandbox evidence and operational/certification gates are met.
