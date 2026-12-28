<?php
declare(strict_types=1);

namespace KraPin\Fixture;

use KraPin\Offline\OfflineReview;

require_once __DIR__ . '/ControlPlane.php';

/** Test-only HTTP fixture handler explicitly injected into the normal front controller. */
final class HttpFixture
{
    private const PATHS = [
        '/v1/kra/pin-checker-by-pin' => 'kra:pin-checker-by-pin',
        '/v1/kra/nil-return-filing' => 'kra:nil-return-filing',
    ];
    private const REQUIRED_PAYLOAD = ['subject','branch','device','purpose','value'];
    private const HEX64 = '/^[0-9a-f]{64}$/D';
    private const SYNTHETIC_VALUE = '/^fixture-[a-z0-9-]{1,64}$/D';

    private function __construct(
        private readonly ControlPlane $store,
        private readonly string $port,
        private readonly string $effectPort,
        private readonly string $effectToken,
        private readonly string $hmacKey,
    ) {}

    private static function validPort(mixed $value): bool
    {
        return is_string($value) && preg_match('/^[1-9][0-9]{0,4}$/D', $value) === 1 && (int)$value <= 65535;
    }

    public static function fromEnvironment(): self
    {
        $store = ControlPlane::fromEnvironment();
        $port = getenv('KRA_PHASE3_HTTP_PORT');
        $effectPort = getenv('KRA_PHASE3_EFFECT_PORT');
        $dbPort = getenv('KRA_PHASE3_PORT');
        $key = getenv('KRA_PHASE3_HMAC_KEY');
        $token = getenv('KRA_PHASE3_EFFECT_TOKEN');
        if (getenv('KRA_PHASE3_HTTP') !== '1' || !self::validPort($port) || !self::validPort($effectPort)
            || $port === $effectPort || $port === $dbPort || $effectPort === $dbPort
            || !is_string($key) || preg_match(self::HEX64, $key) !== 1
            || !is_string($token) || preg_match(self::HEX64, $token) !== 1) {
            throw new InvalidInput('HTTP fixture configuration refused');
        }
        $secret = hex2bin($key);
        if ($secret === false) throw new InvalidInput('HTTP fixture configuration refused');
        return new self($store, $port, $effectPort, $token, $secret);
    }

    /** The trusted test router's actual listener must be the configured loopback service. */
    public function allowedRequest(array $server): bool
    {
        return PHP_SAPI === 'cli-server'
            && ($server['REMOTE_ADDR'] ?? null) === '127.0.0.1'
            && (string)($server['SERVER_PORT'] ?? '') === $this->port;
    }

    /** @return array{0: int,1: array,2: array} */
    private static function failure(int $status, string $code, array $headers = []): array
    {
        return [$status, ['error'=>$code], $headers];
    }

    /** @return array{0: int,1: array,2: array} */
    private static function success(string $status): array
    {
        return [200, ['status'=>$status,'mock'=>true], []];
    }

    private function digest(string $domain, string ...$parts): string
    {
        return hash_hmac('sha256', implode("\0", ['kra-http-fixture-v1', $domain, ...$parts]), $this->hmacKey);
    }

    private static function exact(array $object, array $keys): bool
    {
        return count($object) === count($keys) && !array_diff(array_keys($object), $keys);
    }

    /** Transport allows precisely one HTTP request to the fixed loopback synthetic effect sink. */
    private function effect(string $kind): bool
    {
        if (!function_exists('curl_init')) return false;
        $handle = curl_init('http://127.0.0.1:' . $this->effectPort . '/effect');
        if ($handle === false) return false;
        $received = 0;
        try {
            $configured = curl_setopt_array($handle, [
                CURLOPT_POST=>true,
                CURLOPT_POSTFIELDS=>json_encode(['kind'=>$kind], JSON_THROW_ON_ERROR),
                CURLOPT_HTTPHEADER=>['Content-Type: application/json','Authorization: Bearer '.$this->effectToken,'Connection: close'],
                CURLOPT_PROXY=>'',
                CURLOPT_NOPROXY=>'*',
                CURLOPT_PROTOCOLS=>CURLPROTO_HTTP,
                CURLOPT_FOLLOWLOCATION=>false,
                CURLOPT_MAXREDIRS=>0,
                CURLOPT_HTTP_VERSION=>CURL_HTTP_VERSION_1_1,
                CURLOPT_CONNECTTIMEOUT_MS=>2000,
                CURLOPT_TIMEOUT_MS=>3000,
                CURLOPT_FRESH_CONNECT=>true,
                CURLOPT_FORBID_REUSE=>true,
                CURLOPT_WRITEFUNCTION=>static function ($handle, string $chunk) use (&$received): int {
                    $received += strlen($chunk);
                    return $received > 8192 ? 0 : strlen($chunk);
                },
            ]);
            if (!$configured) return false;
            return curl_exec($handle) !== false && (int)curl_getinfo($handle, CURLINFO_RESPONSE_CODE) === 204;
        } catch (\Throwable) {
            return false;
        } finally {
            curl_close($handle);
        }
    }

    /** Testable request processing: all credentials and context are HMACed before DB dispatch. */
    public function process(string $method, string $path, mixed $key, mixed $idempotency, string $raw): array
    {
        if ($method !== 'POST' || !isset(self::PATHS[$path])) return self::failure(404, 'not_found');
        $operation = self::PATHS[$path];
        $write = $path === '/v1/kra/nil-return-filing';
        // The built-in HTTP parser comma-joins repeated headers; the exact regex
        // rejects the resulting value together with missing and invalid credentials.
        if (!is_string($key) || preg_match('/^fixture-key-[0-9a-f]{64}$/D', $key) !== 1) {
            return self::failure(401, 'unauthenticated');
        }
        if (strlen($raw) > 8192) return self::failure(422, 'invalid');
        try {
            $body = get_object_vars(OfflineReview::decode($raw));
        } catch (\Throwable) {
            return self::failure(422, 'invalid');
        }
        if (array_diff(array_keys($body), ['consent','payload'])) return self::failure(422, 'invalid');
        if (!array_key_exists('consent', $body) || $body['consent'] === false) return self::failure(400, 'invalid');
        if (!self::exact($body, ['consent','payload']) || $body['consent'] !== true
            || !$body['payload'] instanceof \stdClass) return self::failure(422, 'invalid');
        $payload = get_object_vars($body['payload']);
        if (!self::exact($payload, self::REQUIRED_PAYLOAD)) return self::failure(422, 'invalid');
        foreach ($payload as $value) {
            if (!is_string($value) || preg_match(self::SYNTHETIC_VALUE, $value) !== 1) {
                return self::failure(422, 'invalid');
            }
        }
        if ($write && (!is_string($idempotency) || preg_match('/^[A-Za-z0-9._:-]{16,128}$/D', $idempotency) !== 1)) {
            return self::failure(400, 'invalid');
        }
        try {
            $dispatch = [
                'action'=>'dispatch',
                'credential'=>$this->digest('credential', $key),
                'operation'=>$operation,
                'context'=>$this->digest('context', $payload['subject'], $payload['branch'], $payload['device']),
                'purpose'=>$this->digest('purpose', $payload['purpose']),
                'idem_key'=>$write ? $this->digest('idem', $idempotency) : null,
                'fingerprint'=>$write ? $this->digest('fingerprint', $payload['subject'], $payload['branch'], $payload['device'], $payload['purpose'], $payload['value']) : null,
                'ticket'=>$write ? $this->digest('ticket', bin2hex(random_bytes(32))) : null,
            ];
            $decision = $this->store->execute(json_encode($dispatch, JSON_THROW_ON_ERROR));
            switch ($decision['decision']) {
                case 'denied': return self::failure(403, 'denied');
                case 'unauthenticated': return self::failure(401, 'unauthenticated');
                case 'rate-limited': return self::failure(429, 'rate_limited', ['Retry-After'=>'60']);
                case 'conflict': return self::failure(409, 'conflict');
                case 'pending':
                case 'unknown':
                case 'reconciled-not-applied': return self::failure(409, 'outcome_unresolved');
                case 'invalid-idempotency': return self::failure(400, 'invalid');
                case 'completed':
                case 'reconciled-applied':
                    return $write ? self::success('fixture_replayed') : self::failure(503, 'unavailable');
                case 'authorized':
                    if ($write) return self::failure(503, 'unavailable');
                    return $this->effect('read') ? self::success('fixture_read') : self::failure(502, 'outcome_unknown');
                case 'reserved':
                    if (!$write) return self::failure(503, 'unavailable');
                    $confirmed = $this->effect('write') && $payload['value'] !== 'fixture-uncertain';
                    $finish = $this->store->execute(json_encode([
                        'action'=>'finish','tenant'=>$decision['tenant'],'operation'=>$operation,
                        'idem_key'=>$dispatch['idem_key'],'ticket'=>$dispatch['ticket'],
                        'state'=>$confirmed ? 'completed' : 'unknown',
                    ], JSON_THROW_ON_ERROR));
                    if (($finish['finished'] ?? null) !== true) return self::failure(503, 'unavailable');
                    return $confirmed ? self::success('fixture_completed') : self::failure(502, 'outcome_unknown');
                default:
                    return self::failure(503, 'unavailable');
            }
        } catch (\Throwable) {
            // A failed database statement/commit is never retried.
            return self::failure(503, 'unavailable');
        }
    }

    /** Only reached through a trusted, programmatic front-controller injection. */
    public function handle(): never
    {
        if (!$this->allowedRequest($_SERVER)) {
            $result = self::failure(404, 'not_found');
        } else {
            // Continue bounded completion even when the HTTP caller disconnects.
            ignore_user_abort(true);
            $path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);
            $raw = file_get_contents('php://input', false, null, 0, 8193);
            $result = $this->process(
                (string)($_SERVER['REQUEST_METHOD'] ?? ''),
                is_string($path) ? $path : '',
                $_SERVER['HTTP_X_API_KEY'] ?? null,
                $_SERVER['HTTP_IDEMPOTENCY_KEY'] ?? null,
                $raw === false ? '' : $raw,
            );
        }
        [$status, $body, $headers] = $result;
        http_response_code($status);
        header('Content-Type: application/json');
        header('Cache-Control: no-store');
        header('X-Content-Type-Options: nosniff');
        foreach ($headers as $name=>$value) header($name . ': ' . $value);
        echo json_encode($body, JSON_THROW_ON_ERROR);
        exit;
    }
}
