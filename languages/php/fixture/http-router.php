<?php
declare(strict_types=1);

// This router is deliberately outside the public document root and omitted
// from the public image. Environment flags alone cannot activate public routes.
ini_set('display_errors', '0');
ini_set('log_errors', '0');
require_once __DIR__ . '/HttpFixture.php';

if (PHP_SAPI !== 'cli-server') exit(1);
try {
    $fixtureHandler = \KraPin\Fixture\HttpFixture::fromEnvironment();
    if (!$fixtureHandler->allowedRequest($_SERVER)) throw new \RuntimeException('Fixture listener refused');
} catch (Throwable) {
    http_response_code(503);
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    echo '{"error":"unavailable"}';
    exit;
}
require __DIR__ . '/../public/index.php';
