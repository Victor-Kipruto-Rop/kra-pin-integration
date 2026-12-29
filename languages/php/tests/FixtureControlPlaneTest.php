<?php
declare(strict_types=1);

use KraPin\Fixture\ControlPlane;
use KraPin\Fixture\InvalidInput;
use KraPin\Fixture\Unavailable;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/../fixture/ControlPlane.php';

final class FixtureControlPlaneTest extends TestCase
{
    private const CONFIG = [
        'KRA_PHASE3_FIXTURE'=>'1','KRA_PHASE3_HOST'=>'127.0.0.1','KRA_PHASE3_PORT'=>'25432',
        'KRA_PHASE3_DATABASE'=>'kra_phase3_fixture','KRA_PHASE3_USER'=>'fixture_dispatch_login',
        'KRA_PHASE3_PASSWORD'=>'synthetic fixture password',
    ];

    private static function readInput(): array
    {
        return ['action'=>'dispatch','credential'=>str_repeat('a',64),'operation'=>'kra:pin-checker-by-pin',
            'context'=>str_repeat('b',64),'purpose'=>str_repeat('c',64),
            'idem_key'=>null,'fingerprint'=>null,'ticket'=>null];
    }

    public function testReadAndWriteParameters(): void
    {
        $read = self::readInput();
        self::assertSame($read, ControlPlane::decodeInput(json_encode($read, JSON_THROW_ON_ERROR)));
        $write = array_replace($read, ['operation'=>'oscu:save-sale','idem_key'=>str_repeat('d',64),
            'fingerprint'=>str_repeat('e',64),'ticket'=>str_repeat('f',64)]);
        self::assertSame($write, ControlPlane::decodeInput(json_encode($write, JSON_THROW_ON_ERROR)));
        $finish = ['action'=>'finish','tenant'=>str_repeat('1',64),'operation'=>'oscu:save-sale',
            'idem_key'=>str_repeat('2',64),'ticket'=>str_repeat('3',64),'state'=>'unknown'];
        self::assertSame($finish, ControlPlane::decodeInput(json_encode($finish, JSON_THROW_ON_ERROR)));
        self::assertInstanceOf(ControlPlane::class, new ControlPlane(self::CONFIG)); // no DB side effect
    }

    public static function invalidInputs(): iterable
    {
        $r = self::readInput();
        foreach ([
            array_replace($r, ['operation'=>'kra:../private']),
            array_replace($r, ['credential'=>'short']),
            array_replace($r, ['credential'=>str_repeat('A',64)]),
            array_replace($r, ['context'=>null]),
            array_replace($r, ['ticket'=>123]),
            array_replace($r, ['ticket'=>str_repeat('d',64)]),
            array_replace($r, ['ticket'=>str_repeat('d',64),'idem_key'=>str_repeat('e',64)]),
            array_replace($r, ['action'=>'reconcile']),
            $r + ['extra'=>true],
            array_diff_key($r, ['ticket'=>1]),
            ['action'=>'finish','tenant'=>str_repeat('1',64),'operation'=>'oscu:save-sale',
             'idem_key'=>str_repeat('2',64),'ticket'=>str_repeat('3',64),'state'=>'pending'],
        ] as $input) yield [json_encode($input, JSON_THROW_ON_ERROR)];
        yield ['{"action":"dispatch","a":1,"\u0061":2}'];
        yield ['[]'];
        yield ['{' . str_repeat(' ',65536) . '}'];
    }

    #[DataProvider('invalidInputs')]
    public function testInvalidInputBeforeConnection(string $raw): void
    {
        $this->expectException(InvalidInput::class);
        (new ControlPlane(self::CONFIG))->execute($raw);
    }

    public static function invalidConfiguration(): iterable
    {
        foreach ([
            ['KRA_PHASE3_FIXTURE'=>'0'],
            ['KRA_PHASE3_HOST'=>'localhost'],
            ['KRA_PHASE3_HOST'=>'127.0.0.1;dbname=prod'],
            ['KRA_PHASE3_PORT'=>'0'],
            ['KRA_PHASE3_PORT'=>'65536'],
            ['KRA_PHASE3_PORT'=>'123;host=remote'],
            ['KRA_PHASE3_USER'=>'postgres'],
            ['KRA_PHASE3_DATABASE'=>'postgres'],
            ['KRA_PHASE3_PASSWORD'=>''],
            ['KRA_PHASE3_PASSWORD'=>false],
            ['KRA_PHASE3_PASSWORD'=>"bad\0password"],
            ['KRA_PHASE3_PASSWORD'=>"\xff"],
            ['KRA_PHASE3_PASSWORD'=>str_repeat('x',4097)],
            ['KRA_PHASE3_PORT'=>'025432'],
            ['PGSERVICE'=>'fixture'],
            ['PGOPTIONS'=>'-c statement_timeout=0'],
        ] as $override) yield [array_replace(self::CONFIG,$override)];
    }

    #[DataProvider('invalidConfiguration')]
    public function testRejectUnsafeConfig(array $env): void
    {
        $this->expectException(InvalidInput::class);
        new ControlPlane($env);
    }

    public function testExactPayloadLimit(): void
    {
        $read = self::readInput();
        $raw = json_encode($read, JSON_THROW_ON_ERROR);
        $padded = $raw . str_repeat(' ', ControlPlane::MAX_LINE - strlen($raw));
        self::assertSame($read, ControlPlane::decodeInput($padded));
        $this->expectException(InvalidInput::class);
        ControlPlane::decodeInput($padded . ' ');
    }

    public function testDispatchResultTenantRules(): void
    {
        $digest = str_repeat('a',64);
        foreach (['unauthenticated','denied','invalid-idempotency','rate-limited'] as $decision) {
            self::assertSame(['decision'=>$decision, 'tenant'=>null], ControlPlane::dispatchResult(['decision'=>$decision, 'tenant'=>null]));
        }
        foreach (['authorized','reserved','conflict','pending','completed','unknown','reconciled-applied','reconciled-not-applied'] as $decision) {
            self::assertSame(['decision'=>$decision, 'tenant'=>$digest], ControlPlane::dispatchResult(['decision'=>$decision,'tenant'=>$digest]));
        }
        foreach ([['decision'=>'denied','tenant'=>$digest],['decision'=>'authorized','tenant'=>null],['decision'=>'pending','tenant'=>'not-digest'],['decision'=>'invented','tenant'=>null]] as $row) {
            try {
                ControlPlane::dispatchResult($row);
                self::fail('Unexpected result accepted');
            } catch (Unavailable) {
                self::assertTrue(true);
            }
        }
    }

    public function testInheritedPostgresConfigRejected(): void
    {
        $previous = getenv('PGSERVICE');
        putenv('PGSERVICE=synthetic');
        try {
            $this->expectException(InvalidInput::class);
            new ControlPlane(self::CONFIG);
        } finally {
            putenv($previous === false ? 'PGSERVICE' : 'PGSERVICE=' . $previous);
        }
    }
}
