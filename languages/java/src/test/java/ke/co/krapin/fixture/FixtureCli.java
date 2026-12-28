package ke.co.krapin.fixture;

import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;
import java.util.regex.Pattern;

/** Isolated Phase 3 PostgreSQL fixture CLI; compiled only as test code. No provider or HTTP access. */
public final class FixtureCli {
    static final int MAX_LINE = 8192;
    static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();
    private static final Pattern DIGEST = Pattern.compile("[0-9a-f]{64}");
    private static final Pattern OPERATION = Pattern.compile("(kra|oscu):[a-z0-9-]{1,96}");
    private static final Set<String> DISPATCH_KEYS = Set.of("action", "credential", "operation", "context", "purpose", "idem_key", "fingerprint", "ticket");
    private static final Set<String> FINISH_KEYS = Set.of("action", "tenant", "operation", "idem_key", "ticket", "state");
    private static final Set<String> DECISIONS_WITH_TENANT = Set.of(
            "authorized", "reserved", "conflict", "pending", "completed", "unknown", "reconciled-applied", "reconciled-not-applied");
    private static final Set<String> DECISIONS_WITHOUT_TENANT = Set.of(
            "unauthenticated", "denied", "invalid-idempotency", "rate-limited");
    private static final String DISPATCH_SQL = """
            SELECT decision, tenant FROM kra_fixture.dispatch(
                ?::kra_fixture.digest, ?::kra_fixture.operation, ?::kra_fixture.digest,
                ?::kra_fixture.digest, ?::kra_fixture.digest, ?::kra_fixture.digest, ?::kra_fixture.digest)
            """;
    private static final String FINISH_SQL = """
            SELECT kra_fixture.finish(
                ?::kra_fixture.digest, ?::kra_fixture.operation, ?::kra_fixture.digest, ?::kra_fixture.digest, ?::text)
            """;

    record Config(int port, String password) {
        Config {
            require(port >= 1 && port <= 65535);
            require(password != null && password.indexOf(0) < 0);
            try {
                int bytes = StandardCharsets.UTF_8.newEncoder()
                        .onMalformedInput(CodingErrorAction.REPORT)
                        .onUnmappableCharacter(CodingErrorAction.REPORT)
                        .encode(CharBuffer.wrap(password)).remaining();
                require(bytes >= 1 && bytes <= 4096);
            } catch (java.nio.charset.CharacterCodingException e) {
                throw new IllegalArgumentException("Invalid synthetic fixture password");
            }
        }

        static Config from(Map<String, String> env) {
            require(env.keySet().stream().noneMatch(key -> key.startsWith("PG")));
            require("1".equals(env.get("KRA_PHASE3_FIXTURE")));
            require("127.0.0.1".equals(env.get("KRA_PHASE3_HOST")));
            require("kra_phase3_fixture".equals(env.get("KRA_PHASE3_DATABASE")));
            require("fixture_dispatch_login".equals(env.get("KRA_PHASE3_USER")));
            String port = env.get("KRA_PHASE3_PORT");
            require(port != null && port.matches("[1-9][0-9]{0,4}"));
            return new Config(Integer.parseInt(port), env.get("KRA_PHASE3_PASSWORD"));
        }

        @Override public String toString() { return "Synthetic PostgreSQL fixture configuration (redacted)"; }

        Connection connect() throws SQLException {
            // Every routing/authentication field explicit; credentials never enter a URL.
            Properties props = new Properties();
            props.setProperty("user", "fixture_dispatch_login");
            props.setProperty("password", password);
            props.setProperty("sslmode", "disable"); // Dedicated loopback fixture only
            props.setProperty("gssEncMode", "disable");
            props.setProperty("requireAuth", "scram-sha-256");
            props.setProperty("preferQueryMode", "extended");
            props.setProperty("connectTimeout", "5");
            props.setProperty("loginTimeout", "5");
            props.setProperty("socketTimeout", "20");
            props.setProperty("ApplicationName", "kra-java-phase3-fixture");
            Connection connection = DriverManager.getConnection(
                    "jdbc:postgresql://127.0.0.1:" + port + "/kra_phase3_fixture", props);
            try {
                connection.setAutoCommit(false);
                return connection;
            } catch (SQLException e) {
                connection.close();
                throw e;
            }
        }
    }

    sealed interface Action permits Dispatch, Finish {}
    record Dispatch(String credential, String operation, String context, String purpose,
                    String idemKey, String fingerprint, String ticket) implements Action {}
    record Finish(String tenant, String operation, String idemKey, String ticket, String state) implements Action {}

    private static void require(boolean condition) {
        if (!condition) throw new IllegalArgumentException("Invalid synthetic fixture input");
    }

    static Action parse(byte[] raw) throws Exception {
        require(raw.length > 0 && raw.length <= MAX_LINE);
        String text = StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(raw)).toString();
        JsonNode body = JSON.readTree(text);
        require(body != null && body.isObject());
        String action = string(body, "action");
        Set<String> keys = new HashSet<>();
        for (var entry : body.properties()) keys.add(entry.getKey());
        require(keys.equals("dispatch".equals(action) ? DISPATCH_KEYS : FINISH_KEYS));
        String operation = string(body, "operation");
        require(OPERATION.matcher(operation).matches());
        return switch (action) {
            case "dispatch" -> {
                String idem = digest(body, "idem_key", true), fingerprint = digest(body, "fingerprint", true),
                        ticket = digest(body, "ticket", true);
                require((idem == null && fingerprint == null && ticket == null)
                        || (idem != null && fingerprint != null && ticket != null));
                yield new Dispatch(digest(body, "credential", false), operation,
                        digest(body, "context", false), digest(body, "purpose", false), idem, fingerprint, ticket);
            }
            case "finish" -> {
                String state = string(body, "state");
                require("completed".equals(state) || "unknown".equals(state));
                yield new Finish(digest(body, "tenant", false), operation,
                        digest(body, "idem_key", false), digest(body, "ticket", false), state);
            }
            default -> throw new IllegalArgumentException("Invalid action");
        };
    }

    private static String string(JsonNode body, String key) {
        JsonNode node = body.get(key);
        require(node != null && node.isTextual());
        return node.asText();
    }

    private static String digest(JsonNode body, String key, boolean nullable) {
        JsonNode node = body.get(key);
        if (nullable && node != null && node.isNull()) return null;
        String value = string(body, key);
        require(DIGEST.matcher(value).matches());
        return value;
    }

    private static void bind(PreparedStatement stmt, String... args) throws SQLException {
        for (int i = 0; i < args.length; i++) {
            if (args[i] == null) stmt.setNull(i + 1, Types.VARCHAR);
            else stmt.setString(i + 1, args[i]);
        }
        stmt.setQueryTimeout(15);
    }

    static Map<String, Object> execute(Config config, Action action) throws SQLException {
        // Only expose a positive decision after successful transaction commit.
        try (Connection connection = config.connect()) {
            Map<String, Object> answer;
            if (action instanceof Dispatch d) {
                try (PreparedStatement stmt = connection.prepareStatement(DISPATCH_SQL)) {
                    bind(stmt, d.credential(), d.operation(), d.context(), d.purpose(), d.idemKey(), d.fingerprint(), d.ticket());
                    try (ResultSet rows = stmt.executeQuery()) {
                        if (!rows.next()) throw new SQLException("Fixture decision absent");
                        String decision = rows.getString(1), tenant = rows.getString(2);
                        boolean valid = DECISIONS_WITH_TENANT.contains(decision)
                                ? tenant != null && DIGEST.matcher(tenant).matches()
                                : DECISIONS_WITHOUT_TENANT.contains(decision) && tenant == null;
                        if (!valid || rows.next()) throw new SQLException("Unexpected fixture decision");
                        answer = new HashMap<>();
                        answer.put("decision", decision);
                        answer.put("tenant", tenant);
                    }
                }
            } else if (action instanceof Finish f) {
                try (PreparedStatement stmt = connection.prepareStatement(FINISH_SQL)) {
                    bind(stmt, f.tenant(), f.operation(), f.idemKey(), f.ticket(), f.state());
                    try (ResultSet rows = stmt.executeQuery()) {
                        if (!rows.next()) throw new SQLException("Fixture outcome absent");
                        boolean finished = rows.getBoolean(1);
                        if (rows.wasNull() || rows.next()) throw new SQLException("Unexpected outcome");
                        answer = Map.of("finished", finished);
                    }
                }
            } else throw new SQLException("Unexpected action");
            connection.commit();
            return answer;
        }
    }

    // Bounded read of each NDJSON line. EOF before any input returns null;
    // an overflow drains the rest of the line without storing it.
    static byte[] line(InputStream input) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        boolean seen = false, overflow = false, terminated = false;
        for (int b; (b = input.read()) != -1;) {
            seen = true;
            if (b == '\n') { terminated = true; break; }
            if (output.size() < MAX_LINE) output.write(b);
            else overflow = true;
        }
        if (!seen) return null;
        return overflow || !terminated ? new byte[0] : output.toByteArray();
    }

    private static void emit(Map<String, Object> output) {
        System.out.println(JSON.writeValueAsString(output));
        System.out.flush();
    }

    public static void main(String[] ignored) {
        Config config;
        try {
            config = Config.from(System.getenv());
        } catch (Exception e) {
            emit(Map.of("error", "invalid"));
            return;
        }
        try (InputStream input = new BufferedInputStream(System.in)) {
            for (byte[] raw; (raw = line(input)) != null;) {
                Action action;
                try { action = parse(raw); }
                catch (Exception e) { emit(Map.of("error", "invalid")); continue; }
                try { emit(execute(config, action)); }
                catch (Exception e) { emit(Map.of("error", "unavailable")); }
            }
        } catch (IOException e) {
            emit(Map.of("error", "unavailable"));
        }
    }
}
