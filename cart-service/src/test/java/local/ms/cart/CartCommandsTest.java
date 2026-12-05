package local.ms.cart;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.mockito.ArgumentMatchers.*;

class CartCommandsTest {
    @Test void concurrentDuplicateReturnsStoredResultWithoutRunningOperationAndChangedBodyConflicts() {
        ObjectMapper mapper=new ObjectMapper(); JdbcTemplate db=mock(JdbcTemplate.class); PlatformTransactionManager manager=mock(PlatformTransactionManager.class);
        when(manager.getTransaction(any())).thenReturn(new SimpleTransactionStatus()); CartCommands commands=new CartCommands(db,mapper,manager);
        String actor=UUID.randomUUID().toString(),action="POST:/api/cart/items",key="add"; JsonNode body=mapper.valueToTree(Map.of("quantity",2,"expectedVersion",0));
        when(db.update(startsWith("INSERT INTO api_dedup"),any(),any(),any(),any())).thenThrow(new DuplicateKeyException("duplicate"));
        when(db.queryForList(anyString(),eq(actor),eq(action),eq(key))).thenReturn(List.of(Map.of("request_hash",Fingerprint.hash(actor,action,body),"result_json","{\"version\":1}","response_status",200)));
        AtomicBoolean ran=new AtomicBoolean(); ResponseEntity<?> result=commands.execute(actor,action,key,body,()->{ran.set(true); return ResponseEntity.ok(Map.of());});
        assertFalse(ran.get()); assertEquals(1,((JsonNode)result.getBody()).path("version").intValue());
        ApiException conflict=assertThrows(ApiException.class,()->commands.replay(actor,action,key,mapper.valueToTree(Map.of("quantity",3,"expectedVersion",0)))); assertEquals("IDEMPOTENCY_CONFLICT",conflict.code);
    }
}
