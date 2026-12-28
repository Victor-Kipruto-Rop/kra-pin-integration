// Stable proxy service identifiers, not upstream paths.
pub const SERVICES: &[(&str, bool)] = &[
    ("authorization", false),
    ("pin-checker-by-pin", false),
    ("pin-checker-by-id", false),
    ("fetch-taxpayer-obligations", false),
    ("know-kra-tax-service-office", false),
    ("tax-compliance-certificate-application", true),
    ("tax-compliance-certificate-checker", false),
    ("vat-exemption-checker", false),
    ("it-exemption-checker", false),
    ("nil-return-filing", true),
    ("tot-return-filing", true),
    ("income-tax-withholding-prn-generation", true),
    ("vat-withholding-prn-generation", true),
    ("rental-withholding-prn-generation", true),
    ("excise-license-checker-by-pin", false),
    ("excise-license-checker-by-certificate-number", false),
    ("customs-declaration-status-checker", false),
    ("customs-tax-calculator", false),
    ("import-certificate-checker-by-pin", false),
    ("import-certificate-checker-by-cert-number", false),
    ("invoice-checker", false),
    ("etims-oscu-integrator-automated-testing", true),
];

pub fn mutates(service: &str) -> Option<bool> {
    SERVICES
        .iter()
        .find(|(id, _)| *id == service)
        .map(|(_, value)| *value)
}
