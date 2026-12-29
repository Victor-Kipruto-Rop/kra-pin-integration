<?php
declare(strict_types=1);

namespace KraPin;

use RuntimeException;

/** Server-side client for KRA direct eTIMS OSCU sandbox operations. */
final class DirectOscuClient
{
    private const TOKEN_URL = 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials';
    private const API_BASE = 'https://sbx.kra.go.ke/etims-oscu/api/v1';
    private const MAX_RESPONSE_BYTES = 1048576;
    private const MAX_TOKEN_RESPONSE_BYTES = 16384;
    private const MAX_TOKEN_BYTES = 4096;
    private const MAX_TTL_SECONDS = 86400;
    private const REFRESH_MARGIN_SECONDS = 60;
    private array $operations = [];
    private ?string $accessToken = null;
    private int $tokenExpiresAt = 0;

    /** @param callable|null $transport Synthetic transport: fn(url, headers, body, timeout, method): array{status:int,body:string} */
    public function __construct(
        private readonly string $consumerKey,
        private readonly string $consumerSecret,
        private readonly string $appId,
        private readonly int $timeoutSeconds = 20,
        private readonly mixed $transport = null,
    ) {
        if ($consumerKey === '' || $consumerSecret === '' || $appId === '') {
            throw new RuntimeException('OSCU consumer credentials and app ID are required');
        }
        if (!is_callable($this->transport)) throw new RuntimeException('Explicit synthetic OSCU transport required');
        if ($timeoutSeconds < 1) throw new RuntimeException('timeout must be positive');
        $manifest = json_decode((string) file_get_contents(__DIR__ . '/etims_oscu_endpoints.json'), true, 512, JSON_THROW_ON_ERROR);
        foreach ($manifest['operations'] as $operation) $this->operations[$operation['id']] = $operation;
    }

    public function operationCount(): int { return count($this->operations); }

    /** @param array<string,mixed> $payload @param array<string,string> $tenantContext */
    public function invoke(string $operationId, array $payload, array $tenantContext = [], bool $confirmMutation = false): mixed
    {
        $operation = $this->operations[$operationId] ?? null;
        if ($operation === null) throw new RuntimeException('Unknown OSCU operation ID');
        if (($operation['mutates'] ?? false) && !$confirmMutation) {
            throw new RuntimeException('Operation may mutate KRA state; explicit confirmation required');
        }
        $headers = [
            'apigee_app_id' => $this->appId,
            'Accept' => 'application/json',
            'Content-Type' => 'application/json',
        ];
        foreach ($operation['headers'] as $name) {
            if ($name === 'apigee_app_id') continue;
            if (empty($tenantContext[$name])) throw new RuntimeException('Missing required OSCU context: ' . $name);
            $headers[$name] = $tenantContext[$name];
        }
        $headers['Authorization'] = 'Bearer ' . $this->accessToken();
        $encoded = json_encode($payload, JSON_THROW_ON_ERROR);
        try {
            $response = $this->request(self::API_BASE . $operation['path'], $headers, $encoded, $operation['method']);
        } catch (\Throwable $error) {
            if ($operation['mutates']) {
                throw new OscuUnknownOutcomeException('KRA OSCU request outcome is unknown; reconcile before resubmitting', 0, $error);
            }
            throw new RuntimeException('Could not reach KRA OSCU', 0, $error);
        }
        if ($response['status'] === 401) { $this->accessToken = null; $this->tokenExpiresAt = 0; }
        if ($response['status'] < 200 || $response['status'] >= 300) {
            if ($operation['mutates'] ?? false) {
                throw new OscuUnknownOutcomeException('KRA OSCU returned a non-success status; reconcile before resubmitting');
            }
            throw new RuntimeException('KRA OSCU rejected request (HTTP ' . $response['status'] . ')');
        }
        if (trim($response['body']) === '') {
            if ($operation['mutates'] ?? false) {
                throw new OscuUnknownOutcomeException('KRA OSCU returned an empty response; reconcile before resubmitting');
            }
            throw new RuntimeException('KRA OSCU returned an empty synthetic response');
        }
        try {
            $decoded = self::decodeStrict($response['body']);
            // No authoritative response schema was supplied. At minimum require a
            // JSON object; scalars, null and arrays are not acceptance evidence.
            if (!$decoded instanceof \stdClass) {
                throw new RuntimeException('Unexpected synthetic response shape');
            }
            return json_decode($response['body'], true, 32, JSON_THROW_ON_ERROR);
        } catch (\Throwable $error) {
            if ($operation['mutates'] ?? false) {
                throw new OscuUnknownOutcomeException('KRA OSCU returned an invalid response; reconcile before resubmitting', 0, $error);
            }
            throw new RuntimeException('KRA OSCU returned invalid synthetic JSON content', 0, $error);
        }
    }

    private function accessToken(): string
    {
        if ($this->accessToken !== null && hrtime(true) < $this->tokenExpiresAt - self::REFRESH_MARGIN_SECONDS * 1_000_000_000) {
            return $this->accessToken;
        }
        // Never fall back to stale data after the refresh is attempted.
        $this->accessToken = null;
        $this->tokenExpiresAt = 0;
        $basic = base64_encode($this->consumerKey . ':' . $this->consumerSecret);
        $started = hrtime(true); // Conservative monotonic expiry: includes time spent obtaining the token.
        try {
            $response = $this->request(self::TOKEN_URL, [
                'Authorization' => 'Basic ' . $basic,
                'Accept' => 'application/json',
            ], null, 'GET');
            if ($response['status'] !== 200
                || strlen($response['body']) > self::MAX_TOKEN_RESPONSE_BYTES) {
                throw new RuntimeException('Synthetic token request failed');
            }
            $body = self::decodeStrict($response['body']);
            if (!$body instanceof \stdClass) throw new RuntimeException('Invalid synthetic OSCU token response');
            $token = $body->access_token ?? null;
            $ttl = $body->expires_in ?? null;
            if (is_string($ttl) && preg_match('/^[1-9][0-9]{0,4}$/D', $ttl)) $ttl = (int)$ttl;
            if (!is_string($token) || $token === '' || strlen($token) > self::MAX_TOKEN_BYTES
                || !preg_match('#^[A-Za-z0-9._~+/-]+=*$#D', $token)
                || !is_int($ttl) || $ttl < 1 || $ttl > self::MAX_TTL_SECONDS
                || $started + $ttl * 1_000_000_000 <= hrtime(true)) {
                throw new RuntimeException('Invalid synthetic OSCU token response');
            }
            $this->accessToken = $token;
            $this->tokenExpiresAt = $started + $ttl * 1_000_000_000;
            return $token;
        } catch (\Throwable) {
            // Do not report raw token response, credentials or callback exception.
            throw new RuntimeException('KRA OSCU authentication failed');
        }
    }

    /** PHP's native decoder silently accepts duplicate keys; reject raw ambiguity. */
    private static function decodeStrict(string $raw): mixed
    {
        $value = json_decode($raw, false, 32, JSON_THROW_ON_ERROR);
        $offset = 0;
        self::scanValue($raw, $offset);
        return $value;
    }

    private static function whitespace(string $raw, int &$offset): void
    {
        while ($offset < strlen($raw) && str_contains(" \r\n\t", $raw[$offset])) $offset++;
    }

    private static function scanString(string $raw, int &$offset): string
    {
        $start = $offset++;
        while ($offset < strlen($raw)) {
            $character = $raw[$offset++];
            if ($character === '\\') $offset++;
            elseif ($character === '"') return substr($raw, $start, $offset - $start);
        }
        throw new RuntimeException('Invalid synthetic JSON string');
    }

    private static function scanValue(string $raw, int &$offset): void
    {
        self::whitespace($raw, $offset);
        $character = $raw[$offset] ?? '';
        if ($character === '{') {
            $offset++;
            self::whitespace($raw, $offset);
            if (($raw[$offset] ?? '') === '}') { $offset++; return; }
            $seen = [];
            while (true) {
                self::whitespace($raw, $offset);
                if (($raw[$offset] ?? '') !== '"') throw new RuntimeException('Invalid synthetic JSON member');
                $key = ':' . json_decode(self::scanString($raw, $offset), true, 32, JSON_THROW_ON_ERROR);
                if (isset($seen[$key])) throw new RuntimeException('Duplicate synthetic JSON member');
                $seen[$key] = true;
                self::whitespace($raw, $offset);
                if (($raw[$offset++] ?? '') !== ':') throw new RuntimeException('Invalid synthetic JSON member');
                self::scanValue($raw, $offset);
                self::whitespace($raw, $offset);
                $next = $raw[$offset++] ?? '';
                if ($next === '}') return;
                if ($next !== ',') throw new RuntimeException('Invalid synthetic JSON object');
            }
        }
        if ($character === '[') {
            $offset++;
            self::whitespace($raw, $offset);
            if (($raw[$offset] ?? '') === ']') { $offset++; return; }
            while (true) {
                self::scanValue($raw, $offset);
                self::whitespace($raw, $offset);
                $next = $raw[$offset++] ?? '';
                if ($next === ']') return;
                if ($next !== ',') throw new RuntimeException('Invalid synthetic JSON array');
            }
        }
        if ($character === '"') { self::scanString($raw, $offset); return; }
        // Syntax already validated by json_decode. Consume the primitive.
        $start = $offset;
        while ($offset < strlen($raw) && !str_contains(" \r\n\t,]}", $raw[$offset])) $offset++;
        if ($offset === $start) throw new RuntimeException('Invalid synthetic JSON value');
        $primitive = json_decode(substr($raw, $start, $offset - $start), false, 32, JSON_THROW_ON_ERROR);
        if (is_float($primitive) && !is_finite($primitive)) throw new RuntimeException('Invalid synthetic JSON number');
    }

    private function request(string $url, array $headers, ?string $body, string $method): array
    {
        if (!is_callable($this->transport)) throw new RuntimeException('Explicit synthetic OSCU transport required');
        if (!in_array($method, ['GET','POST'], true)) throw new RuntimeException('Unsupported synthetic fixture method');
        $response = ($this->transport)($url, $headers, $body, $this->timeoutSeconds, $method);
        if (!is_array($response) || !is_int($response['status'] ?? null)
            || $response['status'] < 100 || $response['status'] > 599
            || !is_string($response['body'] ?? null) || strlen($response['body']) > self::MAX_RESPONSE_BYTES) {
            throw new RuntimeException('Invalid or oversized OSCU fixture response');
        }
        return $response;
    }
}

final class OscuUnknownOutcomeException extends RuntimeException {}
