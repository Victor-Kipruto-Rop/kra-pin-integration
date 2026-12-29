<?php
declare(strict_types=1);

use KraPin\Offline\InvalidFixture;
use KraPin\Offline\OfflineReview;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/../offline/OfflineReview.php';

final class OfflineReviewTest extends TestCase
{
    public static function fixtureVectors(): iterable
    {
        $document = json_decode(file_get_contents(__DIR__ . '/../../../contracts/fixtures/phase2-vectors.json'), true, 512, JSON_THROW_ON_ERROR);
        if ($document['synthetic_only'] !== true || $document['version'] !== '2026-12-28.fixture.1' || count($document['vectors']) !== 52) {
            throw new RuntimeException('Unexpected fixture version');
        }
        foreach ($document['vectors'] as $row) {
            yield $row['id'] => [$row['service'], $row['request_json'], $row['http_status'], $row['response_json'], $row['expected']];
        }
    }

    #[DataProvider('fixtureVectors')]
    public function testPortableVector(string $service, string $request, mixed $status, string $response, array $expected): void
    {
        self::assertSame($expected, OfflineReview::evaluate($service, $request, $status, $response));
    }

    public static function malformedJson(): iterable
    {
        yield 'duplicate member' => ['{"k":1,"k":2}'];
        yield 'non-object root' => ['[]'];
        yield 'nonfinite literal' => ['{"k":Infinity}'];
        yield 'oversized input' => ['{' . str_repeat(' ', 65536) . '}'];
        yield 'invalid utf8' => ["\xff"];
        yield 'escaped equivalent member' => ['{"k":1,"\u006b":2}'];
        yield 'nested duplicate member' => ['{"a":[{"x":1,"\u0078":2}]}'];
        yield 'invalid surrogate' => ['{"x":"\uD800"}'];
        yield 'nonfinite numeric overflow' => ['{"x":1e999}'];
    }

    #[DataProvider('malformedJson')]
    public function testMalformedJsonRejected(string $input): void
    {
        $this->expectException(InvalidFixture::class);
        OfflineReview::decode($input);
    }

    public function testStatusAndRawEscapedEquivalentDuplicates(): void
    {
        $service = 'fetch-taxpayer-obligations';
        $request = '{"taxPayerPin":"A000000000B"}';
        $response = '{"ResponseCode":"20000","ResponseMsg":"Fixture only","Status":"OK","ObligationsList":[]}';
        foreach (['200', 200.0, true, null] as $status) {
            self::assertSame('unrecognized_response', OfflineReview::evaluate($service, $request, $status, $response)['outcome']);
        }
        self::assertSame('invalid_request', OfflineReview::evaluate($service, '{"taxPayerPin":"A000000000B","taxPayerP\u0069n":"A000000000B"}', 200, $response)['outcome']);
        self::assertSame('unrecognized_response', OfflineReview::evaluate($service, $request, 200, str_replace('"Status":"OK"', '"Status":"OK","St\u0061tus":"OK"', $response))['outcome']);
        self::assertSame('documented_positive_example', OfflineReview::evaluate($service, $request, 200, $response)['outcome']);
    }
}
