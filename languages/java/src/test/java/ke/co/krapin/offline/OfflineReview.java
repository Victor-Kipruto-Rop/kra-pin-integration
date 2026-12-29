package ke.co.krapin.offline;

import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.time.format.ResolverStyle;
import java.util.*;
import java.util.regex.Pattern;

/** Test-source-only, synthetic documentation example evaluator; never calls a provider. */
final class OfflineReview {
    static final String VERSION = "2026-12-28.fixture.1";
    static final int LIMIT = 65_536;
    static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();
    private static final Map<String, String> PROJECTIONS = Map.of(
            "fetch-taxpayer-obligations", "obligation-list",
            "know-kra-tax-service-office", "station",
            "excise-license-checker-by-pin", "excise-list");
    private static final Map<String, Set<String>> KEYWORDS = Map.of(
            "object", Set.of("type", "properties", "required", "additionalProperties"),
            "array", Set.of("type", "items", "maxItems"),
            "string", Set.of("type", "minLength", "maxLength", "pattern", "enum", "const"));
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd/MM/uuuu", Locale.ROOT)
            .withResolverStyle(ResolverStyle.STRICT);

    private final Map<String, JsonNode> services;

    OfflineReview(Path registry) throws Exception {
        JsonNode root = decode(Files.readAllBytes(registry));
        require(root.path("version").isTextual() && VERSION.equals(root.path("version").asText()));
        require(root.path("services").isArray());
        Map<String, JsonNode> records = new HashMap<>();
        int reviewed = 0;
        for (JsonNode record : root.path("services")) {
            require(record.isObject() && record.path("id").isTextual());
            String id = record.path("id").asText();
            require(!id.isBlank() && records.putIfAbsent(id, record) == null);
            require(record.path("live_enabled").isBoolean() && !record.path("live_enabled").booleanValue());
            if ("example_shape_testable".equals(record.path("review_status").asText())) {
                require(PROJECTIONS.containsKey(id) && PROJECTIONS.get(id).equals(record.path("projection").asText()));
                checkSchema(record.get("request"));
                checkSchema(record.get("response"));
                if (record.has("negative_response")) checkSchema(record.get("negative_response"));
                reviewed++;
            }
        }
        require(records.size() == 22 && reviewed == 3);
        services = Map.copyOf(records);
    }

    static JsonNode decode(byte[] bytes) throws Exception {
        require(bytes != null && bytes.length > 0 && bytes.length <= LIMIT);
        // Decode with reporting, not Java's replacement-character fallback or
        // Jackson's alternate UTF-16/32 encoding auto-detection.
        String text = StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(bytes)).toString();
        JsonNode node = JSON.readTree(text);
        require(node != null && node.isObject());
        return node;
    }

    private static void require(boolean ok) {
        if (!ok) throw new IllegalArgumentException("Invalid synthetic fixture");
    }

    private static Set<String> keys(JsonNode object) {
        Set<String> names = new HashSet<>();
        for (var entry : object.properties()) names.add(entry.getKey());
        return names;
    }

    private static boolean deniedSchema(JsonNode schema) {
        return schema != null && schema.isBoolean() && !schema.booleanValue();
    }

    private static void checkBound(JsonNode schema, String name) {
        if (schema.has(name)) {
            JsonNode bound = schema.get(name);
            require(bound.isIntegralNumber() && bound.canConvertToInt() && bound.intValue() >= 0);
        }
    }

    private static void checkSchema(JsonNode schema) {
        if (deniedSchema(schema)) return;
        require(schema != null && schema.isObject() && schema.path("type").isTextual());
        String kind = schema.path("type").asText();
        require(KEYWORDS.containsKey(kind) && KEYWORDS.get(kind).containsAll(keys(schema)));
        switch (kind) {
            case "object" -> {
                JsonNode props = schema.path("properties"), required = schema.path("required");
                require(deniedSchema(schema.get("additionalProperties")) && props.isObject() && required.isArray());
                for (JsonNode field : required) require(field.isTextual() && props.has(field.asText()));
                for (var property : props.properties()) checkSchema(property.getValue());
            }
            case "array" -> {
                require(schema.has("maxItems"));
                checkBound(schema, "maxItems"); checkSchema(schema.get("items"));
            }
            case "string" -> {
                checkBound(schema, "minLength"); checkBound(schema, "maxLength");
                if (schema.has("pattern")) {
                    require(schema.get("pattern").isTextual()); Pattern.compile(schema.get("pattern").asText());
                }
                if (schema.has("enum")) {
                    require(schema.get("enum").isArray());
                    for (JsonNode item : schema.get("enum")) require(item.isTextual());
                }
                if (schema.has("const")) require(schema.get("const").isTextual());
            }
            default -> throw new IllegalArgumentException("Unknown fixture schema");
        }
    }

    private static boolean matches(JsonNode node, JsonNode schema) {
        if (deniedSchema(schema) || node == null) return false;
        return switch (schema.path("type").asText()) {
            case "object" -> {
                if (!node.isObject()) yield false;
                JsonNode props = schema.get("properties");
                boolean match = true;
                for (JsonNode field : schema.get("required")) match &= node.has(field.asText());
                for (var entry : node.properties()) {
                    JsonNode childSchema = props.get(entry.getKey());
                    match &= childSchema != null && matches(entry.getValue(), childSchema);
                }
                yield match;
            }
            case "array" -> {
                if (!node.isArray() || node.size() > schema.get("maxItems").intValue()) yield false;
                boolean match = true;
                for (JsonNode item : node) match &= matches(item, schema.get("items"));
                yield match;
            }
            case "string" -> {
                if (!node.isTextual()) yield false;
                String value = node.asText();
                int length = value.codePointCount(0, value.length());
                if (length < schema.path("minLength").asInt(0)
                        || length > schema.path("maxLength").asInt(LIMIT)
                        || value.codePoints().allMatch(cp -> Character.isWhitespace(cp) || Character.isSpaceChar(cp) || cp == 0x85)
                        || value.codePoints().anyMatch(cp -> cp < 32 || cp >= 127 && cp <= 159 || cp >= 0xd800 && cp <= 0xdfff))
                    yield false;
                if (schema.has("pattern") && !Pattern.compile(schema.get("pattern").asText()).matcher(value).matches())
                    yield false;
                if (schema.has("const") && !schema.get("const").asText().equals(value)) yield false;
                if (schema.has("enum")) {
                    boolean allowed = false;
                    for (JsonNode choice : schema.get("enum")) allowed |= value.equals(choice.asText());
                    if (!allowed) yield false;
                }
                yield true;
            }
            default -> false;
        };
    }

    private static Map<String, Object> outcome(String name) {
        return Map.of("outcome", name, "synthetic", true);
    }

    Map<String, Object> evaluate(String serviceId, byte[] request, JsonNode status, byte[] response) {
        JsonNode service = services.get(serviceId);
        if (service == null || !"example_shape_testable".equals(service.path("review_status").asText()))
            return outcome("contract_unreviewed");
        JsonNode req;
        try {
            req = decode(request); require(matches(req, service.get("request")));
        } catch (Exception e) { return outcome("invalid_request"); }
        try {
            require(status != null && status.isIntegralNumber() && status.canConvertToInt() && status.intValue() == 200);
            JsonNode body = decode(response);
            if (service.has("negative_response") && matches(body, service.get("negative_response")))
                return outcome("documented_negative_example");
            require(matches(body, service.get("response")));
            Map<String, Object> data = switch (service.get("projection").asText()) {
                case "obligation-list" -> obligations(body);
                case "station" -> {
                    JsonNode station = body.get("STATIONDATA");
                    require(station.get("kraPin").equals(req.get("kraPin")));
                    yield Map.of("station_name", station.get("stationName").asText(), "subject_echo_verified", true);
                }
                case "excise-list" -> excise(req, body);
                default -> throw new IllegalArgumentException("Unknown fixture projection");
            };
            return Map.of("outcome", "documented_positive_example", "synthetic", true, "data", data);
        } catch (Exception e) { return outcome("unrecognized_response"); }
    }

    private static Map<String, Object> obligations(JsonNode body) {
        Set<String> ids = new HashSet<>();
        List<Map<String, Object>> records = new ArrayList<>();
        for (JsonNode item : body.get("ObligationsList")) {
            String id = item.get("obligationId").asText();
            require(ids.add(id));
            records.add(Map.of("id", id, "name", item.get("obligationName").asText(),
                    "type", item.get("obligationType").asText()));
        }
        return Map.of("obligations", records, "subject_echo_verified", false);
    }

    private static Map<String, Object> excise(JsonNode request, JsonNode body) {
        require(body.get("PIN_Details").get("PINNo").equals(request.get("PINNo")));
        Set<String> ids = new HashSet<>();
        List<Map<String, Object>> records = new ArrayList<>();
        for (JsonNode item : body.get("ExciseLicenceDetails")) {
            require(ids.add(item.get("ExciseLicenceNo").asText()));
            LocalDate date = LocalDate.parse(item.get("DateOfIssue").asText(), DATE);
            require(date.getYear() >= 1);
            records.add(Map.of("class_of_goods", item.get("ClassOfGoods").asText(),
                    "issue_date", date.toString(), "small_brewer", "Y".equals(item.get("isSmallBrewer").asText())));
        }
        return Map.of("licence_records", records, "subject_echo_verified", true);
    }
}
