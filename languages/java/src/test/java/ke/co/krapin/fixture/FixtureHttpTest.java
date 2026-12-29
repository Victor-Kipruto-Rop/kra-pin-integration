package ke.co.krapin.fixture;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.jupiter.api.Assertions.*;

class FixtureHttpTest {
    private static final String KEY="fixture-key-"+"a".repeat(64);
    private static final String BODY="{\"consent\":true,\"payload\":{\"subject\":\"fixture-subject\",\"branch\":\"fixture-branch\",\"device\":\"fixture-device\",\"purpose\":\"fixture-purpose\",\"value\":\"fixture-value\"}}";
    private static final String READ="/v1/kra/pin-checker-by-pin", WRITE="/v1/kra/nil-return-filing";

    private Map<String,String> env(){
        var map=new HashMap<String,String>();
        map.put("KRA_PHASE3_FIXTURE","1");map.put("KRA_PHASE3_HOST","127.0.0.1");
        map.put("KRA_PHASE3_DATABASE","kra_phase3_fixture");map.put("KRA_PHASE3_USER","fixture_dispatch_login");
        map.put("KRA_PHASE3_PASSWORD","fixture-password");map.put("KRA_PHASE3_PORT","54322");
        map.put("KRA_PHASE3_HTTP","1");map.put("KRA_PHASE3_HTTP_PORT","54323");
        map.put("KRA_PHASE3_EFFECT_PORT","54324");map.put("KRA_PHASE3_EFFECT_TOKEN","cd".repeat(32));
        map.put("KRA_PHASE3_HMAC_KEY","ab".repeat(32));return map;
    }

    @Test void exactExplicitHttpConfiguration(){
        var original=env();var config=FixtureHttp.Config.from(original);
        assertEquals(54323,config.port());
        assertFalse(config.toString().contains(original.get("KRA_PHASE3_EFFECT_TOKEN")));
        for(String key:original.keySet()){
            var altered=new HashMap<>(original);altered.remove(key);
            assertThrows(IllegalArgumentException.class,()->FixtureHttp.Config.from(altered));
        }
        for(var change:Map.of("KRA_PHASE3_HTTP_PORT","054323","KRA_PHASE3_EFFECT_PORT","54322",
                "KRA_PHASE3_EFFECT_TOKEN","BAD","KRA_PHASE3_HMAC_KEY","?").entrySet()){
            var altered=new HashMap<>(original);altered.put(change.getKey(),change.getValue());
            assertThrows(IllegalArgumentException.class,()->FixtureHttp.Config.from(altered));
        }
    }
    @Test void hmacDomainAndNulBinding(){
        byte[] key=HexFormat.of().parseHex("ab".repeat(32));
        String result=FixtureHttp.hmac(key,"context","fixture-subject","fixture-branch","fixture-device");
        assertEquals("93a7d8a1ed6375f43ed8034acb00b92306068dc956e5c8c31b60799b7f8ee3dd",result);
        assertNotEquals(result,FixtureHttp.hmac(key,"purpose","fixture-subject","fixture-branch","fixture-device"));
    }
    private void check(String path,String json,String key,List<String> idem,int expected)throws Exception{
        var req=new MockHttpServletRequest("POST",path);
        req.setContent(json.getBytes(StandardCharsets.UTF_8));
        if(key!=null)req.addHeader("X-API-Key",key);
        for(String v:idem)req.addHeader("Idempotency-Key",v);
        var res=new MockHttpServletResponse();
        var reached=new AtomicBoolean();
        new FixtureHttp.InputFilter().doFilter(req,res,(q,r)->reached.set(true));
        assertEquals(expected,res.getStatus());
        assertEquals(expected==200,reached.get());
        assertEquals("no-store",res.getHeader("Cache-Control"));
        assertEquals("nosniff",res.getHeader("X-Content-Type-Options"));
    }
    @Test void strictRawInputBeforeController()throws Exception{
        check(READ,BODY,KEY,List.of(),200);
        check(WRITE,BODY,KEY,List.of("fixture-idem-123456"),200);
        check("/v1/kra/authorization",BODY,KEY,List.of(),404);
        check(READ,BODY,null,List.of(),401);
        check(READ,BODY.replace("true","false"),KEY,List.of(),400);
        check(READ,BODY.replace("\"consent\":true,",""),KEY,List.of(),400);
        check(READ,BODY.replace("\"consent\":true","\"consent\":true,\"consent\":true"),KEY,List.of(),422);
        check(READ,BODY.replace("\"fixture-value\"","\"real-value\""),KEY,List.of(),422);
        check(READ,BODY+" ".repeat(8193),KEY,List.of(),422);
        check(READ,BODY+"{}",KEY,List.of(),422);
        check(WRITE,BODY,KEY,List.of(),400);
        check(WRITE,BODY,KEY,List.of("fixture-idem-123456","fixture-idem-123456"),400);
    }
}
