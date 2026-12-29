<?php
declare(strict_types=1);
use PHPUnit\Framework\TestCase;
use KraPin\Policy;
use KraPin\KraService;

final class PolicyTest extends TestCase {
    public function testScopeIsolation(): void {
        $key = 'fixture-key';
        $scopes = Policy::scopes(json_encode([hash('sha256', $key)=>['authorization']], JSON_THROW_ON_ERROR));
        self::assertTrue(Policy::allows($scopes, $key, 'authorization'));
        self::assertFalse(Policy::allows($scopes, $key, 'pin-checker-by-id'));
        self::assertFalse(Policy::allows($scopes, 'wrong-key', 'authorization'));
    }

    public function testMalformedScopeFailsClosed(): void {
        $this->expectException(InvalidArgumentException::class);
        Policy::scopes('{"bad":["authorization"]}');
    }

    public function testCatalogWriteCannotReachUpstreamDespiteMapping(): void {
        putenv('KRA_SERVICE_PATHS_JSON={"nil-return-filing":"/fixture"}');
        try {
            [$status,$data] = (new KraService('sandbox',false))->invokeCatalog('nil-return-filing',[]);
            self::assertSame(501,$status);
            self::assertSame('writes_disabled',$data['error']['code']);
        } finally {
            putenv('KRA_SERVICE_PATHS_JSON');
        }
    }

    public function testReadCannotReachUpstreamDespiteMapping(): void {
        putenv('KRA_SERVICE_PATHS_JSON={"pin-checker-by-pin":"/fixture"}');
        try {
            [$status,$data] = (new KraService('sandbox',false))->invokeCatalog('pin-checker-by-pin',[]);
            self::assertSame(501,$status);
            self::assertSame('verified_contract_required',$data['error']['code']);
        } finally {
            putenv('KRA_SERVICE_PATHS_JSON');
        }
    }

    public function testProductionConfigurationBlocked(): void {
        $this->expectException(InvalidArgumentException::class);
        new KraService('production',false);
    }

    public function testJsonArrayNotObject(): void {
        $this->expectException(InvalidArgumentException::class);
        Policy::parseObject('[]');
    }

    public function testPinSuccessRequiresValidMatchingPin(): void {
        $this->expectException(RuntimeException::class);
        Policy::pinResult(200,['PINDATA'=>['message'=>'not a record']],false,'A000000000B');
    }

    public function testPinResponseDoesNotExposeName(): void {
        $response = Policy::pinResult(200,['PINDATA'=>['KRAPIN'=>'A000000000B','Name'=>'fixture']],false,'A000000000B');
        self::assertTrue($response['found']);
        self::assertNull($response['taxpayer_name']);
    }

    public function testPathControls(): void {
        foreach (['//other','/../secret','/path?x=y','/path%2fextra'] as $path) self::assertFalse(Policy::safePath($path));
        self::assertTrue(Policy::safePath('/fixture/sub-path'));
    }
}
