package ke.co.krapin.oscu;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;
import org.mockito.MockMakers;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.core.type.TypeReference;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class Phase4OscuExamplesTest {
    private static final ObjectMapper JSON=new ObjectMapper();
    private static final String BASE="https://sbx.kra.go.ke/etims-oscu/api/v1";
    private static final String TOKEN="https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials";
    private static final Map<String,String> CONTEXT=Map.of("tin","fixture-tin","bhfId","fixture-branch","cmcKey","fixture-device");

    private static JsonNode fixture() {
        try {return JSON.readTree(Path.of("../../contracts/fixtures/phase4-oscu-examples.json").toFile());}
        catch(Exception e){throw new IllegalStateException("Missing Phase 4 example fixture",e);}
    }
    private static List<JsonNode> operations() {
        var list=new ArrayList<JsonNode>();fixture().path("operations").forEach(list::add);return list;
    }
    private static Map<String,Object> payload(JsonNode operation) {
        return JSON.convertValue(operation.path("payload"),new TypeReference<Map<String,Object>>(){});
    }
    private static byte[] body(HttpRequest req)throws Exception {
        var output=new ByteArrayOutputStream();
        CompletableFuture<byte[]> done=new CompletableFuture<>();
        req.bodyPublisher().orElseThrow().subscribe(new Flow.Subscriber<ByteBuffer>() {
            @Override public void onSubscribe(Flow.Subscription sub){sub.request(Long.MAX_VALUE);}
            @Override public void onNext(ByteBuffer b){byte[] bytes=new byte[b.remaining()];b.get(bytes);output.writeBytes(bytes);}
            @Override public void onError(Throwable t){done.completeExceptionally(t);}
            @Override public void onComplete(){done.complete(output.toByteArray());}
        });
        return done.get(2,TimeUnit.SECONDS);
    }
    private static HttpResponse<String> response(int status,String contents) {
        @SuppressWarnings("unchecked")
        HttpResponse<String> result=mock(HttpResponse.class,withSettings().mockMaker(MockMakers.SUBCLASS));
        when(result.statusCode()).thenReturn(status);when(result.body()).thenReturn(contents);return result;
    }
    private static final class Transport {
        final HttpClient http=mock(HttpClient.class,withSettings().mockMaker(MockMakers.SUBCLASS));
        final AtomicInteger tokenRequests=new AtomicInteger(),effectRequests=new AtomicInteger();
        Transport(JsonNode operation,int status,String result)throws Exception{
            var tokenResponse=response(200,"{\"access_token\":\"fixture-token\",\"expires_in\":3600}");
            var effectResponse=response(status,result);
            when(http.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(call->{
                        HttpRequest request=call.getArgument(0);
                        if(TOKEN.equals(request.uri().toString())){
                            tokenRequests.incrementAndGet();
                            assertEquals("GET",request.method());
                            assertEquals("Basic "+Base64.getEncoder().encodeToString("fixture-consumer:fixture-secret".getBytes(StandardCharsets.UTF_8)),request.headers().firstValue("Authorization").orElseThrow());
                            return tokenResponse;
                        }
                        effectRequests.incrementAndGet();
                        assertEquals(BASE+operation.path("path").asText(),request.uri().toString());
                        assertEquals(operation.path("method").asText(),request.method());
                        assertEquals("Bearer fixture-token",request.headers().firstValue("Authorization").orElseThrow());
                        assertEquals("application/json",request.headers().firstValue("Accept").orElseThrow());
                        assertEquals("application/json",request.headers().firstValue("Content-Type").orElseThrow());
                        Set<String> expectedHeaders=new HashSet<>(Set.of("accept","content-type","authorization"));
                        for(JsonNode header:operation.path("headers")){
                            String name=header.asText();expectedHeaders.add(name.toLowerCase(Locale.ROOT));
                            assertEquals("apigee_app_id".equals(name)?"fixture-app":CONTEXT.get(name),request.headers().firstValue(name).orElseThrow());
                        }
                        var actualHeaders=new HashSet<String>();request.headers().map().keySet().forEach(n->actualHeaders.add(n.toLowerCase(Locale.ROOT)));
                        assertEquals(expectedHeaders,actualHeaders);
                        assertEquals(operation.path("payload"),JSON.readTree(body(request)));
                        return effectResponse;
                    });
        }
        DirectOscuClient client()throws Exception{return new DirectOscuClient("fixture-consumer","fixture-secret","fixture-app",http);}
    }
    @Test void exampleEvidenceNotSchemaOrSuccessContract(){
        JsonNode root=fixture();
        assertEquals("offline-example-shape-only",root.path("scope").asText());
        assertEquals(BASE,root.path("base_url").asText());
        List<JsonNode> ops=operations();
        assertEquals(23,ops.size());
        assertEquals(23,ops.stream().map(o->o.path("id").asText()).distinct().count());
        assertEquals(11,ops.stream().filter(o->o.path("mutates").asBoolean()).count());
        for(JsonNode op:ops)assertEquals(0,op.path("response_examples").asInt());
        JsonNode insurance=ops.stream().filter(o->o.path("id").asText().equals("branch-insurance-information")).findFirst().orElseThrow();
        // The redacted normalized fixture preserves the example's field name and its malformed-source flag.
        // This is not proof that the field is accepted or that any payload is valid in KRA.
        assertFalse(insurance.path("raw_json_valid").asBoolean());
        assertTrue(insurance.path("payload").has("isrccNm"));
    }
    @TestFactory Stream<DynamicTest> all23SyntheticOperationRequests(){
        return operations().stream().map(op->DynamicTest.dynamicTest(op.path("id").asText(),()->{
            var t=new Transport(op,200,"{\"fixture\":true}");
            var client=t.client();
            boolean mutates=op.path("mutates").asBoolean();
            Map<String,String> context=op.path("id").asText().equals("oscu-initialization")?Map.of():CONTEXT;
            assertTrue(client.invoke(op.path("id").asText(),payload(op),context,mutates).path("fixture").asBoolean());
            assertEquals(1,t.tokenRequests.get());assertEquals(1,t.effectRequests.get());
        }));
    }
    @TestFactory Stream<DynamicTest> everyWriteRequiresConfirmationAndClassifiesUncertainty(){
        record Scenario(int status,String body){}
        List<Scenario> scenarios=List.of(new Scenario(401,"{}"),new Scenario(400,"{}"),new Scenario(302,"{}"),
                new Scenario(503,"{}"),new Scenario(200,"bad-json"),new Scenario(204,""),
                new Scenario(200,"[]"),new Scenario(200,"{\"x\":1,\"x\":2}"),
                new Scenario(200,"{} {}"),new Scenario(200,"{\"large\":\""+"x".repeat(65_536)+"\"}"));
        return operations().stream().filter(op->op.path("mutates").asBoolean()).map(op->DynamicTest.dynamicTest(op.path("id").asText(),()->{
            Map<String,String> context=op.path("id").asText().equals("oscu-initialization")?Map.of():CONTEXT;
            String id=op.path("id").asText();
            for(var scenario:scenarios){
                var t=new Transport(op,scenario.status(),scenario.body());var client=t.client();
                assertThrows(IllegalArgumentException.class,()->client.invoke(id,payload(op),context,false));
                assertEquals(0,t.tokenRequests.get());assertEquals(0,t.effectRequests.get());
                assertThrows(DirectOscuClient.UnknownOutcomeException.class,()->client.invoke(id,payload(op),context,true));
                assertEquals(1,t.tokenRequests.get());assertEquals(1,t.effectRequests.get(),"never replay");
            }
            // Simulated socket failure after a mutation attempt is likewise ambiguous.
            HttpClient broken=mock(HttpClient.class,withSettings().mockMaker(MockMakers.SUBCLASS));
            AtomicInteger sends=new AtomicInteger();
            var token=response(200,"{\"access_token\":\"fixture-token\",\"expires_in\":3600}");
            when(broken.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(call->{if(sends.incrementAndGet()==1)return token;throw new IOException("synthetic");});
            var client=new DirectOscuClient("fixture-consumer","fixture-secret","fixture-app",broken);
            assertThrows(DirectOscuClient.UnknownOutcomeException.class,()->client.invoke(id,payload(op),context,true));
            assertEquals(2,sends.get(),"one token and one attempted effect only");
        }));
    }
}
