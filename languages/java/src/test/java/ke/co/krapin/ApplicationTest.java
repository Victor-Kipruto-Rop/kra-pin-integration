package ke.co.krapin;
import org.junit.jupiter.api.Test;import static org.junit.jupiter.api.Assertions.*;
class ApplicationTest {@Test void applicationHasSandboxOrProductionBase(){var app=new Application();assertTrue(app.base.equals("https://sbx.kra.go.ke")||app.base.equals("https://api.kra.go.ke"));} @Test void catalogContainsAll22Services(){assertEquals(22,Application.SERVICES.size());} @Test void getCatalogPayloadIsEncodedAsQuery(){var app=new Application();var uri=app.targetUri("https://sbx.kra.go.ke/","/checker",java.util.Map.of("pin","A 1"),"GET");assertEquals("pin=A%201",uri.getRawQuery());} @Test void idempotencyFingerprintIsStableAndPayloadSensitive(){var app=new Application();assertEquals(app.idemDigest("{\"a\":1,\"b\":2}"),app.idemDigest("{\"a\":1,\"b\":2}"));assertNotEquals(app.idemDigest("{\"a\":1}"),app.idemDigest("{\"a\":2}"));} @Test void invalidProxyKeyIsRejectedBeforeUpstreamCall(){var app=new Application();var response=app.invoke("pin-checker-by-pin",null,null,java.util.Map.of("consent",true,"payload",java.util.Map.of()));assertEquals(401,response.getStatusCode().value());}
 @Test void productionAndDisabledConsentRejected(){
  assertThrows(IllegalStateException.class,()->new Application(java.util.Map.of("KRA_ENVIRONMENT","production","KRA_MOCK","false")));
  assertThrows(IllegalStateException.class,()->new Application(java.util.Map.of("REQUIRE_CONSENT","false")));
  assertThrows(IllegalStateException.class,()->new Application(java.util.Map.of("KRA_MOCK","typo")));
 }
 Application live(String... allowed){
  String fingerprint=new Application(java.util.Map.of()).idemDigest("synthetic-proxy-key");
  String names=java.util.Arrays.stream(allowed).map(x->"\""+x+"\"").collect(java.util.stream.Collectors.joining(","));
  return new Application(java.util.Map.of("KRA_MOCK","false","KRA_PIN_CONSUMER_KEY","synthetic","KRA_PIN_CONSUMER_SECRET","synthetic","PROXY_API_KEYS","synthetic-proxy-key","PROXY_API_KEY_SCOPES_JSON","{\""+fingerprint+"\":["+names+"]}"));
 }
 @Test void liveMissingScopeOrContractDenied(){
  var app=live("pin-checker-by-pin");
  var payload=java.util.Map.<String,Object>of("consent",true,"payload",java.util.Map.of());
  assertEquals(403,app.invoke("tax-compliance-certificate-checker","synthetic-proxy-key",null,payload).getStatusCode().value());
  assertEquals(501,app.invoke("pin-checker-by-pin","synthetic-proxy-key",null,payload).getStatusCode().value());
  assertEquals(501,app.pin("synthetic-proxy-key",new Application.Body("A000000000B",null,null,true)).getStatusCode().value());
 }
 @Test void concurrentLiveMutationsNeverDispatched() throws Exception{
  var app=live("nil-return-filing");
  var payload=java.util.Map.<String,Object>of("consent",true,"payload",java.util.Map.of("synthetic",true));
  assertEquals(400,app.invoke("nil-return-filing","synthetic-proxy-key",null,payload).getStatusCode().value());
  try(var executor=java.util.concurrent.Executors.newFixedThreadPool(2)){
   java.util.concurrent.Callable<Integer> request=()->app.invoke("nil-return-filing","synthetic-proxy-key","synthetic-idempotency",payload).getStatusCode().value();
   var first=executor.submit(request);var second=executor.submit(request);
   assertEquals(501,first.get());assertEquals(501,second.get());
  }
 }
 @Test void mockPinDoesNotRequireLiveScopeButRequiresConsent(){
  var app=new Application(java.util.Map.of("PROXY_API_KEYS","synthetic-proxy-key"));
  assertEquals(400,app.pin("synthetic-proxy-key",new Application.Body("A000000000B",null,null,false)).getStatusCode().value());
  var result=app.pin("synthetic-proxy-key",new Application.Body("A000000000B",null,null,true));
  assertEquals(200,result.getStatusCode().value());
  assertTrue(((Application.Result)result.getBody()).found());
  assertTrue(((Application.Result)result.getBody()).mock());
 }
}
