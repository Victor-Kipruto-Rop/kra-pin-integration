<?php
declare(strict_types=1);

use KraPin\Fixture\HttpFixture;
use KraPin\Fixture\InvalidInput;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/../fixture/HttpFixture.php';

final class HttpFixtureTest extends TestCase
{
    private const READ = '/v1/kra/pin-checker-by-pin';
    private const WRITE = '/v1/kra/nil-return-filing';
    private array $previous = [];

    protected function setUp(): void
    {
        $values = [
            'KRA_PHASE3_FIXTURE'=>'1','KRA_PHASE3_HOST'=>'127.0.0.1','KRA_PHASE3_PORT'=>'25432',
            'KRA_PHASE3_DATABASE'=>'kra_phase3_fixture','KRA_PHASE3_USER'=>'fixture_dispatch_login',
            'KRA_PHASE3_PASSWORD'=>'synthetic password','KRA_PHASE3_HTTP'=>'1',
            'KRA_PHASE3_HTTP_PORT'=>'25433','KRA_PHASE3_EFFECT_PORT'=>'25434',
            'KRA_PHASE3_HMAC_KEY'=>str_repeat('a',64),'KRA_PHASE3_EFFECT_TOKEN'=>str_repeat('b',64),
        ];
        foreach ($values as $name=>$value) {
            $this->previous[$name] = getenv($name);
            putenv($name . '=' . $value);
        }
    }

    protected function tearDown(): void
    {
        foreach ($this->previous as $name=>$previous) {
            putenv($previous === false ? $name : $name . '=' . $previous);
        }
    }

    public static function malformedRequests(): iterable
    {
        $key = 'fixture-key-' . str_repeat('c',64);
        $idem = '1234567890abcdef';
        $payload = array_fill_keys(['subject','branch','device','purpose','value'], 'fixture-abc');
        $body = json_encode(['consent'=>true,'payload'=>$payload], JSON_THROW_ON_ERROR);
        // Every case terminates before any DB connect/effect.
        yield ['GET', self::READ, $key, null, $body, 404, 'not_found'];
        yield ['POST', '/v1/kra/authorization', $key, null, $body, 404, 'not_found'];
        yield ['POST', self::READ, null, null, $body, 401, 'unauthenticated'];
        yield ['POST', self::READ, 'ordinary-key', null, $body, 401, 'unauthenticated'];
        yield ['POST', self::READ, $key . ', ' . $key, null, $body, 401, 'unauthenticated'];
        yield ['POST', self::READ, $key, null, '{}', 400, 'invalid'];
        yield ['POST', self::READ, $key, null, '{"consent":false}', 400, 'invalid'];
        yield ['POST', self::READ, $key, null, 'null', 422, 'invalid'];
        yield ['POST', self::READ, $key, null, '{"consent":1}', 422, 'invalid'];
        yield ['POST', self::READ, $key, null, '{"consent":true}', 422, 'invalid'];
        yield ['POST', self::READ, $key, null, '{"consent":true,"\u0063onsent":true}', 422, 'invalid'];
        yield ['POST', self::READ, $key, null, json_encode(['consent'=>true,'payload'=>$payload+['extra'=>'fixture-abc']]), 422, 'invalid'];
        yield ['POST', self::READ, $key, null, json_encode(['consent'=>true,'payload'=>array_replace($payload,['subject'=>'actual'])]), 422, 'invalid'];
        yield ['POST', self::READ, $key, null, $body . str_repeat(' ',8193-strlen($body)), 422, 'invalid'];
        yield ['POST', self::WRITE, $key, null, $body, 400, 'invalid'];
        yield ['POST', self::WRITE, $key, 'short', $body, 400, 'invalid'];
        yield ['POST', self::WRITE, $key, $idem . ', ' . $idem, $body, 400, 'invalid'];
    }

    #[DataProvider('malformedRequests')]
    public function testInvalidRequestBeforeDatabase(string $method, string $path, mixed $key, mixed $idem, string $body, int $status, string $error): void
    {
        $handler = HttpFixture::fromEnvironment();
        self::assertSame([$status,['error'=>$error],[]], $handler->process($method,$path,$key,$idem,$body));
    }

    public static function malformedConfiguration(): iterable
    {
        yield ['KRA_PHASE3_HTTP','0'];
        yield ['KRA_PHASE3_HTTP_PORT','25432'];
        yield ['KRA_PHASE3_HTTP_PORT','025433'];
        yield ['KRA_PHASE3_EFFECT_PORT','25433'];
        yield ['KRA_PHASE3_EFFECT_PORT','25432'];
        yield ['KRA_PHASE3_EFFECT_PORT','65536'];
        yield ['KRA_PHASE3_EFFECT_TOKEN','not-hex'];
        yield ['KRA_PHASE3_HMAC_KEY',str_repeat('A',64)];
    }

    #[DataProvider('malformedConfiguration')]
    public function testInvalidConfiguration(string $name, string $value): void
    {
        putenv($name . '=' . $value);
        $this->expectException(InvalidInput::class);
        HttpFixture::fromEnvironment();
    }

    public function testNormalCliCannotActivateHttpHandler(): void
    {
        self::assertFalse(HttpFixture::fromEnvironment()->allowedRequest(['REMOTE_ADDR'=>'127.0.0.1','SERVER_PORT'=>'25433']));
    }
}
