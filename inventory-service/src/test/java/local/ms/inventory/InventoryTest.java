package local.ms.inventory;

import com.fasterxml.jackson.databind.*;
import java.time.Instant;
import java.util.*;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class InventoryTest {
    JdbcTemplate db; InventoryCommands commands; ProductClient products; Inventory inventory;
    ObjectMapper mapper=new ObjectMapper();
    @BeforeEach void setup() {
        db=mock(JdbcTemplate.class); commands=mock(InventoryCommands.class); products=mock(ProductClient.class);
        PlatformTransactionManager manager=mock(PlatformTransactionManager.class);
        when(manager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
        inventory=new Inventory(db,commands,products,mapper,manager);
    }
    JsonNode request(String order,List<Map<String,Object>> items,String expiry) {
        return mapper.valueToTree(Map.of("orderId",order,"items",items,"expiresAt",expiry));
    }
    @Test void quantitiesAndDuplicateProductsRejectedBeforeTransaction() {
        String product=UUID.randomUUID().toString(),order=UUID.randomUUID().toString(),expiry=Instant.now().plusSeconds(60).toString();
        for(Object quantity:List.of(0,1000,-1,1.5,"1")) {
            assertThrows(ApiException.class,()->inventory.reserve(request(order,List.of(Map.of("productId",product,"quantity",quantity)),expiry),"reserve-key"));
        }
        assertThrows(ApiException.class,()->inventory.reserve(request(order,List.of(Map.of("productId",product,"quantity",1),Map.of("productId",product,"quantity",2)),expiry),"reserve-key"));
        verifyNoInteractions(db,commands,products);
    }
    @Test void reserveFingerprintCanonicalizesItemsAndUtcMicroseconds() {
        String first="11111111-1111-4111-8111-111111111111",last="ffffffff-ffff-4fff-8fff-ffffffffffff",order=UUID.randomUUID().toString();
        var a=inventory.reserveRequest(request(order,List.of(Map.of("productId",last,"quantity",2),Map.of("productId",first,"quantity",1)),"2030-01-01T00:00:00.100000Z"));
        var b=inventory.reserveRequest(request(order,List.of(Map.of("productId",first,"quantity",1),Map.of("productId",last,"quantity",2)),"2030-01-01T00:00:00.1Z"));
        assertEquals(a.normalized(),b.normalized()); assertEquals(first,a.items().getFirst().productId());
        assertThrows(ApiException.class,()->inventory.reserveRequest(request(order,List.of(Map.of("productId",first,"quantity",1)),"2030-01-01T00:00:00.1234567Z")));
    }
    @Test void expiredNewReserveDoesNotPersistAndOnlySavedRecordCanReplay() {
        String order=UUID.randomUUID().toString(),product=UUID.randomUUID().toString();
        ApiException error=assertThrows(ApiException.class,()->inventory.reserve(request(order,List.of(Map.of("productId",product,"quantity",1)),"2000-01-01T00:00:00Z"),"key"));
        assertEquals("STATE_CONFLICT",error.code);
        verify(db,never()).update(anyString(),any(Object[].class));
    }
    @Test void terminalFenceRejectsLateReserveAndChangedFingerprintConflicts() {
        Inventory.Header fence=new Inventory.Header(UUID.randomUUID().toString(),UUID.randomUUID().toString(),null,"RELEASED",null,"CANCELLED",0);
        assertEquals("STATE_CONFLICT",assertThrows(ApiException.class,()->inventory.reserveReplay(fence,"hash")).code);
        Inventory.Header saved=new Inventory.Header(fence.id(),fence.orderId(),"original","CONFIRMED",Instant.now(),null,1);
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->inventory.reserveReplay(saved,"different")).code);
    }
    @Test void adjustmentRejectsZeroAndOverflowAndUnknownFields() throws Exception {
        String product=UUID.randomUUID().toString();
        for(String value:List.of("{\"delta\":0,\"expectedVersion\":0,\"reason\":\"test\"}","{\"delta\":1000000000001,\"expectedVersion\":0,\"reason\":\"test\"}","{\"delta\":1,\"expectedVersion\":0,\"reason\":\"test\",\"reservedQty\":1}")) {
            assertThrows(ApiException.class,()->inventory.adjust(product,mapper.readTree(value),"key",mock(Jwt.class)));
        }
        verifyNoInteractions(db,commands,products);
    }
    @Test void releaseRequiresKnownTerminalReasonAndConfirmRequiresEmptyObject() throws Exception {
        String order=UUID.randomUUID().toString();
        for(String reason:List.of("SUCCESS","RESERVED","UNKNOWN")) {
            assertThrows(ApiException.class,()->inventory.release(order,mapper.valueToTree(Map.of("reason",reason)),"key"));
        }
        assertThrows(ApiException.class,()->inventory.confirm(order,mapper.readTree("{\"status\":\"CONFIRMED\"}"),"key"));
        verifyNoInteractions(db,commands,products);
    }
}
