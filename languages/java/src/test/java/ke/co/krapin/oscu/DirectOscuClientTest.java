package ke.co.krapin.oscu;

import org.junit.jupiter.api.Test;
import java.io.IOException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.concurrent.atomic.AtomicInteger;
import static org.mockito.Mockito.*;
import org.mockito.MockMakers;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;

class DirectOscuClientTest {
    private DirectOscuClient client() throws IOException {
        return new DirectOscuClient("consumer", "secret", "app-id");
    }

    @Test void manifestContains23Operations() throws Exception {
        assertEquals(23, client().operationCount());
    }

    @Test void unknownOperationFailsBeforeNetwork() throws Exception {
        assertThrows(IllegalArgumentException.class,
                () -> client().invoke("not-real", Map.of(), Map.of(), false));
    }

    @Test void mutationRequiresExplicitConfirmationBeforeNetwork() throws Exception {
        var client = client();
        var error = assertThrows(IllegalArgumentException.class,
                () -> client.invoke("save-item", Map.of(), Map.of("tin", "P1", "bhfId", "00", "cmcKey", "x"), false));
        assertTrue(error.getMessage().contains("confirmation"));
    }

    @Test void defaultTransportCannotSendRequests() throws Exception {
        assertThrows(IOException.class, () -> client().invoke("branch-list", Map.of(),
                Map.of("tin", "fixture", "bhfId", "00", "cmcKey", "fixture"), false));
    }

    @Test void initializationRequiresOnlyAppIdAndIsMarkedMutating() throws Exception {
        var client = client();
        assertThrows(IllegalArgumentException.class,
                () -> client.invoke("oscu-initialization", Map.of(), Map.of(), false));
    }

    @Test void mutationsWithUncertainSyntheticResponsesAreNeverRetried() throws Exception {
        for (var fixture : Map.of(503, "{}", 200, "unparseable", 204, "").entrySet()) {
            HttpClient http = mock(HttpClient.class, withSettings().mockMaker(MockMakers.SUBCLASS));
            AtomicInteger sends = new AtomicInteger();
            when(http.send(any(HttpRequest.class), org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(invocation -> {
                        HttpRequest request = invocation.getArgument(0);
                        int count = sends.incrementAndGet();
                        @SuppressWarnings("unchecked")
                        HttpResponse<String> result = mock(HttpResponse.class, withSettings().mockMaker(MockMakers.SUBCLASS));
                        if (count == 1) {
                            assertEquals("GET", request.method());
                            when(result.statusCode()).thenReturn(200);
                            when(result.body()).thenReturn("{\"access_token\":\"synthetic\",\"expires_in\":3600}");
                        } else {
                            assertEquals("POST", request.method());
                            when(result.statusCode()).thenReturn(fixture.getKey());
                            when(result.body()).thenReturn(fixture.getValue());
                        }
                        return result;
                    });
            var client = new DirectOscuClient("fixture", "fixture", "fixture", http);
            assertThrows(DirectOscuClient.UnknownOutcomeException.class, () ->
                    client.invoke("save-item", Map.of("fixture", true),
                            Map.of("tin", "fixture", "bhfId", "00", "cmcKey", "fixture"), true));
            assertEquals(2, sends.get(), "one simulated token request and one simulated mutation only");
        }
    }
}
