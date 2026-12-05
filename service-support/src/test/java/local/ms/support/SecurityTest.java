package local.ms.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.*;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jwt.*;
import java.nio.file.*;
import java.security.*;
import java.security.interfaces.*;
import java.time.Instant;
import java.util.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.*;
import org.springframework.security.oauth2.jwt.*;
import static org.junit.jupiter.api.Assertions.*;

class SecurityTest {
    @TempDir Path temp;
    @Test void acceptsOnlyValidNonzeroTraceContextInErrorsAndLogs() {
        MockHttpServletRequest request=new MockHttpServletRequest();
        request.addHeader("traceparent","00-0123456789abcdef0123456789abcdef-0123456789abcdef-01");
        assertEquals("0123456789abcdef0123456789abcdef",RequestLog.traceId(request));
        assertEquals(RequestLog.traceId(request),Errors.body(request,503,"DEPENDENCY_UNAVAILABLE","Unavailable").get("traceId"));
        for(String value:List.of("invalid","00-"+"0".repeat(32)+"-0123456789abcdef-01","00-0123456789abcdef0123456789abcdef-"+"0".repeat(16)+"-01")) {
            request.removeHeader("traceparent"); request.addHeader("traceparent",value);
            assertNull(RequestLog.traceId(request));
        }
    }
    String token(KeyPair pair,String issuer,String audience,String kid,Instant expiration,JWSAlgorithm algorithm) throws Exception {
        return token(pair,issuer,audience,kid,expiration,algorithm,UUID.randomUUID().toString());
    }
    String token(KeyPair pair,String issuer,String audience,String kid,Instant expiration,JWSAlgorithm algorithm,String subject) throws Exception {
        SignedJWT token=new SignedJWT(new JWSHeader.Builder(algorithm).keyID(kid).build(),new JWTClaimsSet.Builder().issuer(issuer).audience(audience).subject(subject).issueTime(new Date()).expirationTime(Date.from(expiration)).claim("roles",List.of("USER")).build());
        token.sign(new RSASSASigner((RSAPrivateKey)pair.getPrivate())); return token.serialize();
    }
    @Test void userIdentitySupportsLegacyUuidAndNormalizedAccountsWithoutRelaxingResourceIds() {
        for(String id:List.of(UUID.randomUUID().toString(),"admin","test_user_1","00000000001","a".repeat(32))) assertEquals(id,Checks.userId(id));
        for(String id:List.of("","ab","UPPER","user-name","../admin","user/child","user%2fchild","a".repeat(33),"中文用户")) {
            assertFalse(Checks.isUserId(id)); assertThrows(ApiException.class,()->Checks.userId(id));
        }
        assertFalse(Checks.isUserId(null)); assertThrows(ApiException.class,()->Checks.userId(null));
        assertThrows(ApiException.class,()->Checks.uuid("admin"));
        assertThrows(ApiException.class,()->Checks.uuid("00000000001"));
    }
    @Test void signedAccountSubjectsAreAcceptedButUnsafeOrNoncanonicalSubjectsAreRejected() throws Exception {
        KeyPairGenerator generator=KeyPairGenerator.getInstance("RSA"); generator.initialize(2048); KeyPair pair=generator.generateKeyPair();
        Path publicKey=temp.resolve("account-public.pem"); Files.writeString(publicKey,Base64.getEncoder().encodeToString(pair.getPublic().getEncoded()));
        JwtDecoder decoder=new SecurityConfiguration().decoder(new MockEnvironment().withProperty("app.jwt.public-key",publicKey.toString()).withProperty("app.jwt.kid","test"));
        Instant future=Instant.now().plusSeconds(900);
        for(String subject:List.of(UUID.randomUUID().toString(),"admin","test_user","00000000001"))
            assertEquals(subject,decoder.decode(token(pair,"ms-user","ms-business","test",future,JWSAlgorithm.RS256,subject)).getSubject());
        for(String subject:List.of("UPPER","a/b","../admin","a".repeat(33),"bad-user",""))
            assertThrows(JwtException.class,()->decoder.decode(token(pair,"ms-user","ms-business","test",future,JWSAlgorithm.RS256,subject)));
    }
    @Test void rejectsWrongSignatureAlgorithmIssuerAudienceKidAndExpired() throws Exception {
        KeyPairGenerator generator=KeyPairGenerator.getInstance("RSA"); generator.initialize(2048); KeyPair pair=generator.generateKeyPair();
        Path publicKey=temp.resolve("public.pem"); Files.writeString(publicKey,"-----BEGIN PUBLIC KEY-----\n"+Base64.getEncoder().encodeToString(pair.getPublic().getEncoded())+"\n-----END PUBLIC KEY-----");
        JwtDecoder decoder=new SecurityConfiguration().decoder(new MockEnvironment().withProperty("app.jwt.public-key",publicKey.toString()).withProperty("app.jwt.kid","test"));
        Instant future=Instant.now().plusSeconds(900);
        assertEquals("ms-user",decoder.decode(token(pair,"ms-user","ms-business","test",future,JWSAlgorithm.RS256)).getClaimAsString("iss"));
        for(String bad:List.of(token(pair,"bad","ms-business","test",future,JWSAlgorithm.RS256),token(pair,"ms-user","bad","test",future,JWSAlgorithm.RS256),token(pair,"ms-user","ms-business","bad",future,JWSAlgorithm.RS256),token(pair,"ms-user","ms-business","test",Instant.now().minusSeconds(60),JWSAlgorithm.RS256),token(generator.generateKeyPair(),"ms-user","ms-business","test",future,JWSAlgorithm.RS256),token(pair,"ms-user","ms-business","test",future,JWSAlgorithm.RS512))) {
            assertThrows(JwtException.class,()->decoder.decode(bad));
        }
    }
    @Test void boundsBodyAndLoginAttemptsAndSuppliesRequestId() throws Exception {
        RequestGuard guard=new RequestGuard(new ObjectMapper());
        MockHttpServletRequest oversized=new MockHttpServletRequest("POST","/api/users/register"); oversized.setContent(new byte[16385]);
        MockHttpServletResponse rejected=new MockHttpServletResponse(); guard.doFilter(oversized,rejected,new MockFilterChain());
        assertEquals(413,rejected.getStatus()); assertNotNull(rejected.getHeader("X-Request-Id"));
        for(int i=0;i<61;i++) {
            MockHttpServletRequest request=new MockHttpServletRequest("POST","/api/auth/login"); request.setRemoteAddr("127.0.0.1");
            MockHttpServletResponse response=new MockHttpServletResponse(); guard.doFilter(request,response,new MockFilterChain());
            assertEquals(i<60?200:429,response.getStatus());
        }
    }
    @Test void rejectsRoleInjectionAndUtf8BcryptTruncation() throws Exception {
        ObjectMapper mapper=new ObjectMapper();
        assertThrows(ApiException.class,()->Checks.fields(mapper.readTree("{\"username\":\"alice\",\"password\":\"abcdefghij\",\"roles\":[\"ADMIN\"]}"),"username","password"));
        assertThrows(ApiException.class,()->Checks.password(mapper.valueToTree(Map.of("password","密".repeat(25)))));
        assertEquals("密".repeat(24),Checks.password(mapper.valueToTree(Map.of("password","密".repeat(24)))));
    }
    @Test void canonicalFingerprintIgnoresObjectFieldOrderButBindsActorAction() throws Exception {
        ObjectMapper mapper=new ObjectMapper(); var a=mapper.readTree("{\"name\":\"A\",\"status\":\"DRAFT\"}"); var b=mapper.readTree("{\"status\":\"DRAFT\",\"name\":\"A\"}");
        assertEquals(Fingerprint.hash("actor","create",a),Fingerprint.hash("actor","create",b));
        assertNotEquals(Fingerprint.hash("actor","create",a),Fingerprint.hash("other","create",b));
        assertNotEquals(Fingerprint.hash("actor","create",a),Fingerprint.hash("actor","patch",b));
    }
}
