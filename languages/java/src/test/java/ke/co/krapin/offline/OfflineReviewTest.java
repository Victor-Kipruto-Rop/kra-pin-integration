package ke.co.krapin.offline;

import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;
import tools.jackson.databind.JsonNode;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.*;

class OfflineReviewTest {
    private static final Path CONTRACTS = Path.of("../../contracts");
    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }

    @TestFactory Stream<DynamicTest> canonicalVectors() throws Exception {
        var evaluator = new OfflineReview(CONTRACTS.resolve("phase2-contract-review.json"));
        JsonNode vectors = OfflineReview.decode(Files.readAllBytes(CONTRACTS.resolve("fixtures/phase2-vectors.json")));
        assertEquals(OfflineReview.VERSION, vectors.get("version").asText());
        assertTrue(vectors.get("synthetic_only").booleanValue());
        assertEquals(52, vectors.get("vectors").size());
        return vectors.get("vectors").valueStream().map(vector -> DynamicTest.dynamicTest(vector.get("id").asText(), () -> {
            Map<String,Object> result = evaluator.evaluate(vector.get("service").asText(),
                    bytes(vector.get("request_json").asText()), vector.get("http_status"),
                    bytes(vector.get("response_json").asText()));
            assertEquals(vector.get("expected"), OfflineReview.JSON.valueToTree(result));
        }));
    }

    @TestFactory Stream<DynamicTest> invalidRawJson() throws Exception {
        var evaluator = new OfflineReview(CONTRACTS.resolve("phase2-contract-review.json"));
        byte[] oversized = new byte[OfflineReview.LIMIT + 1];
        Arrays.fill(oversized, (byte)' ');
        List<byte[]> cases = List.of(
                new byte[]{(byte)0xc3, 0x28},
                bytes("{\"kraPin\":\"A000000000B\",\"kraPin\":\"A000000000B\"}"),
                oversized,
                bytes("{\"kraPin\":NaN}"),
                bytes("{} {}"));
        byte[] goodRequest = bytes("{\"kraPin\":\"A000000000B\"}");
        byte[] goodResponse = bytes("{\"ResponseCode\":\"84000\",\"Message\":\"Fixture only\",\"Status\":\"OK\",\"STATIONDATA\":{\"kraPin\":\"A000000000B\",\"stationName\":\"Fixture station\"}}");
        JsonNode status = OfflineReview.JSON.readTree("200");
        return java.util.stream.IntStream.range(0, cases.size()).mapToObj(i ->
                DynamicTest.dynamicTest("invalid raw fixture " + i, () -> {
                    assertEquals("invalid_request", evaluator.evaluate("know-kra-tax-service-office", cases.get(i), status, goodResponse).get("outcome"));
                    assertEquals("unrecognized_response", evaluator.evaluate("know-kra-tax-service-office", goodRequest, status, cases.get(i)).get("outcome"));
                }));
    }
}
