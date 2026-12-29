<?php
declare(strict_types=1);

use KraPin\Fixture\ControlPlane;
use KraPin\Fixture\InvalidInput;

ini_set('display_errors', '0');
ini_set('log_errors', '0');
require_once __DIR__ . '/ControlPlane.php';

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}
function output(array $response): void {
    fwrite(STDOUT, json_encode($response, JSON_THROW_ON_ERROR) . "\n");
    fflush(STDOUT);
}
try {
    $fixture = ControlPlane::fromEnvironment();
} catch (InvalidInput) {
    output(['error'=>'invalid']);
    exit(1);
} catch (Throwable) {
    output(['error'=>'unavailable']);
    exit(1);
}
while (($line = fgets(STDIN, ControlPlane::MAX_LINE + 2)) !== false) {
    if (strlen($line) > ControlPlane::MAX_LINE + 1 || !str_ends_with($line, "\n")) {
        // No prefix of an oversized input is processed. Drain to its delimiter.
        while (!str_ends_with($line, "\n") && ($line = fgets(STDIN, ControlPlane::MAX_LINE + 2)) !== false) {}
        output(['error'=>'invalid']);
        continue;
    }
    try {
        output($fixture->execute(substr($line, 0, -1)));
    } catch (InvalidInput) {
        output(['error'=>'invalid']);
    } catch (Throwable) {
        output(['error'=>'unavailable']);
        exit(1);
    }
}
