package ke.co.krapin.oscu;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.TimeUnit;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

/** Synthetic fixture adapter for KRA direct eTIMS OSCU operations. No default network transport. */
public final class DirectOscuClient {
    private static final String TOKEN_URL = "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials";
    private static final String API_BASE = "https://sbx.kra.go.ke/etims-oscu/api/v1";
    private final String consumerKey;
    private final String consumerSecret;
    private final String appId;
    private final HttpClient http;
    private static final int MAX_BODY = 65_536;
    private final ObjectMapper mapper = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).build();
    private final Map<String, JsonNode> operations = new HashMap<>();
    private static final int MAX_TOKEN_LENGTH = 4096;
    private static final int MAX_TOKEN_RESPONSE = 16_384;
    private record CachedToken(String value, long deadlineNanos) {}
    private CachedToken cachedToken;

    public DirectOscuClient(String consumerKey, String consumerSecret, String appId) throws IOException {
        this(consumerKey, consumerSecret, appId, null);
    }

    DirectOscuClient(String consumerKey, String consumerSecret, String appId, HttpClient http) throws IOException {
        if (consumerKey == null || consumerKey.isBlank() || consumerSecret == null || consumerSecret.isBlank() || appId == null || appId.isBlank()) {
            throw new IllegalArgumentException("OSCU consumer credentials and app ID are required");
        }
        this.consumerKey = consumerKey;
        this.consumerSecret = consumerSecret;
        this.appId = appId;
        this.http = http;
        try (InputStream stream = DirectOscuClient.class.getResourceAsStream("/etims_oscu_endpoints.json")) {
            if (stream == null) throw new IOException("Packaged OSCU endpoint manifest is missing");
            JsonNode root = mapper.readTree(stream);
            for (JsonNode operation : root.path("operations")) operations.put(operation.path("id").asText(), operation);
        }
    }

    public int operationCount() { return operations.size(); }

    public JsonNode invoke(String operationId, Map<String, Object> payload, Map<String, String> tenantContext, boolean confirmMutation)
            throws IOException, InterruptedException {
        JsonNode operation = operations.get(operationId);
        if (operation == null) throw new IllegalArgumentException("Unknown OSCU operation ID");
        if (payload == null) throw new IllegalArgumentException("payload must be a JSON object");
        if (operation.path("mutates").asBoolean() && !confirmMutation) {
            throw new IllegalArgumentException("Operation may mutate KRA state; explicit confirmation required");
        }
        Map<String, String> headers = new HashMap<>();
        headers.put("apigee_app_id", appId);
        headers.put("Accept", "application/json");
        headers.put("Content-Type", "application/json");
        for (JsonNode header : operation.path("headers")) {
            String name = header.asText();
            if ("apigee_app_id".equals(name)) continue;
            String value = tenantContext == null ? null : tenantContext.get(name);
            if (value == null || value.isBlank()) throw new IllegalArgumentException("Missing required OSCU context: " + name);
            headers.put(name, value);
        }

        byte[] requestBody = mapper.writeValueAsBytes(payload);
        if (requestBody.length > MAX_BODY) throw new IllegalArgumentException("Synthetic payload exceeds fixture limit");
        CachedToken token = token();
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create(API_BASE + operation.path("path").asText()))
                .timeout(Duration.ofSeconds(20))
                .POST(HttpRequest.BodyPublishers.ofByteArray(requestBody));
        headers.forEach(builder::header);
        builder.header("Authorization", "Bearer " + token.value());
        HttpResponse<String> response;
        try {
            response = http.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        } catch (IOException ex) {
            if (operation.path("mutates").asBoolean()) throw new UnknownOutcomeException();
            throw ex;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            if (operation.path("mutates").asBoolean()) throw new UnknownOutcomeException();
            throw ex;
        }
        if (response.statusCode() == 401) {
            // A delayed 401 from an older token must not evict a fresh cached generation.
            synchronized (this) { if (cachedToken == token) cachedToken = null; }
        }
        if (response.statusCode() < 200 || response.statusCode() >= 300) {
            if (operation.path("mutates").asBoolean()) {
                throw new UnknownOutcomeException();
            }
            throw new IOException("KRA OSCU rejected request (HTTP " + response.statusCode() + ")");
        }
        try {
            String raw = response.body();
            JsonNode result = raw == null || raw.isBlank() || raw.getBytes(StandardCharsets.UTF_8).length > MAX_BODY
                    ? null : mapper.readTree(raw);
            if (result == null || !result.isObject()) throw new IllegalArgumentException("Expected JSON object");
            return result;
        } catch (Exception ex) {
            if (operation.path("mutates").asBoolean()) throw new UnknownOutcomeException();
            throw new IOException("KRA OSCU returned a non-JSON response");
        }
    }

    private synchronized CachedToken token() throws IOException, InterruptedException {
        if (http == null) throw new IOException("Explicit synthetic OSCU transport required");
        long requestedAt = System.nanoTime();
        if (cachedToken != null && cachedToken.deadlineNanos() - requestedAt > TimeUnit.SECONDS.toNanos(60))
            return cachedToken;
        cachedToken = null;
        String basic = Base64.getEncoder().encodeToString((consumerKey + ":" + consumerSecret).getBytes(StandardCharsets.UTF_8));
        HttpRequest request = HttpRequest.newBuilder(URI.create(TOKEN_URL))
                .timeout(Duration.ofSeconds(15))
                .header("Authorization", "Basic " + basic)
                .GET().build();
        HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() != 200) throw new IOException("KRA rejected OSCU token request");
        JsonNode body;
        try {
            String raw = response.body();
            if (raw == null || raw.isBlank() || raw.getBytes(StandardCharsets.UTF_8).length > MAX_TOKEN_RESPONSE)
                throw new IllegalArgumentException();
            body = mapper.readTree(raw);
        } catch (Exception e) {
            throw new IOException("Invalid synthetic OSCU token response");
        }
        String token = body != null && body.isObject() && body.path("access_token").isTextual()
                ? body.path("access_token").asText() : "";
        if (token.length() > MAX_TOKEN_LENGTH || !token.matches("[A-Za-z0-9._~+/-]+=*"))
            throw new IOException("KRA returned an invalid OSCU token response");
        JsonNode expiry = body.path("expires_in");
        long ttl;
        if (expiry.isIntegralNumber() && expiry.canConvertToLong()) ttl = expiry.asLong();
        else if (expiry.isTextual() && expiry.asText().matches("[1-9][0-9]{0,4}"))
            ttl = Long.parseLong(expiry.asText());
        else throw new IOException("Invalid synthetic OSCU token expiry");
        if (ttl <= 0 || ttl > 86400) throw new IOException("Invalid synthetic OSCU token expiry");
        long deadline = requestedAt + TimeUnit.SECONDS.toNanos(ttl);
        if (deadline - System.nanoTime() <= 0) throw new IOException("Synthetic OSCU token already expired");
        cachedToken = new CachedToken(token, deadline);
        return cachedToken;
    }

    public static final class UnknownOutcomeException extends IOException {
        public UnknownOutcomeException() {
            super("KRA OSCU request outcome is unknown; reconcile before resubmitting");
        }
    }
}
