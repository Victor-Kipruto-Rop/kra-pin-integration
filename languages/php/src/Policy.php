<?php
declare(strict_types=1);
namespace KraPin;

final class Policy {
    public const SERVICES = [
        'authorization', 'pin-checker-by-pin', 'pin-checker-by-id', 'fetch-taxpayer-obligations',
        'know-kra-tax-service-office', 'tax-compliance-certificate-application',
        'tax-compliance-certificate-checker', 'vat-exemption-checker', 'it-exemption-checker',
        'nil-return-filing', 'tot-return-filing', 'income-tax-withholding-prn-generation',
        'vat-withholding-prn-generation', 'rental-withholding-prn-generation',
        'excise-license-checker-by-pin', 'excise-license-checker-by-certificate-number',
        'customs-declaration-status-checker', 'customs-tax-calculator', 'import-certificate-checker-by-pin',
        'import-certificate-checker-by-cert-number', 'invoice-checker', 'etims-oscu-integrator-automated-testing',
    ];
    public const MUTATING = [
        'tax-compliance-certificate-application', 'nil-return-filing', 'tot-return-filing',
        'income-tax-withholding-prn-generation', 'vat-withholding-prn-generation',
        'rental-withholding-prn-generation', 'etims-oscu-integrator-automated-testing',
    ];

    /** @return array<string,list<string>> */
    public static function scopes(string $json): array {
        $decoded = json_decode($json, false, 16, JSON_THROW_ON_ERROR);
        if (!$decoded instanceof \stdClass) throw new \InvalidArgumentException('Invalid scopes');
        $result = [];
        foreach (get_object_vars($decoded) as $digest => $services) {
            if (!preg_match('/^[0-9a-f]{64}$/D', $digest) || !is_array($services) || !$services) {
                throw new \InvalidArgumentException('Invalid scope entry');
            }
            foreach ($services as $service) {
                if (!is_string($service) || !in_array($service, self::SERVICES, true)) {
                    throw new \InvalidArgumentException('Invalid scope service');
                }
            }
            $result[$digest] = $services;
        }
        return $result;
    }

    public static function allows(array $scopes, string $key, string $service): bool {
        return in_array($service, $scopes[hash('sha256', $key)] ?? [], true);
    }

    public static function safePath(mixed $path): bool {
        // No traversal, query, fragments, encoded path segments or alternative hosts.
        return is_string($path) && preg_match('#^/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+$#D', $path) === 1;
    }

    public static function parseObject(string $json): \stdClass {
        $value = json_decode($json, false, 32, JSON_THROW_ON_ERROR);
        if (!$value instanceof \stdClass) throw new \InvalidArgumentException('Expected a JSON object');
        return $value;
    }

    public static function validIdentifier(bool $byId, mixed $identifier, mixed $type): bool {
        return is_string($identifier) && is_string($type)
            && preg_match('/^[A-Za-z]{2}$/D', $type) === 1
            && preg_match($byId ? '/^[A-Za-z0-9]{5,20}$/D' : '/^[AP][0-9]{9}[A-Z]$/D', strtoupper(trim($identifier))) === 1;
    }

    /** Treat only known explicit not-found and complete, matching PIN responses as usable. */
    public static function pinResult(int $status, array $data, bool $byId, string $value): array {
        if ($status === 404 && (string)($data['errorCode'] ?? '') === '30002') {
            return ['found'=>false, 'pin'=>null, 'taxpayer_name'=>null];
        }
        if ($status !== 200 || array_key_exists('errorCode', $data) || array_key_exists('error', $data)) {
            throw new \RuntimeException('Unverified response');
        }
        $record = $data['PINDATA'] ?? $data;
        if (!is_array($record)) throw new \RuntimeException('Unverified response');
        $pin = $record['KRAPIN'] ?? null;
        if (!is_string($pin) || !preg_match('/^[AP][0-9]{9}[A-Z]$/D', $pin) || (!$byId && $pin !== $value)) {
            throw new \RuntimeException('Unverified PIN response');
        }
        // Name is not needed to confirm whether a PIN was found.
        return ['found'=>true, 'pin'=>$pin, 'taxpayer_name'=>null];
    }
}
