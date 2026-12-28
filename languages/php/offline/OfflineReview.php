<?php
declare(strict_types=1);

namespace KraPin\Offline;

/**
 * Documentation-derived synthetic fixture oracle, not an API, provider client
 * or authorization check. Never imported by the runtime service.
 */
final class InvalidFixture extends \RuntimeException {}

final class OfflineReview
{
    private const MAX_JSON_BYTES = 65536;
    private const VERSION = '2026-12-28.fixture.1';
    private const PROJECTIONS = [
        'fetch-taxpayer-obligations' => 'obligation-list',
        'know-kra-tax-service-office' => 'station',
        'excise-license-checker-by-pin' => 'excise-list',
    ];

    /**
     * PHP json_decode accepts duplicate keys; scan raw member names after
     * syntax/UTF-8 validation to reject duplicates (including escapes).
     */
    public static function decode(string $raw): \stdClass
    {
        if ($raw === '' || strlen($raw) > self::MAX_JSON_BYTES) {
            throw new InvalidFixture('Fixture size');
        }
        try {
            $decoded = json_decode($raw, false, 512, JSON_THROW_ON_ERROR);
            if (!$decoded instanceof \stdClass) throw new InvalidFixture('Object required');
            $offset = 0;
            self::scanValue($raw, $offset);
            self::validateNumbers($decoded);
            return $decoded;
        } catch (\JsonException $error) {
            throw new InvalidFixture('Invalid JSON', 0, $error);
        }
    }

    private static function whitespace(string $raw, int &$offset): void
    {
        while ($offset < strlen($raw) && str_contains(" \r\n\t", $raw[$offset])) $offset++;
    }

    private static function scanString(string $raw, int &$offset): string
    {
        $start = $offset++;
        while ($offset < strlen($raw)) {
            $char = $raw[$offset++];
            if ($char === '\\') {
                $offset++;
            } elseif ($char === '"') {
                return substr($raw, $start, $offset - $start);
            }
        }
        throw new InvalidFixture('Invalid JSON string');
    }

    private static function scanValue(string $raw, int &$offset): void
    {
        self::whitespace($raw, $offset);
        $char = $raw[$offset] ?? '';
        if ($char === '{') {
            $offset++;
            self::whitespace($raw, $offset);
            if (($raw[$offset] ?? '') === '}') { $offset++; return; }
            $members = [];
            while (true) {
                self::whitespace($raw, $offset);
                if (($raw[$offset] ?? '') !== '"') throw new InvalidFixture('Invalid member');
                $key = json_decode(self::scanString($raw, $offset), true, 512, JSON_THROW_ON_ERROR);
                // Prefix avoids PHP converting numeric-string keys to integers.
                $member = ":" . $key;
                if (isset($members[$member])) throw new InvalidFixture('Duplicate JSON member');
                $members[$member] = true;
                self::whitespace($raw, $offset);
                if (($raw[$offset++] ?? '') !== ':') throw new InvalidFixture('Invalid member');
                self::scanValue($raw, $offset);
                self::whitespace($raw, $offset);
                $next = $raw[$offset++] ?? '';
                if ($next === '}') return;
                if ($next !== ',') throw new InvalidFixture('Invalid object');
            }
        }
        if ($char === '[') {
            $offset++;
            self::whitespace($raw, $offset);
            if (($raw[$offset] ?? '') === ']') { $offset++; return; }
            while (true) {
                self::scanValue($raw, $offset);
                self::whitespace($raw, $offset);
                $next = $raw[$offset++] ?? '';
                if ($next === ']') return;
                if ($next !== ',') throw new InvalidFixture('Invalid array');
            }
        }
        if ($char === '"') {
            self::scanString($raw, $offset);
            return;
        }
        // Syntax already checked by json_decode; consume primitive token.
        $start = $offset;
        while ($offset < strlen($raw) && !str_contains(" \r\n\t,]}", $raw[$offset])) $offset++;
        if ($offset === $start) throw new InvalidFixture('Invalid value');
    }

    private static function validateNumbers(mixed $value): void
    {
        if (is_float($value) && !is_finite($value)) throw new InvalidFixture('Non-finite number');
        if (is_array($value) || $value instanceof \stdClass) {
            foreach ($value as $child) self::validateNumbers($child);
        }
    }

    private static function checkSchema(mixed $schema): void
    {
        if ($schema === false) return;
        if (!$schema instanceof \stdClass) throw new InvalidFixture('Unsupported schema');
        $supported = [
            'object' => ['type', 'properties', 'required', 'additionalProperties'],
            'array' => ['type', 'items', 'maxItems'],
            'string' => ['type', 'minLength', 'maxLength', 'pattern', 'enum', 'const'],
        ];
        $kind = $schema->type ?? null;
        if (!is_string($kind) || !isset($supported[$kind]) ||
            array_diff(array_keys(get_object_vars($schema)), $supported[$kind])) {
            throw new InvalidFixture('Unsupported schema');
        }
        if ($kind === 'object') {
            if (($schema->additionalProperties ?? null) !== false ||
                !($schema->properties ?? null) instanceof \stdClass ||
                !is_array($schema->required ?? null)) {
                throw new InvalidFixture('Object schema must be closed');
            }
            foreach ($schema->required as $key) {
                if (!is_string($key) || !property_exists($schema->properties, $key)) {
                    throw new InvalidFixture('Invalid required member');
                }
            }
            foreach ($schema->properties as $child) self::checkSchema($child);
        } elseif ($kind === 'array') {
            if (!is_int($schema->maxItems ?? null) || $schema->maxItems < 0 || !property_exists($schema, 'items')) {
                throw new InvalidFixture('Array schema must be bounded');
            }
            self::checkSchema($schema->items);
        } else {
            foreach (['minLength', 'maxLength'] as $key) {
                if (property_exists($schema, $key) && (!is_int($schema->{$key}) || $schema->{$key} < 0)) {
                    throw new InvalidFixture('Invalid string limit');
                }
            }
            if (property_exists($schema, 'pattern') &&
                (!is_string($schema->pattern) || @preg_match(self::regex($schema->pattern), '') === false)) {
                throw new InvalidFixture('Invalid pattern');
            }
            if (property_exists($schema, 'const') && !is_string($schema->const)) throw new InvalidFixture('Invalid constant');
            if (property_exists($schema, 'enum')) {
                if (!is_array($schema->enum)) throw new InvalidFixture('Invalid enum');
                foreach ($schema->enum as $value) {
                    if (!is_string($value)) throw new InvalidFixture('Invalid enum item');
                }
            }
        }
    }

    private static function regex(string $pattern): string
    {
        return '~\A(?:' . str_replace('~', '\\~', $pattern) . ')\z~uD';
    }

    private static function matches(mixed $value, mixed $schema): bool
    {
        if ($schema === false) return false;
        if ($schema->type === 'object') {
            if (!$value instanceof \stdClass) return false;
            foreach ($schema->required as $key) {
                if (!property_exists($value, $key)) return false;
            }
            foreach ($value as $key => $child) {
                if (!property_exists($schema->properties, (string)$key) ||
                    !self::matches($child, $schema->properties->{$key})) return false;
            }
            return true;
        }
        if ($schema->type === 'array') {
            if (!is_array($value) || count($value) > $schema->maxItems) return false;
            foreach ($value as $child) if (!self::matches($child, $schema->items)) return false;
            return true;
        }
        if ($schema->type !== 'string' || !is_string($value)) return false;
        $length = preg_match_all('/./us', $value);
        if ($length === false || $length < ($schema->minLength ?? 0) ||
            $length > ($schema->maxLength ?? 65536) ||
            preg_match('/(*UCP)\A\s*\z/uD', $value) === 1 ||
            preg_match('/[\x{0000}-\x{001F}\x{007F}-\x{009F}]/u', $value) !== 0) {
            return false;
        }
        return (!property_exists($schema, 'pattern') || preg_match(self::regex($schema->pattern), $value) === 1)
            && (!property_exists($schema, 'enum') || in_array($value, $schema->enum, true))
            && (!property_exists($schema, 'const') || $value === $schema->const);
    }

    /** @return array<string,\stdClass> */
    public static function loadRegistry(): array
    {
        $raw = file_get_contents(__DIR__ . '/../../../contracts/phase2-contract-review.json');
        if ($raw === false) throw new InvalidFixture('Registry unavailable');
        $registry = self::decode($raw);
        if (($registry->version ?? null) !== self::VERSION || !is_array($registry->services ?? null)) {
            throw new InvalidFixture('Unrecognized registry version');
        }
        $services = [];
        $reviewed = [];
        foreach ($registry->services as $service) {
            $id = $service->id ?? null;
            if (!is_string($id) || isset($services[$id]) || ($service->live_enabled ?? null) !== false) {
                throw new InvalidFixture('Unsafe registry');
            }
            if (($service->review_status ?? null) === 'example_shape_testable') {
                if (!isset(self::PROJECTIONS[$id]) || ($service->projection ?? null) !== self::PROJECTIONS[$id] ||
                    !property_exists($service, 'request') || !property_exists($service, 'response')) {
                    throw new InvalidFixture('Incomplete fixture');
                }
                foreach (['request', 'response', 'negative_response'] as $field) {
                    if (property_exists($service, $field)) self::checkSchema($service->{$field});
                }
                $reviewed[$id] = true;
            }
            $services[$id] = $service;
        }
        if (count($services) !== 22 || array_diff_key(self::PROJECTIONS, $reviewed)) throw new InvalidFixture('Incomplete registry');
        return $services;
    }

    public static function evaluate(string $serviceId, string $request, mixed $status, string $response): array
    {
        $service = self::loadRegistry()[$serviceId] ?? null;
        if ($service === null || $service->review_status !== 'example_shape_testable') {
            return self::outcome('contract_unreviewed');
        }
        try {
            $req = self::decode($request);
            if (!self::matches($req, $service->request)) throw new InvalidFixture('Request schema mismatch');
        } catch (InvalidFixture) {
            return self::outcome('invalid_request');
        }
        try {
            if ($status !== 200) throw new InvalidFixture('Unknown HTTP outcome');
            $body = self::decode($response);
            if (property_exists($service, 'negative_response') && self::matches($body, $service->negative_response)) {
                return self::outcome('documented_negative_example');
            }
            if (!self::matches($body, $service->response)) throw new InvalidFixture('Response schema mismatch');
            $data = match ($service->projection) {
                'obligation-list' => self::obligations($body),
                'station' => self::station($req, $body),
                'excise-list' => self::excise($req, $body),
                default => throw new InvalidFixture('Unsupported projection'),
            };
        } catch (InvalidFixture) {
            return self::outcome('unrecognized_response');
        }
        return self::outcome('documented_positive_example') + ['data' => $data];
    }

    private static function outcome(string $outcome): array
    {
        return ['outcome' => $outcome, 'synthetic' => true];
    }

    private static function obligations(\stdClass $body): array
    {
        $ids = [];
        $result = [];
        foreach ($body->ObligationsList as $item) {
            $key = ':' . $item->obligationId;
            if (isset($ids[$key])) throw new InvalidFixture('Duplicate obligation');
            $ids[$key] = true;
            $result[] = ['id' => $item->obligationId, 'name' => $item->obligationName, 'type' => $item->obligationType];
        }
        return ['obligations' => $result, 'subject_echo_verified' => false];
    }

    private static function station(\stdClass $req, \stdClass $body): array
    {
        if ($body->STATIONDATA->kraPin !== $req->kraPin) throw new InvalidFixture('Subject mismatch');
        return ['station_name' => $body->STATIONDATA->stationName, 'subject_echo_verified' => true];
    }

    private static function excise(\stdClass $req, \stdClass $body): array
    {
        if ($body->PIN_Details->PINNo !== $req->PINNo) throw new InvalidFixture('Subject mismatch');
        $ids = [];
        $result = [];
        foreach ($body->ExciseLicenceDetails as $item) {
            $key = ':' . $item->ExciseLicenceNo;
            if (isset($ids[$key])) throw new InvalidFixture('Duplicate licence');
            $ids[$key] = true;
            [$day, $month, $year] = explode('/', $item->DateOfIssue);
            if (!checkdate((int)$month, (int)$day, (int)$year)) throw new InvalidFixture('Invalid date');
            $result[] = [
                'class_of_goods' => $item->ClassOfGoods,
                'issue_date' => $year . '-' . $month . '-' . $day,
                'small_brewer' => $item->isSmallBrewer === 'Y',
            ];
        }
        return ['licence_records' => $result, 'subject_echo_verified' => true];
    }
}
