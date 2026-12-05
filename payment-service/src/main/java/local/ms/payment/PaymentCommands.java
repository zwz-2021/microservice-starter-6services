package local.ms.payment;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;
import local.ms.support.ApiException;
import local.ms.support.Checks;
import local.ms.support.Fingerprint;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/** Close receipts and the immutable close fence commit in one service-local transaction. */
@Component
public class PaymentCommands {
    static final String ORDER_ACTOR="00000000-0000-4000-8000-000000000005";
    private final JdbcTemplate db;
    private final ObjectMapper mapper;
    private final TransactionTemplate tx;
    public PaymentCommands(JdbcTemplate db,ObjectMapper mapper,PlatformTransactionManager manager) {
        this.db=db; this.mapper=mapper; tx=new TransactionTemplate(manager); tx.setTimeout(2);
    }
    ResponseEntity<?> execute(String action,String key,JsonNode body,Supplier<ResponseEntity<?>> operation) {
        Checks.key(key); String hash=Fingerprint.hash(ORDER_ACTOR,action,body);
        try {
            return tx.execute(status->{
                db.update("INSERT INTO api_dedup (actor_id,action,idempotency_key,request_hash,response_status,created_at) VALUES (?,?,?,?,0,UTC_TIMESTAMP(6))",ORDER_ACTOR,action,key,hash);
                ResponseEntity<?> response=operation.get();
                JsonNode result=mapper.valueToTree(response.getBody());
                db.update("UPDATE api_dedup SET resource_id=?,result_json=?,response_status=? WHERE actor_id=? AND action=? AND idempotency_key=?",result.path("id").asText(null),result.toString(),response.getStatusCode().value(),ORDER_ACTOR,action,key);
                return response;
            });
        } catch(DuplicateKeyException failure) {
            List<Map<String,Object>> rows=db.queryForList("SELECT request_hash,result_json,response_status FROM api_dedup WHERE actor_id=? AND action=? AND idempotency_key=?",ORDER_ACTOR,action,key);
            if(rows.isEmpty()) throw failure;
            Map<String,Object> row=rows.getFirst();
            if(!hash.equals(row.get("request_hash"))) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
            try { return ResponseEntity.status(((Number)row.get("response_status")).intValue()).body(mapper.readTree(row.get("result_json").toString())); }
            catch(java.io.IOException e) { throw new IllegalStateException("Invalid stored payment command result",e); }
        }
    }
}
