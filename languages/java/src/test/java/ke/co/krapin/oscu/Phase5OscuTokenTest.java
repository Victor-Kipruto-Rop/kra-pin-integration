package ke.co.krapin.oscu;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.DynamicTest;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import java.nio.file.Path;
import java.util.stream.Stream;
import org.mockito.MockMakers;
import java.io.IOException;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class Phase5OscuTokenTest {
    private static final Map<String,String> CONTEXT=Map.of("tin","fixture-tin","bhfId","fixture-branch","cmcKey","fixture-device");
    private static final String TOKEN_URL="https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials";

    private static HttpResponse<String> response(int status,String body) {
        @SuppressWarnings("unchecked")
        HttpResponse<String> r=mock(HttpResponse.class,withSettings().mockMaker(MockMakers.SUBCLASS));
        when(r.statusCode()).thenReturn(status);when(r.body()).thenReturn(body);return r;
    }
    private static String token(String value,int ttl){return "{\"access_token\":\""+value+"\",\"expires_in\":"+ttl+"}";}
    private static void read(DirectOscuClient c)throws Exception{c.invoke("branch-list",Map.of(),CONTEXT,false);}
    private static void write(DirectOscuClient c)throws Exception{c.invoke("save-item",Map.of(),CONTEXT,true);}
    private static DirectOscuClient client(HttpClient transport)throws Exception{return new DirectOscuClient("fixture","fixture","fixture-app",transport);}
    private static HttpClient transport(){return mock(HttpClient.class,withSettings().mockMaker(MockMakers.SUBCLASS));}
    private static boolean tokenRequest(HttpRequest request){return request.uri().toString().equals(TOKEN_URL);}

    @TestFactory Stream<DynamicTest> allSharedRawTokenVectors(){
        JsonNode root=new ObjectMapper().readTree(Path.of("../../contracts/fixtures/phase5-oscu-token-vectors.json").toFile());
        assertEquals("synthetic-token-fixture-only",root.path("scope").asText());
        var vectors=new ArrayList<JsonNode>();
        root.path("cases").forEach(vectors::add);
        assertEquals(57,vectors.size());
        assertEquals(9,vectors.stream().filter(v->v.path("accepted").asBoolean()).count());
        return vectors.stream().map(vector->DynamicTest.dynamicTest(vector.path("id").asText(),()->{
            var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();
            var tokenResponse=response(vector.path("http_status").asInt(),vector.path("body").asText());
            var ok=response(200,"{}");
            when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(call->{
                        HttpRequest request=call.getArgument(0);
                        if(tokenRequest(request)){tokens.incrementAndGet();return tokenResponse;}
                        effects.incrementAndGet();
                        String expected=new ObjectMapper().readTree(vector.path("body").asText()).path("access_token").asText();
                        assertEquals("Bearer "+expected,request.headers().firstValue("Authorization").orElseThrow());
                        return ok;
                    });
            var client=client(transport);
            if(vector.path("accepted").asBoolean()){read(client);assertEquals(1,effects.get());}
            else{assertThrows(IOException.class,()->read(client));assertEquals(0,effects.get());}
            assertEquals(1,tokens.get());
        }));
    }

    @Test void cachesValidTokenAndRefreshesShortTtl()throws Exception{
        for(int ttl:new int[]{3600,30}){
            var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();var headers=new ArrayList<String>();
            var ok=response(200,"{}");
            when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(call->{
                        HttpRequest request=call.getArgument(0);
                        if(tokenRequest(request))return response(200,token("fixture-token-"+tokens.incrementAndGet(),ttl));
                        effects.incrementAndGet();headers.add(request.headers().firstValue("Authorization").orElseThrow());return ok;
                    });
            var c=client(transport);read(c);read(c);
            assertEquals(2,effects.get());assertEquals(ttl==3600?1:2,tokens.get());
            assertEquals("Bearer fixture-token-1",headers.getFirst());
            assertEquals("Bearer fixture-token-"+(ttl==3600?1:2),headers.getLast());
        }
    }
    @Test void canonicalDecimalStringAndMaxTokenAreAccepted()throws Exception{
        var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();
        String value="x".repeat(4096);
        var tokenResponse=response(200,"{\"access_token\":\""+value+"\",\"expires_in\":\"86400\"}");
        var ok=response(200,"{}");
        when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                .thenAnswer(call->{
                    HttpRequest request=call.getArgument(0);
                    if(tokenRequest(request)){tokens.incrementAndGet();return tokenResponse;}
                    assertEquals("Bearer "+value,request.headers().firstValue("Authorization").orElseThrow());
                    effects.incrementAndGet();return ok;
                });
        var c=client(transport);read(c);read(c);assertEquals(1,tokens.get());assertEquals(2,effects.get());
    }
    @Test void unauthorizedMutationIsUnknownNeverReplayedAndNextExplicitCallRefreshes()throws Exception{
        var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();
        var denied=response(401,"{}");var ok=response(200,"{}");
        when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                .thenAnswer(call->{
                    HttpRequest request=call.getArgument(0);
                    if(tokenRequest(request))return response(200,token("fixture-token-"+tokens.incrementAndGet(),3600));
                    int count=effects.incrementAndGet();
                    assertEquals("Bearer fixture-token-"+count,request.headers().firstValue("Authorization").orElseThrow());
                    return count==1?denied:ok;
                });
        var c=client(transport);
        assertThrows(DirectOscuClient.UnknownOutcomeException.class,()->write(c));
        assertEquals(1,tokens.get());assertEquals(1,effects.get());
        read(c);assertEquals(2,tokens.get());assertEquals(2,effects.get());
    }
    @Test void invalidTokenAndAuthorizationFailureNeverDispatchOperation()throws Exception{
        record Scenario(int status,String body){}
        var invalid=List.of(new Scenario(401,token("fixture-token",3600)),new Scenario(503,token("fixture-token",3600)),
                new Scenario(302,token("fixture-token",3600)),new Scenario(200,""),new Scenario(200,"not-json"),
                new Scenario(200,"{}"),new Scenario(200,"null"),new Scenario(200,"[]"),
                new Scenario(200,"{\"access_token\":\"fixture-token\"}"),
                new Scenario(200,token("fixture-token",0)),new Scenario(200,token("fixture-token",-1)),
                new Scenario(200,token("fixture-token",86401)),new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":1.5}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":true}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":\"03600\"}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":\"3600.0\"}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":\" 3600\"}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":\"86401\"}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":9223372036854775808}"),
                new Scenario(200,token("",3600)),new Scenario(200,token("fixture token",3600)),
                new Scenario(200,token("x".repeat(4097),3600)),
                new Scenario(200,token("fixture-token",3600)+"{}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"access_token\":\"other\",\"expires_in\":3600}"),
                new Scenario(200,"{\"access_token\":\"fixture-token\",\"expires_in\":3600,\"pad\":\""+"x".repeat(65536)+"\"}"));
        for(var fixture:invalid){
            var transport=transport();var sends=new AtomicInteger();var invalidResponse=response(fixture.status(),fixture.body());
            when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                    .thenAnswer(call->{assertTrue(tokenRequest(call.getArgument(0)));sends.incrementAndGet();return invalidResponse;});
            var c=client(transport);assertThrows(IOException.class,()->write(c));assertEquals(1,sends.get());
        }
        var transport=transport();var sends=new AtomicInteger();
        when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                .thenAnswer(call->{assertTrue(tokenRequest(call.getArgument(0)));sends.incrementAndGet();throw new IOException("synthetic auth failure");});
        assertThrows(IOException.class,()->write(client(transport)));assertEquals(1,sends.get());
    }
    @Test void concurrentValidTokenRequestsAreSingleFlight()throws Exception{
        var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();
        var tokenResponse=response(200,token("fixture-token",3600));var ok=response(200,"{}");
        when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                .thenAnswer(call->{
                    HttpRequest request=call.getArgument(0);
                    if(tokenRequest(request)){tokens.incrementAndGet();Thread.sleep(100);return tokenResponse;}
                    effects.incrementAndGet();return ok;
                });
        DirectOscuClient c=client(transport);
        try(var pool=Executors.newFixedThreadPool(8)){
            var start=new CountDownLatch(1);var list=new ArrayList<Future<?>>();
            for(int i=0;i<8;i++)list.add(pool.submit(()->{start.await();read(c);return null;}));
            start.countDown();for(var task:list)task.get(5,TimeUnit.SECONDS);
        }
        assertEquals(1,tokens.get());assertEquals(8,effects.get());
    }
    @Test void staleUnauthorizedResponseCannotEvictNewTokenGeneration()throws Exception{
        var transport=transport();var tokens=new AtomicInteger();var effects=new AtomicInteger();
        var firstEffect=new CountDownLatch(1);var allowOldUnauthorized=new CountDownLatch(1);
        var stale=response(401,"{}");var ok=response(200,"{}");
        when(transport.send(any(HttpRequest.class),org.mockito.ArgumentMatchers.<HttpResponse.BodyHandler<String>>any()))
                .thenAnswer(call->{
                    HttpRequest request=call.getArgument(0);
                    if(tokenRequest(request)){int n=tokens.incrementAndGet();return response(200,token("fixture-token-"+n,n==1?30:3600));}
                    effects.incrementAndGet();String header=request.headers().firstValue("Authorization").orElseThrow();
                    if(header.equals("Bearer fixture-token-1")){firstEffect.countDown();assertTrue(allowOldUnauthorized.await(5,TimeUnit.SECONDS));return stale;}
                    assertEquals("Bearer fixture-token-2",header);return ok;
                });
        var c=client(transport);
        try(var pool=Executors.newSingleThreadExecutor()){
            var first=pool.submit(()->{assertThrows(IOException.class,()->read(c));return null;});
            try{assertTrue(firstEffect.await(5,TimeUnit.SECONDS));read(c);}
            finally{allowOldUnauthorized.countDown();}
            first.get(5,TimeUnit.SECONDS);read(c);
        }
        assertEquals(2,tokens.get());assertEquals(3,effects.get());
    }
}
