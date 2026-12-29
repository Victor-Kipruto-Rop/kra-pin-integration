<?php
declare(strict_types=1);
namespace KraPin;
require_once __DIR__.'/Policy.php';

final class KraService {
    private string $base = 'https://sbx.kra.go.ke';
    private array $servicePaths;
    private array $serviceMethods;

    public function __construct(private string $env, private bool $mock) {
        if ($env !== 'sandbox') throw new \InvalidArgumentException('Production not enabled');
        $this->servicePaths = get_object_vars(Policy::parseObject(getenv('KRA_SERVICE_PATHS_JSON') ?: '{}'));
        $this->serviceMethods = get_object_vars(Policy::parseObject(getenv('KRA_SERVICE_METHODS_JSON') ?: '{}'));
    }

    private function request(string $url, array $headers = [], ?array $payload = null, string $method = 'GET'): array {
        if ($method === 'GET' && $payload !== null) {
            $url .= '?'.http_build_query($payload, '', '&', PHP_QUERY_RFC3986);
        }
        $ch = curl_init($url);
        if ($ch === false) throw new \RuntimeException('Upstream unavailable');
        $raw = '';
        if ($method === 'POST') $headers[] = 'Content-Type: application/json';
        $options = [
            CURLOPT_TIMEOUT=>15, CURLOPT_CONNECTTIMEOUT=>5, CURLOPT_HTTPHEADER=>$headers,
            CURLOPT_CUSTOMREQUEST=>$method, CURLOPT_FOLLOWLOCATION=>false,
            CURLOPT_PROTOCOLS=>CURLPROTO_HTTPS, CURLOPT_SSL_VERIFYPEER=>true, CURLOPT_SSL_VERIFYHOST=>2,
            CURLOPT_WRITEFUNCTION=>static function($handle, string $chunk) use (&$raw): int {
                if (strlen($raw)+strlen($chunk) > 262144) return 0;
                $raw .= $chunk;
                return strlen($chunk);
            },
        ];
        if ($method === 'POST') $options[CURLOPT_POSTFIELDS] = json_encode((object)($payload ?? []), JSON_THROW_ON_ERROR);
        try {
            if (!curl_setopt_array($ch, $options) || curl_exec($ch) === false) {
                throw new \RuntimeException('Upstream unavailable');
            }
            $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        } finally {
            curl_close($ch);
        }
        return [$status, get_object_vars(Policy::parseObject($raw))];
    }

    private function token(string $key, string $secret): string {
        if ($key === '' || $secret === '') throw new \RuntimeException('KRA authorization unavailable');
        [$status, $data] = $this->request($this->base.'/v1/token/generate?grant_type=client_credentials',
            ['Authorization: Basic '.base64_encode($key.':'.$secret)]);
        $token = $data['access_token'] ?? null;
        if ($status !== 200 || !is_string($token) || strlen($token) > 4096 || !preg_match('#^[A-Za-z0-9._~+/=-]+$#D', $token)) {
            throw new \RuntimeException('KRA authorization failed');
        }
        return $token;
    }

    private function notConfigured(): array {
        return [501, ['error'=>['code'=>'service_not_configured','message'=>'No verified KRA endpoint and response contract configured']]];
    }

    public function invokeCatalog(string $service, array $payload): array {
        if (!in_array($service, Policy::SERVICES, true)) return $this->notConfigured();
        if ($this->mock) return [501, ['error'=>['code'=>'mock_service_not_implemented']]];
        $key = getenv('KRA_PIN_CONSUMER_KEY') ?: '';
        $secret = getenv('KRA_PIN_CONSUMER_SECRET') ?: '';
        if ($service === 'authorization') {
            if ($payload) return [422, ['detail'=>'Unexpected authorization payload']];
            $this->token($key, $secret);
            return [200, ['authorized'=>true, 'token_type'=>'Bearer']];
        }
        $path = $this->servicePaths[$service] ?? null;
        if (!Policy::safePath($path)) return $this->notConfigured();
        if (in_array($service, Policy::MUTATING, true)) {
            return [501, ['error'=>['code'=>'writes_disabled','message'=>'Durable idempotency and verified contracts required']]];
        }
        // No taxpayer data leaves this adapter until an official response contract
        // and an independently verified subject-authorization policy are in place.
        return [501, ['error'=>['code'=>'verified_contract_required','message'=>'Verified contract and subject authorization required']]];
    }

    public function verify(bool $byId, string $value, string $type): array {
        if (!Policy::validIdentifier($byId, $value, $type)) throw new \InvalidArgumentException('Invalid identifier');
        if ($this->mock) {
            $found = $byId ? $value === '00000000' : $value === 'A000000000B';
            return ['found'=>$found, 'pin'=>$found ? 'A000000000B' : null, 'taxpayer_name'=>$found ? 'DEMO T*****' : null,
                'environment'=>$this->env, 'mock'=>true, 'raw'=>null];
        }
        throw new \RuntimeException('Live PIN checks require verified contracts and subject authorization');
    }
}
