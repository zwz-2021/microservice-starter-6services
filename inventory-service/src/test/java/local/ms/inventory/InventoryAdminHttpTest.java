package local.ms.inventory;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.*;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jwt.*;
import java.nio.file.*;
import java.security.*;
import java.security.interfaces.RSAPrivateKey;
import java.sql.ResultSet;
import java.time.*;
import java.util.*;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.context.annotation.*;
import org.springframework.jdbc.core.*;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.MockServletContext;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.web.FilterChainProxy;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.web.context.support.AnnotationConfigWebApplicationContext;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Exercises the real authorization filter/RS256 decoder and MVC route without a database dependency. */
class InventoryAdminHttpTest {
    private static final String PRODUCT="11111111-1111-4111-8111-111111111111";
    @TempDir static Path temp;
    static KeyPair signingKey;
    static Path publicKey;
    AnnotationConfigWebApplicationContext context;
    JdbcTemplate db;
    ProductClient products;
    InventoryCommands commands;
    MockMvc mvc;

    @Configuration
    @EnableWebMvc
    @EnableWebSecurity
    @Import({SecurityConfiguration.class,Inventory.class,Errors.class})
    static class TestConfiguration {
        @Bean ObjectMapper mapper() { return new ObjectMapper(); }
        @Bean JdbcTemplate db() { return mock(JdbcTemplate.class); }
        @Bean ProductClient products() { return mock(ProductClient.class); }
        @Bean InventoryCommands commands() { return mock(InventoryCommands.class); }
        @Bean PlatformTransactionManager transactions() { return mock(PlatformTransactionManager.class); }
    }

    @BeforeAll static void keys() throws Exception {
        var generator=KeyPairGenerator.getInstance("RSA"); generator.initialize(2048);
        signingKey=generator.generateKeyPair(); publicKey=temp.resolve("test-public.pem");
        Files.writeString(publicKey,"-----BEGIN PUBLIC KEY-----\n"+Base64.getEncoder().encodeToString(signingKey.getPublic().getEncoded())+"\n-----END PUBLIC KEY-----");
    }

    @BeforeEach void setup() throws Exception {
        context=new AnnotationConfigWebApplicationContext();
        context.setServletContext(new MockServletContext());
        context.setEnvironment(new MockEnvironment().withProperty("app.jwt.public-key",publicKey.toString()).withProperty("app.jwt.kid","inventory-http-test"));
        context.register(TestConfiguration.class); context.refresh();
        db=context.getBean(JdbcTemplate.class); products=context.getBean(ProductClient.class); commands=context.getBean(InventoryCommands.class);
        ResultSet row=mock(ResultSet.class);
        when(row.getString("product_id")).thenReturn(PRODUCT);
        when(row.getLong("available_qty")).thenReturn(13L);
        when(row.getLong("reserved_qty")).thenReturn(3L);
        when(row.getLong("sold_qty")).thenReturn(4L);
        when(row.getLong("version")).thenReturn(9L);
        when(row.getObject("updated_at",LocalDateTime.class)).thenReturn(LocalDateTime.of(2026,11,3,1,2,3,456789000));
        when(db.query(eq("SELECT * FROM stocks WHERE product_id=?"),org.mockito.ArgumentMatchers.<RowMapper<Map<String,Object>>>any(),eq(PRODUCT)))
            .thenAnswer(call->{ RowMapper<Map<String,Object>> mapper=call.getArgument(1); return List.of(mapper.mapRow(row,0)); });
        mvc=MockMvcBuilders.webAppContextSetup(context)
            .addFilters(new RequestGuard(context.getBean(ObjectMapper.class)),context.getBean(FilterChainProxy.class)).build();
        // The container calls JdbcTemplate.afterPropertiesSet; measure only subsequent HTTP work.
        clearInvocations(db,products,commands,context.getBean(PlatformTransactionManager.class));
    }

    @AfterEach void close() { if(context!=null) context.close(); }

    String bearer(String role) throws Exception {
        Instant now=Instant.now();
        var jwt=new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID("inventory-http-test").build(),
            new JWTClaimsSet.Builder().issuer("ms-user").audience("ms-business").subject("22222222-2222-4222-8222-222222222222")
                .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(60))).claim("roles",List.of(role)).build());
        jwt.sign(new RSASSASigner((RSAPrivateKey)signingKey.getPrivate()));
        return "Bearer "+jwt.serialize();
    }

    @Test void administratorReadsCompleteNonzeroStockWithoutIdempotencyKeyOrRemoteCall() throws Exception {
        var response=mvc.perform(get("/api/admin/inventory/"+PRODUCT).header("Authorization",bearer("ADMIN")))
            .andExpect(status().isOk()).andExpect(header().exists("X-Request-Id"))
            .andExpect(jsonPath("$.productId").value(PRODUCT)).andExpect(jsonPath("$.availableQty").value(13))
            .andExpect(jsonPath("$.reservedQty").value(3)).andExpect(jsonPath("$.soldQty").value(4))
            .andExpect(jsonPath("$.version").value(9)).andExpect(jsonPath("$.updatedAt").value("2026-11-03T01:02:03.456789Z"))
            .andReturn().getResponse();
        assertEquals(6,new ObjectMapper().readTree(response.getContentAsString()).size());
        verify(db).query(eq("SELECT * FROM stocks WHERE product_id=?"),org.mockito.ArgumentMatchers.<RowMapper<Map<String,Object>>>any(),eq(PRODUCT));
        verifyNoMoreInteractions(db); verifyNoInteractions(products,commands,context.getBean(PlatformTransactionManager.class));
    }

    @Test void ordinaryUserCannotReadAdministrativeStock() throws Exception {
        mvc.perform(get("/api/admin/inventory/"+PRODUCT).header("Authorization",bearer("USER")))
            .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("FORBIDDEN"));
        verifyNoInteractions(db,products,commands);
    }

    @Test void anonymousCallerCannotReadAdministrativeStock() throws Exception {
        mvc.perform(get("/api/admin/inventory/"+PRODUCT))
            .andExpect(status().isUnauthorized()).andExpect(jsonPath("$.code").value("UNAUTHENTICATED"));
        verifyNoInteractions(db,products,commands);
    }

    @Test void missingStockReturnsExistingNotFoundError() throws Exception {
        mvc.perform(get("/api/admin/inventory/"+UUID.randomUUID()).header("Authorization",bearer("ADMIN")))
            .andExpect(status().isNotFound()).andExpect(jsonPath("$.code").value("RESOURCE_NOT_FOUND"));
        verifyNoInteractions(products,commands);
    }

    @Test void invalidProductIdentifierIsRejectedBeforeDatabaseAccess() throws Exception {
        mvc.perform(get("/api/admin/inventory/not-a-uuid").header("Authorization",bearer("ADMIN")))
            .andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
        verifyNoInteractions(db,products,commands);
    }

    @Test void publicStockStillContainsOnlyThreePublicFields() throws Exception {
        var response=mvc.perform(get("/api/inventory/"+PRODUCT)).andExpect(status().isOk())
            .andExpect(jsonPath("$.productId").value(PRODUCT)).andExpect(jsonPath("$.availableQty").value(13))
            .andExpect(jsonPath("$.updatedAt").value("2026-11-03T01:02:03.456789Z"))
            .andExpect(jsonPath("$.reservedQty").doesNotExist()).andExpect(jsonPath("$.soldQty").doesNotExist())
            .andExpect(jsonPath("$.version").doesNotExist()).andReturn().getResponse();
        assertEquals(3,new ObjectMapper().readTree(response.getContentAsString()).size());
        verifyNoInteractions(products,commands);
    }
}
