package local.ms.user;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.function.Supplier;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.http.ResponseEntity;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jwt.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class UsersTest {
    @TempDir Path temp;
    JdbcTemplate db; Users users; UserCommands commands; MockEnvironment env;
    ObjectMapper mapper=new ObjectMapper();
    @BeforeEach void setup() throws Exception {
        KeyPairGenerator g=KeyPairGenerator.getInstance("RSA"); g.initialize(2048); KeyPair pair=g.generateKeyPair();
        Path pub=temp.resolve("public.pem"),priv=temp.resolve("private.pem");
        Files.writeString(pub,Base64.getEncoder().encodeToString(pair.getPublic().getEncoded())); Files.writeString(priv,Base64.getEncoder().encodeToString(pair.getPrivate().getEncoded()));
        env=new MockEnvironment().withProperty("app.jwt.public-key",pub.toString()).withProperty("app.jwt.private-key",priv.toString()).withProperty("app.jwt.kid","unit");
        db=mock(JdbcTemplate.class); commands=mock(UserCommands.class); users=new Users(db,commands,env);
    }
    @Test void loginSignsRealJwtAndDoesNotExposePasswordHash() throws Exception {
        String id=UUID.randomUUID().toString();
        when(db.queryForList(anyString(),eq("alice"))).thenReturn(List.of(Map.of("id",id,"password_hash",new BCryptPasswordEncoder(4).encode("correct-password"),"status","ACTIVE","roles","USER")));
        Map<String,Object> response=users.login(mapper.readTree("{\"username\":\"Alice\",\"password\":\"correct-password\"}"));
        Jwt jwt=new SecurityConfiguration().decoder(env).decode(response.get("accessToken").toString());
        assertEquals(id,jwt.getSubject()); assertEquals(List.of("USER"),jwt.getClaimAsStringList("roles"));
        assertEquals(900,jwt.getExpiresAt().getEpochSecond()-jwt.getIssuedAt().getEpochSecond());
        assertEquals(Set.of("accessToken","tokenType","expiresIn","userId"),response.keySet());
    }
    @Test void unknownWrongPasswordAndDisabledHaveSameError() throws Exception {
        var body=mapper.readTree("{\"username\":\"alice\",\"password\":\"wrong-password\"}");
        when(db.queryForList(anyString(),eq("alice"))).thenReturn(List.of());
        ApiException unknown=assertThrows(ApiException.class,()->users.login(body));
        when(db.queryForList(anyString(),eq("alice"))).thenReturn(List.of(Map.of("id",UUID.randomUUID().toString(),"password_hash",new BCryptPasswordEncoder(4).encode("correct-password"),"status","ACTIVE","roles","USER")));
        ApiException wrong=assertThrows(ApiException.class,()->users.login(body));
        when(db.queryForList(anyString(),eq("alice"))).thenReturn(List.of(Map.of("id",UUID.randomUUID().toString(),"password_hash",new BCryptPasswordEncoder(4).encode("wrong-password"),"status","DISABLED","roles","USER")));
        ApiException disabled=assertThrows(ApiException.class,()->users.login(body));
        assertEquals(401,unknown.status); assertEquals(unknown.code,wrong.code); assertEquals(wrong.code,disabled.code); assertEquals(unknown.getMessage(),disabled.getMessage());
    }
    @Test void registrationRejectsAdminRoleBeforeDatabaseWrite() throws Exception {
        assertThrows(ApiException.class,()->users.register(mapper.readTree("{\"username\":\"alice\",\"password\":\"correct-password\",\"roles\":[\"ADMIN\"]}")));
        verifyNoInteractions(db);
    }
    @Test void shortPasswordLoginIsRejectedByDefaultAndLocalProfileAlone() throws Exception {
        var body=mapper.readTree("{\"username\":\"test_user\",\"password\":\"123456\"}");
        assertEquals("VALIDATION_ERROR",assertThrows(ApiException.class,()->users.login(body)).code);
        env.setActiveProfiles("local"); users=new Users(db,commands,env);
        assertEquals("VALIDATION_ERROR",assertThrows(ApiException.class,()->users.login(body)).code);
        verifyNoInteractions(db,commands);
    }
    @Test void explicitDemoPasswordSwitchRequiresLocalOrTestProfile() {
        env.withProperty("app.local-demo-passwords-enabled","true");
        assertThrows(IllegalArgumentException.class,()->new Users(db,commands,env));
        env.setActiveProfiles("production");
        assertThrows(IllegalArgumentException.class,()->new Users(db,commands,env));
        verifyNoInteractions(db,commands);
    }
    @Test void optedInLocalAndTestLoginAcceptSeededAccountIdsButRegistrationRemainsStrict() throws Exception {
        env.withProperty("app.local-demo-passwords-enabled","true");
        for(String profile:List.of("local","test")) {
            env.setActiveProfiles(profile); users=new Users(db,commands,env);
            String id=profile.equals("local")?"admin":"00000000001";
            String role=profile.equals("local")?"ADMIN":"USER";
            when(db.queryForList(anyString(),eq(id))).thenReturn(List.of(Map.of("id",id,"password_hash",new BCryptPasswordEncoder(4).encode("123456"),"status","ACTIVE","roles",role)));
            var body=mapper.valueToTree(Map.of("username",id,"password","123456"));
            Map<String,Object> response=users.login(body);
            Jwt jwt=new SecurityConfiguration().decoder(env).decode(response.get("accessToken").toString());
            assertEquals(id,response.get("userId")); assertEquals(id,jwt.getSubject()); assertEquals(List.of(role),jwt.getClaimAsStringList("roles"));
            clearInvocations(db);
            assertEquals("VALIDATION_ERROR",assertThrows(ApiException.class,()->users.register(body)).code);
            assertEquals("VALIDATION_ERROR",assertThrows(ApiException.class,()->users.login(mapper.valueToTree(Map.of("username",id,"password","12345")))).code);
            assertEquals("VALIDATION_ERROR",assertThrows(ApiException.class,()->users.login(mapper.valueToTree(Map.of("username",id,"password","密".repeat(25))))).code);
            verifyNoInteractions(db);
        }
    }
    @Test void administratorBootstrapShortPasswordUsesSameExplicitLocalPolicy() throws Exception {
        env.withProperty("ADMIN_USERNAME","demo_admin").withProperty("ADMIN_PASSWORD","123456");
        assertThrows(ApiException.class,()->users.initializeAdmin(env).run(null)); verifyNoInteractions(db);
        env.setActiveProfiles("local"); env.withProperty("app.local-demo-passwords-enabled","true"); users=new Users(db,commands,env);
        users.initializeAdmin(env).run(null);
        verify(db).update(startsWith("INSERT INTO users"),matches("[0-9a-f-]{36}"),eq("demo_admin"),argThat(value->new BCryptPasswordEncoder(4).matches("123456",value.toString())));
    }
    @Test void ordinaryRegistrationStillGeneratesUuidIdentity() throws Exception {
        users=spy(users);
        doAnswer(call->Map.of("id",call.getArgument(0),"username","test_user","roles",List.of("USER"))).when(users).get(anyString());
        Map<?,?> created=(Map<?,?>)users.register(mapper.valueToTree(Map.of("username","test_user","password","test-password-long"))).getBody();
        String id=created.get("id").toString(); assertEquals(id,Checks.uuid(id)); assertNotEquals("test_user",id);
    }
    @Test void accountIdUserStatusPathsRemainVersionedAndSelfDisableIsForbidden() throws Exception {
        String id="00000000001"; users=spy(users);
        doReturn(Map.of("id",id,"status","ACTIVE","version",2L)).when(users).get(id);
        assertEquals(Map.of("userId",id,"status","ACTIVE","version",2L),users.internal(id));
        when(commands.execute(anyString(),anyString(),anyString(),any(),any())).thenAnswer(call->{ Supplier<ResponseEntity<?>> operation=call.getArgument(4); return operation.get(); });
        when(db.update(startsWith("UPDATE users SET status"),eq("ACTIVE"),eq(id),eq(2L))).thenReturn(1);
        Jwt admin=mock(Jwt.class); when(admin.getSubject()).thenReturn("admin");
        assertEquals(200,users.status(id,mapper.valueToTree(Map.of("status","ACTIVE","expectedVersion",2)),"account-status",admin).getStatusCode().value());
        verify(commands).execute(eq("admin"),eq("PATCH:/api/admin/users/"+id+"/status"),eq("account-status"),any(),any());
        assertEquals("FORBIDDEN",assertThrows(ApiException.class,()->users.status("admin",mapper.valueToTree(Map.of("status","DISABLED","expectedVersion",0)),"self",admin)).code);
        assertThrows(ApiException.class,()->users.internal("../admin"));
    }
}
