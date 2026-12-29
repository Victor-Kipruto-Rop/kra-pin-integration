package ke.co.krapin.fixture;

import org.junit.jupiter.api.Test;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class FixtureCliTest {
    private static final String HASH = "a".repeat(64);
    private static byte[] bytes(String s) { return s.getBytes(StandardCharsets.UTF_8); }

    private static Map<String, String> environment() {
        return Map.of("KRA_PHASE3_FIXTURE", "1", "KRA_PHASE3_HOST", "127.0.0.1",
                "KRA_PHASE3_PORT", "54322", "KRA_PHASE3_DATABASE", "kra_phase3_fixture",
                "KRA_PHASE3_USER", "fixture_dispatch_login", "KRA_PHASE3_PASSWORD", "synthetic-ephemeral");
    }

    private static String dispatch() {
        return """
                {"action":"dispatch","credential":"%s","operation":"kra:synthetic-read","context":"%s","purpose":"%s","idem_key":null,"fingerprint":null,"ticket":null}
                """.formatted(HASH, HASH, HASH).trim();
    }

    private static String finish() {
        return """
                {"action":"finish","tenant":"%s","operation":"oscu:synthetic-mutation","idem_key":"%s","ticket":"%s","state":"unknown"}
                """.formatted(HASH, HASH, HASH).trim();
    }

    @Test void explicitLocalFixtureConfigOnly() {
        var config = FixtureCli.Config.from(environment());
        assertEquals(54322, config.port());
        assertFalse(config.toString().contains(config.password()));
        for (String key : environment().keySet()) {
            var altered = new HashMap<>(environment());
            altered.remove(key);
            assertThrows(IllegalArgumentException.class, () -> FixtureCli.Config.from(altered));
        }
        for (var entry : Map.of("KRA_PHASE3_HOST", "localhost",
                "KRA_PHASE3_DATABASE", "postgres", "KRA_PHASE3_USER", "postgres",
                "KRA_PHASE3_PORT", "0", "KRA_PHASE3_FIXTURE", "true").entrySet()) {
            var altered = new HashMap<>(environment());
            altered.put(entry.getKey(), entry.getValue());
            assertThrows(IllegalArgumentException.class, () -> FixtureCli.Config.from(altered));
        }
    }

    @Test void strictEnvironmentAndUtf8PasswordLimits() {
        for (String key : new String[]{"PGHOST", "PGPASSWORD", "PGSERVICE", "PGOPTIONS"}) {
            var altered = new HashMap<>(environment());
            altered.put(key, "");
            assertThrows(IllegalArgumentException.class, () -> FixtureCli.Config.from(altered));
        }
        for (String port : new String[]{"05432", "00001", "65536", "+5432", " 5432"}) {
            var altered = new HashMap<>(environment());
            altered.put("KRA_PHASE3_PORT", port);
            assertThrows(IllegalArgumentException.class, () -> FixtureCli.Config.from(altered));
        }
        for (String password : new String[]{"", "\u0000", "é".repeat(2049), "\uD800"}) {
            assertThrows(IllegalArgumentException.class, () -> new FixtureCli.Config(5432, password));
        }
        assertEquals(" ", new FixtureCli.Config(5432, " ").password());
        assertEquals(4096, new FixtureCli.Config(5432, "é".repeat(2048)).password().getBytes(StandardCharsets.UTF_8).length);
    }

    @Test void exactReadInputWithNullableIdempotency() throws Exception {
        FixtureCli.Dispatch d = assertInstanceOf(FixtureCli.Dispatch.class, FixtureCli.parse(bytes(dispatch())));
        assertEquals(HASH, d.credential());
        assertEquals("kra:synthetic-read", d.operation());
        assertNull(d.idemKey());
        assertNull(d.fingerprint());
        assertNull(d.ticket());
    }

    @Test void dispatchIdempotencyAllNullOrAllDigests() throws Exception {
        String mutation = dispatch().replace(":null", ":\"" + HASH + "\"");
        assertNotNull(assertInstanceOf(FixtureCli.Dispatch.class, FixtureCli.parse(bytes(mutation))).ticket());
        for (String key : new String[]{"idem_key", "fingerprint", "ticket"}) {
            String mixed = mutation.replace("\"" + key + "\":\"" + HASH + "\"", "\"" + key + "\":null");
            assertThrows(IllegalArgumentException.class, () -> FixtureCli.parse(bytes(mixed)));
        }
    }

    @Test void exactFinishInputOnlyKnownStates() throws Exception {
        FixtureCli.Finish f = assertInstanceOf(FixtureCli.Finish.class, FixtureCli.parse(bytes(finish())));
        assertEquals("unknown", f.state());
        assertEquals("completed", assertInstanceOf(FixtureCli.Finish.class,
                FixtureCli.parse(bytes(finish().replace("unknown", "completed")))).state());
        assertThrows(IllegalArgumentException.class, () -> FixtureCli.parse(bytes(finish().replace("unknown", "pending"))));
        assertThrows(IllegalArgumentException.class, () -> FixtureCli.parse(bytes(finish().replace("\"ticket\":\"" + HASH + "\"", "\"ticket\":null"))));
    }

    @Test void rejectMaliciousOrAmbiguousInputBeforeDatabaseConnection() {
        for (String bad : new String[]{
                dispatch().replace("synthetic-read", "READ"),
                dispatch().replace("kra:", "http:"),
                dispatch().replace("kra:synthetic-read", "kra:x'); SELECT 1;--"),
                dispatch().replace(HASH, HASH.toUpperCase()),
                dispatch().replace("\"context\":\"" + HASH + "\"", "\"context\":null"),
                dispatch().replace("\"fingerprint\":null,", ""),
                dispatch().replace("\"ticket\":null", "\"ticket\":null,\"extra\":true"),
                dispatch().replace("\"ticket\":null", "\"ticket\":null,\"ticket\":null"),
                dispatch() + "{}",
                dispatch().replace("\"ticket\":null", "\"ticket\":NaN"),
                dispatch().replace("\"dispatch\"", "\"finish\""),
                dispatch().replace("\"credential\":\"" + HASH + "\"", "\"credential\":123")
        }) assertThrows(Exception.class, () -> FixtureCli.parse(bytes(bad)));
    }

    @Test void malformedUtf8AndOversizeRejected() {
        assertThrows(Exception.class, () -> FixtureCli.parse(new byte[]{(byte) 0xc3, 0x28}));
        byte[] oversize = new byte[FixtureCli.MAX_LINE + 1];
        Arrays.fill(oversize, (byte) ' ');
        assertThrows(IllegalArgumentException.class, () -> FixtureCli.parse(oversize));
    }

    @Test void overflowLineDrainedAndFollowingLineRemainsIntact() throws Exception {
        var input = new ByteArrayInputStream(bytes("x".repeat(FixtureCli.MAX_LINE + 1) + "\n" + dispatch() + "\n"));
        assertEquals(0, FixtureCli.line(input).length);
        assertArrayEquals(bytes(dispatch()), FixtureCli.line(input));
        assertNull(FixtureCli.line(input));
    }
    @Test void exactPayloadLimitAndMandatoryLineTerminator() throws Exception {
        var full = bytes(dispatch() + " ".repeat(FixtureCli.MAX_LINE - dispatch().length()));
        assertInstanceOf(FixtureCli.Dispatch.class, FixtureCli.parse(full));
        assertArrayEquals(full, FixtureCli.line(new ByteArrayInputStream(bytes(new String(full, StandardCharsets.UTF_8) + "\n"))));
        var truncated = new ByteArrayInputStream(bytes(dispatch()));
        assertEquals(0, FixtureCli.line(truncated).length);
        assertNull(FixtureCli.line(truncated));
    }

}
