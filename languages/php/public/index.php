<?php
declare(strict_types=1);
require __DIR__.'/../src/KraService.php';
require_once __DIR__.'/../src/Policy.php';

use KraPin\KraService;
use KraPin\Policy;

header('Content-Type: application/json');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

// Test-only programmatic injection by the separate loopback fixture router.
// No request or environment flag can construct this object in the public entry point.
if (PHP_SAPI === 'cli-server' && isset($fixtureHandler)
    && $fixtureHandler instanceof \KraPin\Fixture\HttpFixture) {
    $fixtureHandler->handle();
}

function reply(int $status, array $body): never {
    http_response_code($status);
    echo json_encode($body, JSON_THROW_ON_ERROR);
    exit;
}
function failConfig(): never {
    reply(503, ['error'=>['code'=>'configuration_unavailable','message'=>'Service configuration is not ready']]);
}

$env = getenv('KRA_ENVIRONMENT') ?: 'sandbox';
$mode = getenv('KRA_MOCK');
if ($mode === false || $mode === '') $mode = 'true';
if ($env !== 'sandbox' || !in_array($mode, ['true','false'], true)) failConfig();
$mock = $mode === 'true';
$keys = array_values(array_filter(array_map('trim', explode(',', getenv('PROXY_API_KEYS') ?: ''))));
if (!$keys || (!$mock && (!(getenv('KRA_PIN_CONSUMER_KEY') ?: '') || !(getenv('KRA_PIN_CONSUMER_SECRET') ?: '')))) failConfig();
try {
    $scopes = Policy::scopes(getenv('PROXY_API_KEY_SCOPES_JSON') ?: '{}');
    foreach ($keys as $candidate) {
        if (!$mock && (strlen($candidate) < 32 || !isset($scopes[hash('sha256', $candidate)]))) failConfig();
    }
} catch (Throwable) {
    failConfig();
}
$path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);
if ($path === '/health' && $_SERVER['REQUEST_METHOD'] === 'GET') {
    reply(200, ['status'=>'ok', 'environment'=>$env, 'mock'=>$mock]);
}
$isCatalog = is_string($path) && preg_match('#^/v1/kra/([a-z0-9-]+)$#D', $path, $match) === 1;
if ($_SERVER['REQUEST_METHOD'] !== 'POST' || (!$isCatalog && !in_array($path, ['/v1/pin/verify','/v1/pin/verify-by-id'], true))) {
    reply(404, ['detail'=>'Not found']);
}
$serviceId = $isCatalog ? $match[1] : ($path === '/v1/pin/verify-by-id' ? 'pin-checker-by-id' : 'pin-checker-by-pin');
if (!in_array($serviceId, Policy::SERVICES, true)) reply(404, ['detail'=>'Unknown KRA service']);
$key = $_SERVER['HTTP_X_API_KEY'] ?? '';
$valid = false;
foreach ($keys as $candidate) {
    if (hash_equals($candidate, $key)) $valid = true;
}
if (!$valid) reply(401, ['detail'=>'Invalid or missing X-API-Key']);
if ((!$mock || $scopes) && !Policy::allows($scopes, $key, $serviceId)) reply(403, ['detail'=>'Service permission denied']);

// Per-host limit. No PII or raw response is persisted. Live production requires a shared limiter.
$rateDir = sys_get_temp_dir().'/kra-pin-rate-private-'.(function_exists('posix_geteuid') ? posix_geteuid() : substr(hash('sha256', __DIR__), 0, 16));
if (!is_dir($rateDir) && !@mkdir($rateDir, 0700) && !is_dir($rateDir)) failConfig();
if (is_link($rateDir) || (fileperms($rateDir) & 0077) !== 0) failConfig();
$ratePath = $rateDir.'/'.hash('sha256', $key);
if (is_link($ratePath)) failConfig();
$rate = @fopen($ratePath, 'c+');
if (!$rate || !flock($rate, LOCK_EX)) failConfig();
$raw = stream_get_contents($rate, 4096);
$times = json_decode($raw ?: '[]', true);
if (!is_array($times)) failConfig();
$now = microtime(true);
$times = array_values(array_filter($times, fn($t) => is_numeric($t) && $now-(float)$t < 60));
if (count($times) >= 30) {
    flock($rate, LOCK_UN);
    fclose($rate);
    header('Retry-After: 60');
    reply(429, ['detail'=>'Rate limit exceeded']);
}
$times[] = $now;
$encoded = json_encode($times, JSON_THROW_ON_ERROR);
if (!ftruncate($rate, 0) || !rewind($rate) || fwrite($rate, $encoded) !== strlen($encoded) || !fflush($rate)) failConfig();
flock($rate, LOCK_UN);
fclose($rate);

$bodyRaw = file_get_contents('php://input', false, null, 0, 65537);
if ($bodyRaw === false) reply(400, ['detail'=>'Unable to read body']);
if (strlen($bodyRaw) > 65536) reply(413, ['detail'=>'Request too large']);
try {
    $body = Policy::parseObject($bodyRaw);
} catch (Throwable) {
    reply(422, ['detail'=>'Invalid JSON object']);
}
if (($body->consent ?? false) !== true) reply(400, ['detail'=>'consent must be true']);
if ($isCatalog) {
    if (!(($body->payload ?? null) instanceof stdClass)) reply(422, ['detail'=>'payload must be a JSON object']);
    $idem = $_SERVER['HTTP_IDEMPOTENCY_KEY'] ?? '';
    if (in_array($serviceId, Policy::MUTATING, true) && !preg_match('/^[!-~]{16,128}$/D', $idem)) {
        reply(400, ['detail'=>'Idempotency-Key (16-128 printable characters) is required']);
    }
    if ($mock) reply(501, ['error'=>['code'=>'mock_service_not_implemented','message'=>'No fabricated catalog result']]);
    if (in_array($serviceId, Policy::MUTATING, true)) {
        reply(501, ['error'=>['code'=>'writes_disabled','message'=>'Durable idempotency and verified KRA contracts are required']]);
    }
    try {
        [$status, $result] = (new KraService($env, false))->invokeCatalog($serviceId, get_object_vars($body->payload));
        reply($status, $result);
    } catch (Throwable) {
        reply(502, ['error'=>['code'=>'upstream_error','message'=>'KRA request failed']]);
    }
}
$byId = $serviceId === 'pin-checker-by-id';
$identifier = $byId ? ($body->taxpayer_id ?? null) : ($body->pin ?? null);
$type = $body->taxpayer_type ?? 'KE';
if (!Policy::validIdentifier($byId, $identifier, $type)) reply(422, ['detail'=>'Invalid identifier format']);
if (!$mock) reply(501, ['error'=>['code'=>'verified_contract_required','message'=>'Verified contract and subject authorization required']]);
try {
    reply(200, (new KraService($env, $mock))->verify($byId, strtoupper(trim($identifier)), strtoupper($type)));
} catch (Throwable) {
    reply(502, ['error'=>['code'=>'upstream_error','message'=>'KRA request failed']]);
}
