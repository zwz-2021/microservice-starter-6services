package local.ms.product;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.springframework.jdbc.core.*;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ProductsTest {
    JdbcTemplate db; ProductCommands commands; Products products;
    ObjectMapper mapper=new ObjectMapper();
    @BeforeEach void setup() {
        db=mock(JdbcTemplate.class); commands=mock(ProductCommands.class);
        PlatformTransactionManager tx=mock(PlatformTransactionManager.class); when(tx.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
        products=new Products(db,commands,tx);
    }
    @Test void invalidPricesCannotReachWriteTransaction() {
        for(Object price:List.of("0.00","-1.00","1000000.00","1.001","1e2",39.9)) {
            var body=mapper.valueToTree(Map.of("name","Book","description","","unitPrice",price,"currency","CNY","status","ON_SALE"));
            assertThrows(ApiException.class,()->products.create(body,"key",mock(Jwt.class)));
        }
        verifyNoInteractions(commands,db);
    }
    @Test void patchRequiresVersionAndRealChangeAndRejectsNull() throws Exception {
        for(String json:List.of("{\"expectedVersion\":0}","{\"name\":\"A\"}","{\"expectedVersion\":0,\"name\":null}","{\"expectedVersion\":-1,\"status\":\"DRAFT\"}")) {
            assertThrows(ApiException.class,()->products.patch(UUID.randomUUID().toString(),mapper.readTree(json),"key",mock(Jwt.class)));
        }
        verifyNoInteractions(commands,db);
    }
    @Test void batchRejectsDuplicatesBeforeQuery() {
        String id=UUID.randomUUID().toString();
        assertThrows(ApiException.class,()->products.batch(mapper.valueToTree(Map.of("productIds",List.of(id,id),"requireOnSale",true))));
        verifyNoInteractions(db);
    }
    @Test void batchRejectsWholeResultIfMissingOrOffSale() {
        String id=UUID.randomUUID().toString();
        when(db.query(anyString(),any(RowMapper.class),any(Object[].class))).thenReturn(List.of());
        ApiException missing=assertThrows(ApiException.class,()->products.batch(mapper.valueToTree(Map.of("productIds",List.of(id),"requireOnSale",true)))); assertEquals(404,missing.status);
        when(db.query(anyString(),any(RowMapper.class),any(Object[].class))).thenReturn(List.of(Map.of("id",id,"status","OFF_SALE")));
        ApiException off=assertThrows(ApiException.class,()->products.batch(mapper.valueToTree(Map.of("productIds",List.of(id),"requireOnSale",true)))); assertEquals("PRODUCT_NOT_PURCHASABLE",off.code);
    }
}
