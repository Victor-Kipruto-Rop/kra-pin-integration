<?php
declare(strict_types=1);

use KraPin\DirectOscuClient;
use KraPin\OscuUnknownOutcomeException;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/../src/DirectOscuClient.php';

/**
 * Redacted, documentation-derived example shape conformance only.
 * The callback is entirely synthetic. No response schema is inferred.
 */
final class OscuExampleConformanceTest extends TestCase
{
    private const BASE = 'https://sbx.kra.go.ke/etims-oscu/api/v1';
    private const TOKEN_URL = 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials';
    private const CONTEXT = ['tin'=>'fixture-tin','bhfId'=>'fixture-branch','cmcKey'=>'fixture-context'];

    private static function examples(): array
    {
        $raw = file_get_contents(__DIR__ . '/../../../contracts/fixtures/phase4-oscu-examples.json');
        if ($raw === false) throw new RuntimeException('Example fixture missing');
        $fixture = json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
        if ($fixture['scope'] !== 'offline-example-shape-only' || $fixture['version'] !== 1 ||
            $fixture['base_url'] !== self::BASE || count($fixture['operations']) !== 23) {
            throw new RuntimeException('Unexpected example fixture');
        }
        return $fixture['operations'];
    }

    public static function allExamples(): iterable
    {
        foreach (self::examples() as $row) yield $row['id'] => [$row];
    }

    public static function mutations(): iterable
    {
        foreach (self::examples() as $row) {
            if ($row['mutates'] === true) yield $row['id'] => [$row];
        }
    }

    public function testManifestParityAndLimitations(): void
    {
        $manifest = json_decode(file_get_contents(__DIR__ . '/../src/etims_oscu_endpoints.json'), true, 512, JSON_THROW_ON_ERROR);
        $indexed = array_column($manifest['operations'], null, 'id');
        $examples = self::examples();
        self::assertCount(23, $indexed);
        self::assertCount(11, array_filter($examples, fn($row)=>$row['mutates'] === true));
        self::assertCount(12, array_filter($examples, fn($row)=>$row['mutates'] === false));
        foreach ($examples as $row) {
            self::assertArrayHasKey($row['id'], $indexed);
            foreach (['method','path','headers','mutates'] as $field) {
                self::assertSame($row[$field], $indexed[$row['id']][$field]);
            }
            self::assertSame(0, $row['response_examples']); // no verified response schema
        }
        $sales = array_column($examples, null, 'id')['send-sales-transaction']['payload']['itemList'][0];
        self::assertArrayHasKey('isr ccCd', $sales); // malformed documented example retained, never a real schema
        self::assertArrayNotHasKey('isrccCd', $sales);
        self::assertNull($sales['isr ccCd']);
    }

    #[DataProvider('allExamples')]
    public function testActualSyntheticDispatchMatchesRedactedExample(array $row): void
    {
        $calls = [];
        $transport = function ($url, $headers, $body, $timeout, $method) use (&$calls) {
            $calls[] = compact('url','headers','body','timeout','method');
            if ($url === self::TOKEN_URL) return ['status'=>200,'body'=>'{"access_token":"fixture-token","expires_in":3600}'];
            return ['status'=>200,'body'=>'{"synthetic":true}']; // explicitly not a provider response contract
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        self::assertSame(['synthetic'=>true], $client->invoke($row['id'], $row['payload'], self::CONTEXT, $row['mutates']));
        self::assertCount(2, $calls);
        self::assertSame(self::TOKEN_URL, $calls[0]['url']);
        self::assertSame('GET', $calls[0]['method']);
        self::assertNull($calls[0]['body']);
        self::assertSame(['Authorization'=>'Basic ' . base64_encode('fixture-key:fixture-secret'),'Accept'=>'application/json'], $calls[0]['headers']);
        self::assertSame(self::BASE . $row['path'], $calls[1]['url']);
        self::assertSame($row['method'], $calls[1]['method']);
        self::assertSame(20, $calls[1]['timeout']);
        self::assertSame($row['payload'], json_decode($calls[1]['body'], true, 512, JSON_THROW_ON_ERROR));
        $headers = ['apigee_app_id'=>'fixture-app','Accept'=>'application/json','Content-Type'=>'application/json','Authorization'=>'Bearer fixture-token'];
        foreach ($row['headers'] as $required) {
            if ($required !== 'apigee_app_id') $headers[$required] = self::CONTEXT[$required];
        }
        self::assertEquals($headers, $calls[1]['headers']);
    }

    #[DataProvider('mutations')]
    public function testEveryMutationRequiresConfirmationBeforeAnyTransport(array $row): void
    {
        $count = 0;
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,
            function () use (&$count) { $count++; throw new RuntimeException('Unexpected fixture transport'); });
        try {
            $client->invoke($row['id'], $row['payload'], self::CONTEXT, false);
            self::fail('Unconfirmed mutation did not fail');
        } catch (RuntimeException $error) {
            self::assertStringContainsString('confirmation', $error->getMessage());
            self::assertSame(0, $count);
        }
    }

    #[DataProvider('mutations')]
    public function testEveryAmbiguousMutationStopsAfterOneSubmission(array $row): void
    {
        foreach ([
            ['status'=>302,'body'=>'{}'],
            ['status'=>401,'body'=>'{}'],
            ['status'=>429,'body'=>'{}'],
            ['status'=>503,'body'=>'{}'],
            ['status'=>200,'body'=>'not-json'],
            ['status'=>204,'body'=>''],
            ['status'=>200,'body'=>str_repeat(' ',1048577)],
            new RuntimeException('Synthetic transport failure'),
        ] as $response) {
            $calls = [];
            $transport = function ($url,$headers,$body,$timeout,$method) use (&$calls,$response) {
                $calls[] = [$url,$method];
                if ($url === self::TOKEN_URL) return ['status'=>200,'body'=>'{"access_token":"fixture-token","expires_in":3600}'];
                if ($response instanceof Throwable) throw $response;
                return $response;
            };
            $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
            try {
                $client->invoke($row['id'],$row['payload'],self::CONTEXT,true);
                self::fail('Expected an unknown mutation outcome');
            } catch (OscuUnknownOutcomeException $error) {
                self::assertStringContainsString('reconcile', $error->getMessage());
                self::assertSame([[self::TOKEN_URL,'GET'],[self::BASE.$row['path'],'POST']], $calls);
            }
        }
    }
}
