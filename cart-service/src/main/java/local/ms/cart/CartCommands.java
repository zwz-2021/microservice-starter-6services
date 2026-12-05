package local.ms.cart;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import java.util.function.Supplier;
import local.ms.support.*;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

// Commands and their replay result commit together in this service's Schema.
@Component
public class CartCommands {
    private final JdbcTemplate db;
    private final ObjectMapper mapper;
    private final TransactionTemplate tx;
    public CartCommands(JdbcTemplate db,ObjectMapper mapper,PlatformTransactionManager manager) {
        this.db=db; this.mapper=mapper; tx=new TransactionTemplate(manager); tx.setTimeout(2);
    }
    public ResponseEntity<?> replay(String actor,String action,String key,JsonNode body) {
        Checks.key(key);
        List<Map<String,Object>> rows=db.queryForList("SELECT request_hash,result_json,response_status FROM api_dedup WHERE actor_id=? AND action=? AND idempotency_key=?",actor,action,key);
        if(rows.isEmpty()) return null;
        Map<String,Object> row=rows.getFirst();
        if(!Fingerprint.hash(actor,action,body).equals(row.get("request_hash"))) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
        try { return ResponseEntity.status(((Number)row.get("response_status")).intValue()).body(mapper.readTree(row.get("result_json").toString())); }
        catch(java.io.IOException ex) { throw new IllegalStateException("Invalid stored command result",ex); }
    }
    public ResponseEntity<?> execute(String actor,String action,String key,JsonNode body,Supplier<ResponseEntity<?>> operation) {
        Checks.key(key); String hash=Fingerprint.hash(actor,action,body);
        try {
            return tx.execute(status -> {
                db.update("INSERT INTO api_dedup (actor_id,action,idempotency_key,request_hash,response_status,created_at) VALUES (?,?,?,?,0,UTC_TIMESTAMP(6))",actor,action,key,hash);
                ResponseEntity<?> response=operation.get();
                JsonNode result=mapper.valueToTree(response.getBody());
                db.update("UPDATE api_dedup SET resource_id=?,result_json=?,response_status=? WHERE actor_id=? AND action=? AND idempotency_key=?",result.path("id").asText(null),result.toString(),response.getStatusCode().value(),actor,action,key);
                return response;
            });
        } catch(DuplicateKeyException e) {
            ResponseEntity<?> saved=replay(actor,action,key,body);
            if(saved==null) throw e;
            return saved;
        }
    }
}
