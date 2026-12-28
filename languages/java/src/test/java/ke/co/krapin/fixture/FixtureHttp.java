package ke.co.krapin.fixture;

import jakarta.servlet.*;
import jakarta.servlet.http.*;
import ke.co.krapin.Application;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.http.ResponseEntity;
import tools.jackson.databind.JsonNode;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.*;

import static java.nio.charset.StandardCharsets.UTF_8;

/** Test classpath only. Explicit bootstrap installs a restricted route adapter and input filter. */
public final class FixtureHttp {
    private static final String READ = "pin-checker-by-pin", WRITE = "nil-return-filing";
    private static final String ATTR = FixtureHttp.class.getName() + ".validated";
    private static final SecureRandom RANDOM = new SecureRandom();

    record Config(FixtureCli.Config db, int port, int effectPort, String token, byte[] hmac) {
        static Config from(Map<String,String> env) {
            FixtureCli.Config db = FixtureCli.Config.from(env);
            if (!"1".equals(env.get("KRA_PHASE3_HTTP"))) throw new IllegalArgumentException();
            int port = port(env.get("KRA_PHASE3_HTTP_PORT")), effect = port(env.get("KRA_PHASE3_EFFECT_PORT"));
            if (port == effect || port == db.port() || effect == db.port()) throw new IllegalArgumentException();
            String token = env.get("KRA_PHASE3_EFFECT_TOKEN"), key = env.get("KRA_PHASE3_HMAC_KEY");
            if (token == null || !token.matches("[0-9a-f]{64}") || key == null || !key.matches("[0-9a-f]{64}"))
                throw new IllegalArgumentException();
            return new Config(db, port, effect, token, HexFormat.of().parseHex(key));
        }
        private static int port(String s) {
            if (s == null || !s.matches("[1-9][0-9]{0,4}")) throw new IllegalArgumentException();
            int n = Integer.parseInt(s);
            if (n > 65535) throw new IllegalArgumentException();
            return n;
        }
        @Override public String toString() {return "Synthetic HTTP fixture config (redacted)";}
    }
    record Input(String credential, String idem, String subject, String branch, String device, String purpose, String value) {
        @Override public String toString(){return "Synthetic fixture input (redacted)";}
    }
    static String hmac(byte[] key, String domain, String... parts) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key,"HmacSHA256"));
            List<String> fields = new ArrayList<>(List.of("kra-http-fixture-v1",domain));
            fields.addAll(Arrays.asList(parts));
            return HexFormat.of().formatHex(mac.doFinal(String.join("\0",fields).getBytes(UTF_8)));
        } catch (Exception e) {throw new IllegalStateException("HMAC unavailable");}
    }
    private static ResponseEntity<?> response(int status, Map<String,Object> body) {
        var builder = ResponseEntity.status(status).header("Cache-Control","no-store").header("X-Content-Type-Options","nosniff");
        if(status==429)builder.header("Retry-After","60");
        return builder.body(body);
    }
    private static ResponseEntity<?> failure(int status, String error) {return response(status,Map.of("error",error));}
    private static ResponseEntity<?> success(String status) {return response(200,Map.of("status",status,"mock",true));}

    static final class Backend implements Application.FixtureRoute {
        private final Config config;
        private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3))
                .followRedirects(HttpClient.Redirect.NEVER).proxy(new java.net.ProxySelector() {
                    @Override public List<java.net.Proxy> select(URI uri){return List.of(java.net.Proxy.NO_PROXY);}
                    @Override public void connectFailed(URI uri,java.net.SocketAddress address,IOException e){}
                }).build();
        Backend(Config config){this.config=config;}
        @Override public ResponseEntity<?> invoke(String service,HttpServletRequest req) {
            if (!(req.getAttribute(ATTR) instanceof Input in)) return failure(422,"invalid");
            boolean write = WRITE.equals(service);
            if (!write && !READ.equals(service)) return failure(404,"not_found");
            try {
                byte[] key=config.hmac();
                String operation="kra:"+service, idem=write?hmac(key,"idem",in.idem()):null;
                String fingerprint=write?hmac(key,"fingerprint",in.subject(),in.branch(),in.device(),in.purpose(),in.value()):null;
                byte[] nonce=new byte[32]; RANDOM.nextBytes(nonce);
                String ticket=write?hmac(key,"ticket",HexFormat.of().formatHex(nonce)):null;
                var dispatch = new FixtureCli.Dispatch(hmac(key,"credential",in.credential()),operation,
                        hmac(key,"context",in.subject(),in.branch(),in.device()),hmac(key,"purpose",in.purpose()),idem,fingerprint,ticket);
                Map<String,Object> result=FixtureCli.execute(config.db(),dispatch);
                return switch ((String)result.get("decision")) {
                    case "authorized" -> !write ? (effect(false)?success("fixture_read"):failure(502,"outcome_unknown")) : failure(503,"unavailable");
                    case "reserved" -> {
                        if(!write) yield failure(503,"unavailable");
                        // Never retry the optional synthetic effect on ambiguity.
                        boolean completed=effect(true) && !"fixture-uncertain".equals(in.value());
                        var finish = FixtureCli.execute(config.db(),new FixtureCli.Finish((String)result.get("tenant"),
                                operation,idem,ticket,completed?"completed":"unknown"));
                        if(!Boolean.TRUE.equals(finish.get("finished")))yield failure(503,"unavailable");
                        yield completed?success("fixture_completed"):failure(502,"outcome_unknown");
                    }
                    case "completed","reconciled-applied" -> write?success("fixture_replayed"):failure(503,"unavailable");
                    case "denied" -> failure(403,"denied");
                    case "unauthenticated" -> failure(401,"unauthenticated");
                    case "rate-limited" -> failure(429,"rate_limited");
                    case "conflict" -> failure(409,"conflict");
                    case "pending","unknown","reconciled-not-applied" -> failure(409,"outcome_unresolved");
                    case "invalid-idempotency" -> failure(400,"invalid");
                    default -> failure(503,"unavailable");
                };
            } catch(Exception e){return failure(503,"unavailable");}
        }
        boolean effect(boolean write){
            try {
                var request=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+config.effectPort()+"/effect"))
                        .timeout(Duration.ofSeconds(5)).header("Authorization","Bearer "+config.token())
                        .header("Content-Type","application/json")
                        .POST(HttpRequest.BodyPublishers.ofString(write?"{\"kind\":\"write\"}":"{\"kind\":\"read\"}"))
                        .build();
                return client.send(request,HttpResponse.BodyHandlers.discarding()).statusCode()==204;
            } catch(InterruptedException e){Thread.currentThread().interrupt();return false;}
            catch(Exception e){return false;}
        }
    }
    static final class InputFilter implements Filter {
        @Override public void doFilter(ServletRequest raw,ServletResponse out,FilterChain chain) throws IOException,ServletException {
            HttpServletRequest req=(HttpServletRequest)raw;
            HttpServletResponse res=(HttpServletResponse)out;
            res.setHeader("Cache-Control","no-store");res.setHeader("X-Content-Type-Options","nosniff");
            String path=req.getRequestURI();
            if(!"POST".equals(req.getMethod())||!Set.of("/v1/kra/"+READ,"/v1/kra/"+WRITE).contains(path)){
                reject(res,404,"not_found");return;
            }
            String credential=singleHeader(req,"X-API-Key");
            if(credential==null||!credential.matches("fixture-key-[0-9a-f]{64}")){reject(res,401,"unauthenticated");return;}
            byte[] bytes=req.getInputStream().readNBytes(8193);
            if(bytes.length>8192||req.getContentLengthLong()>8192){reject(res,422,"invalid");return;}
            JsonNode body;
            try {
                body=FixtureCli.JSON.readTree(UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                        .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString());
                if(body==null||!body.isObject()){reject(res,422,"invalid");return;}
            }catch(Exception e){reject(res,422,"invalid");return;}
            JsonNode consent=body.get("consent");
            if(consent==null||consent.isBoolean()&&!consent.asBoolean()){reject(res,400,"invalid");return;}
            if(!consent.isBoolean()||!consent.asBoolean()||!exact(body,Set.of("consent","payload"))){reject(res,422,"invalid");return;}
            JsonNode p=body.get("payload");
            if(!exact(p,Set.of("subject","branch","device","purpose","value"))){reject(res,422,"invalid");return;}
            for(var field:p.properties())if(!field.getValue().isTextual()||!field.getValue().asText().matches("fixture-[a-z0-9-]{1,64}")){
                reject(res,422,"invalid");return;
            }
            String idem=singleHeader(req,"Idempotency-Key");
            if(path.endsWith("/"+WRITE)&&(idem==null||!idem.matches("[A-Za-z0-9._:-]{16,128}"))){reject(res,400,"invalid");return;}
            req.setAttribute(ATTR,new Input(credential,idem,p.get("subject").asText(),p.get("branch").asText(),
                    p.get("device").asText(),p.get("purpose").asText(),p.get("value").asText()));
            chain.doFilter(new HttpServletRequestWrapper(req){
                @Override public ServletInputStream getInputStream(){
                    ByteArrayInputStream input=new ByteArrayInputStream(bytes);
                    return new ServletInputStream(){
                        @Override public int read(){return input.read();}
                        @Override public int read(byte[] b,int o,int l){return input.read(b,o,l);}
                        @Override public boolean isReady(){return true;}
                        @Override public boolean isFinished(){return input.available()==0;}
                        @Override public void setReadListener(ReadListener l){throw new IllegalStateException();}
                    };
                }
                @Override public String getContentType(){return "application/json";}
            },res);
        }
        private static boolean exact(JsonNode node,Set<String> expected){
            if(node==null||!node.isObject())return false;
            Set<String> keys=new HashSet<>();for(var e:node.properties())keys.add(e.getKey());
            return keys.equals(expected);
        }
        private static String singleHeader(HttpServletRequest req,String name){
            var values=req.getHeaders(name);
            if(values==null||!values.hasMoreElements())return null;
            String val=values.nextElement();return values.hasMoreElements()?null:val;
        }
        private static void reject(HttpServletResponse res,int status,String error)throws IOException{
            res.setStatus(status);res.setContentType("application/json");
            res.getWriter().write(FixtureCli.JSON.writeValueAsString(Map.of("error",error)));
        }
    }

    @TestConfiguration(proxyBeanMethods=false)
    static class TestBeans {
        @Bean Application.FixtureRoute fixtureRoute(){return new Backend(Config.from(System.getenv()));}
        @Bean FilterRegistrationBean<InputFilter> fixtureInputFilter(){
            var reg=new FilterRegistrationBean<>(new InputFilter());
            reg.setOrder(Integer.MIN_VALUE); return reg;
        }
    }
    public static void main(String[] ignored){
        try {
            Config cfg=Config.from(System.getenv());
            // Explicit launcher, with command-line precedence, binds only loopback. Never scan environment for route activation.
            SpringApplication app=new SpringApplication(Application.class,TestBeans.class);
            app.setLogStartupInfo(false);
            app.run("--server.address=127.0.0.1","--server.port="+cfg.port(),"--spring.main.banner-mode=off",
                    "--logging.level.root=OFF","--spring.main.lazy-initialization=false",
                    "--server.tomcat.accesslog.enabled=false");
        }catch(Exception e){System.err.println("Fixture unavailable");System.exit(1);}
    }
}
