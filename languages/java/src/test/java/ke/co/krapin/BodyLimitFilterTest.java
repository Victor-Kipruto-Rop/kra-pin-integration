package ke.co.krapin;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import jakarta.servlet.http.HttpServletRequest;

import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.jupiter.api.Assertions.*;

class BodyLimitFilterTest {
    @Test void chunkedOverLimitIsRejected() throws Exception {
        var request = new MockHttpServletRequest("POST", "/v1/kra/nil-return-filing") {
            @Override public long getContentLengthLong() { return -1; }
        };
        request.setContent(new byte[BodyLimitFilter.LIMIT + 1]);
        var response = new MockHttpServletResponse();
        AtomicBoolean called = new AtomicBoolean();
        new BodyLimitFilter().doFilter(request, response, (r, s) -> called.set(true));
        assertEquals(413, response.getStatus());
        assertFalse(called.get());
    }
    @Test void boundedBodyRemainsReadable() throws Exception {
        var request = new MockHttpServletRequest("POST", "/v1/pin/verify");
        byte[] body = "{\"consent\":true}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
        request.setContent(body);
        new BodyLimitFilter().doFilter(request, new MockHttpServletResponse(), (r, s) ->
                assertArrayEquals(body, ((HttpServletRequest)r).getInputStream().readAllBytes()));
    }
}
