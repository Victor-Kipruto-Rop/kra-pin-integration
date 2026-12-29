package ke.co.krapin;
import org.springframework.boot.*;import org.springframework.boot.autoconfigure.*;import org.springframework.web.bind.annotation.*;import org.springframework.web.client.RestClient;import org.springframework.http.*;import tools.jackson.core.type.TypeReference;import tools.jackson.databind.ObjectMapper;import org.springframework.http.client.JdkClientHttpRequestFactory;import org.springframework.web.util.UriComponentsBuilder;import java.net.http.HttpClient;import java.net.URI;import java.time.*;import java.util.*;import java.util.concurrent.*;
@SpringBootApplication @RestController
public class Application {
 final Map<String,String> config;
 final String env, base;
 final boolean mock;
 static JdkClientHttpRequestFactory requestFactory(){
  HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5))
   .followRedirects(HttpClient.Redirect.NEVER).build();
  JdkClientHttpRequestFactory f=new JdkClientHttpRequestFactory(client);
  f.setReadTimeout(Duration.ofSeconds(15));return f;
 }
 final RestClient http=RestClient.builder().requestFactory(requestFactory()).build();
 final Map<String,Token> cache=new ConcurrentHashMap<>();
 final Map<String,ArrayDeque<Instant>> hits=new ConcurrentHashMap<>();
 final ObjectMapper mapper=new ObjectMapper();
 final Map<String,Set<String>> scopes;
 record Token(String value,Instant expires){}
 record Body(String pin,String taxpayer_id,String taxpayer_type,Boolean consent){}
 record Result(boolean found,String pin,String taxpayer_name,String environment,boolean mock,Object raw){}
 public Application(){this(System.getenv());}
 Application(Map<String,String> config){
  this.config=Map.copyOf(config);
  env=config.getOrDefault("KRA_ENVIRONMENT","sandbox");
  String mode=config.getOrDefault("KRA_MOCK","true");
  if(!Set.of("true","false").contains(mode))throw new IllegalStateException("KRA_MOCK must be true or false");
  mock=Boolean.parseBoolean(mode);
  base="https://sbx.kra.go.ke";
  if(!env.equals("sandbox"))throw new IllegalStateException("Only sandbox is supported until production approval and durable authorization controls");
  if(!config.getOrDefault("REQUIRE_CONSENT","true").equals("true"))throw new IllegalStateException("Consent enforcement cannot be disabled");
  scopes=parseScopes(config.getOrDefault("PROXY_API_KEY_SCOPES_JSON","{}"));
  if(!mock){
   if(config.getOrDefault("KRA_PIN_CONSUMER_KEY","").isBlank()||config.getOrDefault("KRA_PIN_CONSUMER_SECRET","").isBlank())
    throw new IllegalStateException("KRA credentials required when mock mode is disabled");
   if(scopes.isEmpty())throw new IllegalStateException("Live sandbox requires explicit proxy key scopes");
  }
 }
 Map<String,Set<String>> parseScopes(String json){
  try{
   Map<String,List<String>> supplied=mapper.readValue(json,new TypeReference<>(){});
   Map<String,Set<String>> output=new HashMap<>();
   for(var entry:supplied.entrySet()){
    if(!entry.getKey().matches("[0-9a-f]{64}")||entry.getValue()==null
      ||!SERVICES.keySet().containsAll(entry.getValue()))throw new IllegalArgumentException();
    output.put(entry.getKey(),Set.copyOf(entry.getValue()));
   }
   return Map.copyOf(output);
  }catch(Exception e){throw new IllegalStateException("Invalid PROXY_API_KEY_SCOPES_JSON");}
 }
 boolean permitted(String key,String service){return mock||scopes.getOrDefault(idemDigest(key),Set.of()).contains(service);}
 public static void main(String[] a){
  if(System.getenv().getOrDefault("PROXY_API_KEYS","").isBlank())throw new IllegalStateException("PROXY_API_KEYS required");
  SpringApplication.run(Application.class,a);
 }

 static final Map<String,Boolean> SERVICES=Map.ofEntries(
 Map.entry("authorization",false),Map.entry("pin-checker-by-pin",false),Map.entry("pin-checker-by-id",false),Map.entry("fetch-taxpayer-obligations",false),Map.entry("know-kra-tax-service-office",false),Map.entry("tax-compliance-certificate-application",true),Map.entry("tax-compliance-certificate-checker",false),Map.entry("vat-exemption-checker",false),Map.entry("it-exemption-checker",false),Map.entry("nil-return-filing",true),Map.entry("tot-return-filing",true),Map.entry("income-tax-withholding-prn-generation",true),Map.entry("vat-withholding-prn-generation",true),Map.entry("rental-withholding-prn-generation",true),Map.entry("excise-license-checker-by-pin",false),Map.entry("excise-license-checker-by-certificate-number",false),Map.entry("customs-declaration-status-checker",false),Map.entry("customs-tax-calculator",false),Map.entry("import-certificate-checker-by-pin",false),Map.entry("import-certificate-checker-by-cert-number",false),Map.entry("invoice-checker",false),Map.entry("etims-oscu-integrator-automated-testing",true));
 // A test-source bean can substitute the controller's protected-service backend.
 // No default implementation or environment-controlled activation exists in the executable jar.
 public interface FixtureRoute { ResponseEntity<?> invoke(String service, jakarta.servlet.http.HttpServletRequest request); }
 private FixtureRoute fixtureRoute;
 @org.springframework.beans.factory.annotation.Autowired(required=false)
 void setFixtureRoute(FixtureRoute route){fixtureRoute=route;}
 @PostMapping("/v1/kra/{service}") ResponseEntity<?> invokeHttp(@PathVariable String service,@RequestHeader(value="X-API-Key",required=false)String key,@RequestHeader(value="Idempotency-Key",required=false)String idem,@RequestBody Map<String,Object> body,jakarta.servlet.http.HttpServletRequest request){
  if(fixtureRoute!=null)return fixtureRoute.invoke(service,request);
  return invoke(service,key,idem,body);
 }
 ResponseEntity<?> invoke(String service,String key,String idem,Map<String,Object> body){
  if(!authorized(key))return ResponseEntity.status(401).body(Map.of("detail","Invalid or missing X-API-Key"));if(!rate(key))return ResponseEntity.status(429).body(Map.of("detail","Rate limit exceeded"));
  if(!SERVICES.containsKey(service))return ResponseEntity.status(404).body(Map.of("detail","Unknown KRA service"));if(body==null||!Boolean.TRUE.equals(body.get("consent")))return ResponseEntity.badRequest().body(Map.of("detail","consent must be true"));
  if(!(body.get("payload") instanceof Map))return ResponseEntity.unprocessableEntity().body(Map.of("detail","payload must be a JSON object"));
  if(SERVICES.get(service)&&(idem==null||idem.length()<16||idem.length()>128))return ResponseEntity.badRequest().body(Map.of("detail","Idempotency-Key (16-128 chars) is required"));
  if(!permitted(key,service))return ResponseEntity.status(403).body(err("service_forbidden","API key is not scoped to this service"));
  if(mock)return ResponseEntity.status(501).body(err("mock_service_not_implemented","No fabricated live result"));
  if(SERVICES.get(service))return ResponseEntity.status(501).body(err("mutation_disabled","Mutations require durable idempotency and authorized taxpayer context"));
  if(service.equals("authorization")){
   try{
    token(config.get("KRA_PIN_CONSUMER_KEY"),config.get("KRA_PIN_CONSUMER_SECRET"));
    return ResponseEntity.ok(Map.of("authorized",true,"token_type","Bearer"));
   }catch(Exception e){return ResponseEntity.status(502).body(err("authorization_failed","KRA authorization failed"));}
  }
  // Generic upstream responses have no verified field-level schema, and must never
  // be forwarded as a successful result or expose raw taxpayer data.
  return ResponseEntity.status(501).body(err("response_contract_unverified","Verified service response schema and taxpayer authorization required"));

 }

 @GetMapping("/health") Map<String,Object> health(){return Map.of("status","ok","environment",env,"mock",mock);}
 @PostMapping("/v1/pin/verify") ResponseEntity<?> pin(@RequestHeader(value="X-API-Key",required=false)String k,@RequestBody Body b){return verify(k,b,false);}
 @PostMapping("/v1/pin/verify-by-id") ResponseEntity<?> byId(@RequestHeader(value="X-API-Key",required=false)String k,@RequestBody Body b){return verify(k,b,true);}
 ResponseEntity<?> verify(String k,Body b,boolean id){
  if(!authorized(k))return ResponseEntity.status(401).body(Map.of("detail","Invalid or missing X-API-Key"));if(!rate(k))return ResponseEntity.status(429).body(Map.of("detail","Rate limit exceeded"));
  if(b==null||!Boolean.TRUE.equals(b.consent()))return ResponseEntity.badRequest().body(Map.of("detail","consent must be true"));
  if(!permitted(k,id?"pin-checker-by-id":"pin-checker-by-pin"))
   return ResponseEntity.status(403).body(err("service_forbidden","API key is not scoped to this service"));
  String value=id?b.taxpayer_id():b.pin();
  if(value==null||value.length()<(id?5:9)||value.length()>20||!value.matches("[A-Za-z0-9]+"))
   return ResponseEntity.unprocessableEntity().body(Map.of("detail","Invalid identifier format"));
  value=value.toUpperCase(Locale.ROOT);
  if(mock){boolean found=id?value.equals("00000000"):value.equals("A000000000B");return ResponseEntity.ok(new Result(found,found?"A000000000B":null,found?"DEMO T*****":null,env,true,null));}
  // The legacy response mapping is still a sample assumption, and no taxpayer
  // authorization binding is established. Do not call or report a live lookup.
  return ResponseEntity.status(501).body(err("response_contract_unverified","Verified PIN contract and taxpayer authorization required"));

 }
 URI targetUri(String upstreamBase,String path,Object payload,String method){
  String normalized=upstreamBase.replaceAll("/+$","")+path;
  var builder=UriComponentsBuilder.fromUriString(normalized);
  if(method.equals("GET")&&payload instanceof Map<?,?> values){
   for(var entry:values.entrySet()){
    Object value=entry.getValue();
    if(value instanceof Map<?,?>||value instanceof Collection<?>)throw new IllegalArgumentException("GET query payload values must be scalar");
    if(value!=null)builder.queryParam(Objects.toString(entry.getKey()),value);
   }
  }
  return builder.build().encode().toUri();
 }
 String idemDigest(String value){try{return java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(value.getBytes(java.nio.charset.StandardCharsets.UTF_8)));}catch(Exception e){throw new IllegalStateException(e);}}
 Map<String,Object> err(String c,String m){return Map.of("error",Map.of("code",c,"message",m));}
 synchronized String token(String k,String s){String identity=idemDigest(k.length()+":"+k+":"+s);Token t=cache.get(identity);if(t!=null&&t.expires().isAfter(Instant.now().plusSeconds(60)))return t.value();Map d=http.get().uri(base+"/v1/token/generate?grant_type=client_credentials").headers(h->h.setBasicAuth(k,s)).retrieve().body(Map.class);if(d==null||!(d.get("access_token") instanceof String v)||v.isBlank())throw new IllegalStateException("Missing token");long ttl=Long.parseLong(Objects.toString(d.get("expires_in"),"0"));if(ttl<=0||ttl>86400)throw new IllegalStateException("Invalid token expiration");cache.put(identity,new Token(v,Instant.now().plusSeconds(ttl)));return v;}
 boolean authorized(String k){if(k==null)return false;return Arrays.stream(config.getOrDefault("PROXY_API_KEYS","").split(",")).map(String::trim).filter(x->!x.isEmpty()).anyMatch(x->java.security.MessageDigest.isEqual(x.getBytes(java.nio.charset.StandardCharsets.UTF_8),k.getBytes(java.nio.charset.StandardCharsets.UTF_8)));}
 synchronized boolean rate(String k){var q=hits.computeIfAbsent(idemDigest(k),x->new ArrayDeque<>());Instant cut=Instant.now().minusSeconds(60);while(!q.isEmpty()&&q.peek().isBefore(cut))q.poll();if(q.size()>=30)return false;q.add(Instant.now());return true;}
}
