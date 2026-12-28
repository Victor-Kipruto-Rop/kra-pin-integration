<?php
declare(strict_types=1);

use KraPin\DirectOscuClient;
use KraPin\OscuUnknownOutcomeException;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/../src/DirectOscuClient.php';

/** Offline-only OAuth lifecycle with a synthetic callback; no real provider evidence. */
final class OscuOAuthLifecycleTest extends TestCase
{
    private const TOKEN = 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials';
    private const BASE = 'https://sbx.kra.go.ke/etims-oscu/api/v1';
    private const CONTEXT = ['tin'=>'fixture-tin','bhfId'=>'fixture-branch','cmcKey'=>'fixture-context'];

    public static function sharedTokenVectors(): iterable
    {
        $fixture = json_decode(
            file_get_contents(__DIR__ . '/../../../contracts/fixtures/phase5-oscu-token-vectors.json'),
            true,
            32,
            JSON_THROW_ON_ERROR,
        );
        foreach ($fixture['cases'] as $vector) {
            yield $vector['id'] => [$vector['http_status'], $vector['body'], $vector['accepted']];
        }
    }

    #[DataProvider('sharedTokenVectors')]
    public function testSharedRawTokenVectors(int $status, string $body, bool $accepted): void
    {
        $calls = [];
        $transport = function ($url, $headers, $requestBody, $timeout, $method) use (&$calls, $status, $body) {
            $calls[] = [$url, $method, $headers['Authorization']];
            if ($url === self::TOKEN) return ['status' => $status, 'body' => $body];
            return ['status' => 200, 'body' => '{"synthetic":true}'];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        $expectedCalls = [[self::TOKEN, 'GET', 'Basic '.base64_encode('fixture-key:fixture-secret')]];
        if ($accepted) {
            self::assertSame(['synthetic'=>true], $client->invoke('save-item', [], self::CONTEXT, true));
            $expectedCalls[] = [self::BASE.'/saveItem', 'POST', 'Bearer '.json_decode($body, true, 32, JSON_THROW_ON_ERROR)['access_token']];
        } else {
            try {
                $client->invoke('save-item', [], self::CONTEXT, true);
                self::fail('Rejected token fixture reached synthetic write');
            } catch (RuntimeException $error) {
                self::assertSame('KRA OSCU authentication failed', $error->getMessage());
                self::assertNotInstanceOf(OscuUnknownOutcomeException::class, $error);
            }
        }
        self::assertSame($expectedCalls, $calls);
    }

    public function testSharedTokenCatalogCompleteness(): void
    {
        $vectors = iterator_to_array(self::sharedTokenVectors());
        self::assertCount(57, $vectors);
        self::assertCount(9, array_filter($vectors, static fn(array $case) => $case[2]));
    }

    public static function tokenBodyLimits(): iterable
    {
        $body = '{"access_token":"fixture-token","expires_in":3600}';
        yield 'exact 16 KiB' => [200, str_pad($body, 16384, ' '), true];
        yield 'one byte beyond 16 KiB' => [200, str_pad($body, 16385, ' '), false];
    }

    #[DataProvider('tokenBodyLimits')]
    public function testRawTokenBodyLimits(int $status, string $body, bool $accepted): void
    {
        $this->testSharedRawTokenVectors($status, $body, $accepted);
    }

    public static function validTtl(): iterable
    {
        yield 'integer ttl' => [3600];
        yield 'canonical decimal ttl' => ['3600'];
        yield 'maximum ttl' => [86400];
        yield 'maximum ttl string' => ['86400'];
    }

    #[DataProvider('validTtl')]
    public function testValidTokenCachedAndAuthHeaderScoped(int|string $ttl): void
    {
        $calls = [];
        $token = str_repeat('a',4096); // upper token bound
        $transport = function ($url,$headers,$body,$timeout,$method) use (&$calls,$ttl,$token) {
            $calls[] = [$url,$headers,$method];
            return $url === self::TOKEN
                ? ['status'=>200,'body'=>json_encode(['access_token'=>$token,'expires_in'=>$ttl])]
                : ['status'=>200,'body'=>'{"synthetic":true}'];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        self::assertSame(['synthetic'=>true],$client->invoke('branch-list',[],self::CONTEXT));
        self::assertSame(['synthetic'=>true],$client->invoke('branch-list',[],self::CONTEXT));
        self::assertCount(3,$calls);
        self::assertSame([self::TOKEN,['Authorization'=>'Basic '.base64_encode('fixture-key:fixture-secret'),'Accept'=>'application/json'],'GET'],$calls[0]);
        foreach (array_slice($calls,1) as [$url,$headers,$method]) {
            self::assertSame(self::BASE.'/branchList',$url);
            self::assertSame('POST',$method);
            self::assertSame('Bearer '.$token,$headers['Authorization']);
        }
    }

    public function testShortTokenRefreshesWithoutSleepAndInvalidRefreshNeverUsesStale(): void
    {
        $tokens = 0;
        $operationHeaders = [];
        $transport = function ($url,$headers) use (&$tokens,&$operationHeaders) {
            if ($url === self::TOKEN) {
                $tokens++;
                return match ($tokens) {
                    1 => ['status'=>200,'body'=>'{"access_token":"fixture-short","expires_in":30}'],
                    2 => ['status'=>200,'body'=>'{"access_token":"fixture-invalid"}'],
                    default => ['status'=>200,'body'=>'{"access_token":"fixture-recovered","expires_in":"3600"}'],
                };
            }
            $operationHeaders[] = $headers['Authorization'];
            return ['status'=>200,'body'=>'{"synthetic":true}'];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        $client->invoke('branch-list',[],self::CONTEXT);
        try {
            $client->invoke('branch-list',[],self::CONTEXT);
            self::fail('Invalid refresh allowed stale token operation');
        } catch (RuntimeException $error) {
            self::assertSame('KRA OSCU authentication failed',$error->getMessage());
        }
        self::assertSame(['Bearer fixture-short'],$operationHeaders);
        $client->invoke('branch-list',[],self::CONTEXT);
        $client->invoke('branch-list',[],self::CONTEXT);
        self::assertSame(3,$tokens);
        self::assertSame(['Bearer fixture-short','Bearer fixture-recovered','Bearer fixture-recovered'],$operationHeaders);
    }

    public static function operationKinds(): iterable
    {
        yield 'read' => ['branch-list',false,'/branchList'];
        yield 'write' => ['save-item',true,'/saveItem'];
    }

    #[DataProvider('operationKinds')]
    public function test401InvalidatesTokenAndDoesNotReplay(string $operation,bool $mutates,string $path): void
    {
        $calls = [];
        $tokens = 0;
        $submissions = 0;
        $transport = function ($url,$headers,$body,$timeout,$method) use (&$calls,&$tokens,&$submissions) {
            $calls[] = [$url,$headers['Authorization'],$method];
            if ($url === self::TOKEN) {
                $tokens++;
                return ['status'=>200,'body'=>json_encode(['access_token'=>'fixture-token-'.$tokens,'expires_in'=>3600])];
            }
            $submissions++;
            return $submissions === 1 ? ['status'=>401,'body'=>'{}'] : ['status'=>200,'body'=>'{"synthetic":true}'];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        try {
            $client->invoke($operation,[],self::CONTEXT,$mutates);
            self::fail('401 became success or replay');
        } catch (RuntimeException $error) {
            self::assertSame($mutates,$error instanceof OscuUnknownOutcomeException);
        }
        self::assertSame(1,$tokens);
        self::assertSame(1,$submissions);
        self::assertCount(2,$calls);
        // A separate explicit read may refresh the credential, without replaying
        // a potentially submitted write. No real reconciliation is inferred.
        self::assertSame(['synthetic'=>true],$client->invoke('branch-list',[],self::CONTEXT));
        self::assertSame(2,$tokens);
        self::assertSame(2,$submissions);
        self::assertSame([self::BASE.$path,'Bearer fixture-token-1','POST'],$calls[1]);
        self::assertSame([self::BASE.'/branchList','Bearer fixture-token-2','POST'],$calls[3]);
    }

    public static function badTokens(): iterable
    {
        foreach ([302,400,401,403,429,503] as $status) {
            yield "HTTP $status" => [['status'=>$status,'body'=>'{"access_token":"token","expires_in":3600}']];
        }
        foreach ([
            'empty'=>'',
            'malformed'=>'not-json',
            'missing token'=>'{"expires_in":3600}',
            'missing expiry'=>'{"access_token":"token"}',
            'null token'=>'{"access_token":null,"expires_in":3600}',
            'empty token'=>'{"access_token":"","expires_in":3600}',
            'space token'=>'{"access_token":"bad token","expires_in":3600}',
            'control token'=>'{"access_token":"bad\u000a","expires_in":3600}',
            'unicode token'=>'{"access_token":"\u00e9","expires_in":3600}',
            'wrong token type'=>'{"access_token":1,"expires_in":3600}',
            'token too long'=>json_encode(['access_token'=>str_repeat('a',4097),'expires_in'=>3600]),
            'token response too large'=>json_encode(['access_token'=>'token','expires_in'=>3600,'extra'=>str_repeat('a',16385)]),
            'array response'=>'[]',
            'scalar response'=>'true',
            'duplicate token'=>'{"access_token":"token","access_\u0074oken":"other","expires_in":3600}',
            'duplicate ttl'=>'{"access_token":"token","expires_in":1,"expires_in":3600}',
        ] as $label=>$body) yield $label => [['status'=>200,'body'=>$body]];
        foreach ([null, false, 0, -1, 0.5, 3600.5, 86401, '86401', '', '0', '-1', '03600', '+1', '1.0', ' 1', '1 ', '1e3', '999999999999999999999'] as $index=>$ttl) {
            yield "invalid ttl $index" => [['status'=>200,'body'=>json_encode(['access_token'=>'token','expires_in'=>$ttl],JSON_THROW_ON_ERROR|JSON_PRESERVE_ZERO_FRACTION)]];
        }
        yield 'overflow ttl' => [['status'=>200,'body'=>'{"access_token":"token","expires_in":1e999}']];
        yield 'transport failed' => [new RuntimeException('synthetic callback failure')];
        yield 'invalid callback status' => [['status'=>'200','body'=>'{"access_token":"token","expires_in":3600}']];
    }

    #[DataProvider('badTokens')]
    public function testInvalidAuthenticationStopsBeforeOperationAndDoesNotCache(mixed $invalid): void
    {
        $calls = [];
        $transport = function ($url,$headers,$body,$timeout,$method) use (&$calls,$invalid) {
            $calls[] = [$url,$method];
            if ($url !== self::TOKEN) return ['status'=>200,'body'=>'{"synthetic":true}'];
            if (count($calls) === 1) {
                if ($invalid instanceof Throwable) throw $invalid;
                return $invalid;
            }
            return ['status'=>200,'body'=>'{"access_token":"fixture-valid","expires_in":3600}'];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        try {
            $client->invoke('branch-list',[],self::CONTEXT);
            self::fail('Invalid token response accepted');
        } catch (RuntimeException $error) {
            self::assertSame('KRA OSCU authentication failed',$error->getMessage());
            self::assertNotInstanceOf(OscuUnknownOutcomeException::class,$error);
        }
        self::assertSame([[self::TOKEN,'GET']],$calls);
        self::assertSame(['synthetic'=>true],$client->invoke('branch-list',[],self::CONTEXT));
        self::assertSame([[self::TOKEN,'GET'],[self::TOKEN,'GET'],[self::BASE.'/branchList','POST']],$calls);
    }

    public static function malformedSuccess(): iterable
    {
        foreach (['','null','true','123','"text"','[]','[{}]','{"a":1,"\u0061":2}','{"extra":1e999}'] as $index=>$body) {
            yield "invalid object $index" => [$body];
        }
    }

    #[DataProvider('malformedSuccess')]
    public function testUnexpectedMutationSuccessShapeUnknownAndNoReplay(string $body): void
    {
        $calls = [];
        $transport = function ($url) use (&$calls,$body) {
            $calls[] = $url;
            return $url === self::TOKEN
                ? ['status'=>200,'body'=>'{"access_token":"fixture-valid","expires_in":3600}']
                : ['status'=>200,'body'=>$body];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        try {
            $client->invoke('save-item',[],self::CONTEXT,true);
            self::fail('Invalid mutation object accepted');
        } catch (OscuUnknownOutcomeException $error) {
            self::assertStringContainsString('reconcile',$error->getMessage());
            self::assertSame([self::TOKEN,self::BASE.'/saveItem'],$calls);
        }
    }

    #[DataProvider('malformedSuccess')]
    public function testUnexpectedReadSuccessShapeRejected(string $body): void
    {
        $calls = [];
        $transport = function ($url) use (&$calls,$body) {
            $calls[] = $url;
            return $url === self::TOKEN
                ? ['status'=>200,'body'=>'{"access_token":"fixture-valid","expires_in":3600}']
                : ['status'=>200,'body'=>$body];
        };
        $client = new DirectOscuClient('fixture-key','fixture-secret','fixture-app',20,$transport);
        try {
            $client->invoke('branch-list',[],self::CONTEXT);
            self::fail('Invalid read object accepted');
        } catch (RuntimeException $error) {
            self::assertNotInstanceOf(OscuUnknownOutcomeException::class,$error);
            self::assertSame([self::TOKEN,self::BASE.'/branchList'],$calls);
        }
    }
}
