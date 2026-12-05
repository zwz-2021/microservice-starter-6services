package local.ms.inventory;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class InventoryCommandsTest {
    ObjectMapper mapper=new ObjectMapper();
    @Test void concurrentInitializationCompletionWinsOverPreflightConflict() {
        JdbcTemplate db=mock(JdbcTemplate.class); PlatformTransactionManager manager=mock(PlatformTransactionManager.class);
        InventoryCommands commands=new InventoryCommands(db,mapper,manager);
        String actor=UUID.randomUUID().toString(),action="PUT:/api/admin/inventory/"+UUID.randomUUID()+"/stock",key="initialize";
        JsonNode body=mapper.valueToTree(Map.of("initialQty",10));
        Map<String,Object> committed=Map.of("request_hash",Fingerprint.hash(actor,action,body),"result_json","{\"availableQty\":10,\"version\":0}","response_status",201);
        AtomicInteger reads=new AtomicInteger();
        when(db.queryForList("SELECT request_hash,result_json,response_status FROM api_dedup WHERE actor_id=? AND action=? AND idempotency_key=?",actor,action,key))
            .thenAnswer(call->reads.getAndIncrement()==0?List.of():List.of(committed));
        var response=commands.execute(actor,action,key,body,true,()->{ throw ApiException.conflict("STATE_CONFLICT"); },()->{ fail("Already completed command must not run again"); return null; });
        assertEquals(200,response.getStatusCode().value()); assertEquals(10,((JsonNode)response.getBody()).path("availableQty").intValue());
        assertEquals(2,reads.get()); verifyNoInteractions(manager);
    }
    @Test void unrelatedKeyPreflightFailureIsPreservedWithoutTransaction() {
        JdbcTemplate db=mock(JdbcTemplate.class); PlatformTransactionManager manager=mock(PlatformTransactionManager.class);
        InventoryCommands commands=new InventoryCommands(db,mapper,manager);
        ApiException original=ApiException.conflict("STATE_CONFLICT");
        assertSame(original,assertThrows(ApiException.class,()->commands.execute(UUID.randomUUID().toString(),"initialize","new-key",mapper.valueToTree(Map.of("initialQty",1)),true,()->{ throw original; },()->{ fail("Failed preflight must not write"); return null; })));
        verifyNoInteractions(manager);
    }
}
