package local.ms.user;

import com.fasterxml.jackson.databind.*;
import com.nimbusds.jose.jwk.*;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import java.security.KeyFactory;
import java.security.interfaces.*;
import java.security.spec.PKCS8EncodedKeySpec;
import java.sql.*;
import java.time.*;
import java.util.*;
import local.ms.support.*;
import org.springframework.boot.*;
import org.springframework.context.annotation.*;
import org.springframework.core.env.Environment;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.*;
import org.springframework.jdbc.core.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.web.bind.annotation.*;

@RestController
public class Users {
    private final JdbcTemplate db;
    private final UserCommands commands;
    private final JwtEncoder encoder;
    private final Environment env;
    private final boolean localDemoPasswords;
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder(12);
    private final String dummy = passwords.encode(UUID.randomUUID().toString());
    public Users(JdbcTemplate db, UserCommands commands, Environment env) throws Exception {
        this.db=db; this.commands=commands; this.env=env;
        localDemoPasswords=env.getProperty("app.local-demo-passwords-enabled",Boolean.class,false);
        boolean local=Arrays.stream(env.getActiveProfiles()).anyMatch(profile->profile.equals("local") || profile.equals("test"));
        if(localDemoPasswords && !local) throw new IllegalArgumentException("Local demo passwords require local or test profile");
        RSAPublicKey pub=(RSAPublicKey)KeyFactory.getInstance("RSA").generatePublic(new java.security.spec.X509EncodedKeySpec(SecurityConfiguration.pem(env.getRequiredProperty("app.jwt.public-key"))));
        RSAPrivateKey key=(RSAPrivateKey)KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(SecurityConfiguration.pem(env.getRequiredProperty("app.jwt.private-key"))));
        // Fail at startup if configured public/private keys differ.
        if (!pub.getModulus().equals(key.getModulus())) throw new IllegalArgumentException("JWT key pair mismatch");
        encoder=new NimbusJwtEncoder(new ImmutableJWKSet<>(new JWKSet(new com.nimbusds.jose.jwk.RSAKey.Builder(pub).privateKey(key).keyID(env.getRequiredProperty("app.jwt.kid")).build())));
    }
    static Map<String,Object> dto(ResultSet rs) throws SQLException {
        Map<String,Object> user=new LinkedHashMap<>();
        user.put("id",rs.getString("id")); user.put("username",rs.getString("username")); user.put("status",rs.getString("status"));
        user.put("roles",List.of(rs.getString("roles"))); user.put("createdAt",rs.getObject("created_at",LocalDateTime.class).toInstant(ZoneOffset.UTC).toString()); user.put("version",rs.getLong("version"));
        return user;
    }
    Map<String,Object> get(String id) {
        return db.query("SELECT id,username,status,roles,created_at,version FROM users WHERE id=?",(rs,n)->dto(rs),id).stream().findFirst().orElseThrow(ApiException::missing);
    }
    @PostMapping("/api/users/register") ResponseEntity<?> register(@RequestBody JsonNode body) {
        Checks.fields(body,"username","password");
        String username=Checks.username(body), hash=passwords.encode(Checks.password(body)), id=UUID.randomUUID().toString();
        try { db.update("INSERT INTO users (id,username,password_hash,status,roles,version,created_at,updated_at) VALUES (?,?,?,'ACTIVE','USER',0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",id,username,hash); }
        catch (DuplicateKeyException e) { throw ApiException.conflict("USERNAME_EXISTS"); }
        return ResponseEntity.status(201).body(get(id));
    }
    @PostMapping("/api/auth/login") Map<String,Object> login(@RequestBody JsonNode body) {
        Checks.fields(body,"username","password"); String username=Checks.username(body), password=Checks.password(body,localDemoPasswords?6:10);
        List<Map<String,Object>> rows=db.queryForList("SELECT id,password_hash,status,roles FROM users WHERE username=?",username);
        Map<String,Object> row=rows.isEmpty()?null:rows.getFirst();
        boolean matches=passwords.matches(password,row==null?dummy:row.get("password_hash").toString());
        if (!matches || row==null || !row.get("status").equals("ACTIVE")) throw new ApiException(401,"UNAUTHENTICATED","Invalid credentials");
        Instant now=Instant.now();
        JwtClaimsSet claims=JwtClaimsSet.builder().issuer("ms-user").audience(List.of("ms-business")).subject(row.get("id").toString()).issuedAt(now).expiresAt(now.plusSeconds(900)).claim("roles",List.of(row.get("roles"))).build();
        String token=encoder.encode(JwtEncoderParameters.from(JwsHeader.with(SignatureAlgorithm.RS256).keyId(env.getRequiredProperty("app.jwt.kid")).build(),claims)).getTokenValue();
        return Map.of("accessToken",token,"tokenType","Bearer","expiresIn",900,"userId",row.get("id"));
    }
    @GetMapping("/api/users/me") Map<String,Object> me(@AuthenticationPrincipal Jwt jwt) {
        Map<String,Object> user=get(jwt.getSubject());
        if (!user.get("status").equals("ACTIVE")) throw new ApiException(403,"USER_DISABLED","User disabled");
        return user;
    }
    @PatchMapping("/api/admin/users/{id}/status") ResponseEntity<?> status(@PathVariable String id,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt) {
        Checks.userId(id); Checks.fields(body,"status","expectedVersion"); String status=Checks.choice(body,"status","ACTIVE","DISABLED"); long version=Checks.version(body);
        if (jwt.getSubject().equals(id) && status.equals("DISABLED")) throw new ApiException(403,"FORBIDDEN","Cannot disable self");
        return commands.execute(jwt.getSubject(),"PATCH:/api/admin/users/"+id+"/status",key,body,()->{
            get(id);
            if (db.update("UPDATE users SET status=?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=? AND version=?",status,id,version)!=1) throw ApiException.conflict("VERSION_CONFLICT");
            return ResponseEntity.ok(get(id));
        });
    }
    @GetMapping("/internal/users/{id}/status") Map<String,Object> internal(@PathVariable String id) {
        Map<String,Object> user=get(Checks.userId(id)); return Map.of("userId",id,"status",user.get("status"),"version",user.get("version"));
    }
    @Bean ApplicationRunner initializeAdmin(Environment environment) {
        return args -> {
            String username=environment.getProperty("ADMIN_USERNAME"), password=environment.getProperty("ADMIN_PASSWORD");
            if (username==null && password==null) return;
            JsonNode body=new ObjectMapper().valueToTree(Map.of("username",Objects.requireNonNull(username),"password",Objects.requireNonNull(password)));
            String normalized=Checks.username(body), hash=passwords.encode(Checks.password(body,localDemoPasswords?6:10));
            try { db.update("INSERT INTO users (id,username,password_hash,status,roles,version,created_at,updated_at) VALUES (?,?,?,'ACTIVE','ADMIN',0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",UUID.randomUUID().toString(),normalized,hash); }
            catch (DuplicateKeyException e) {
                if (!"ADMIN".equals(db.queryForObject("SELECT roles FROM users WHERE username=?",String.class,normalized))) throw new IllegalStateException("Refusing to promote existing user");
            }
        };
    }
}
