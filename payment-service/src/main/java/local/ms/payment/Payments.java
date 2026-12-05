package local.ms.payment;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import local.ms.support.ApiException;
import local.ms.support.Checks;
import local.ms.support.Fingerprint;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@RestController
public class Payments {
    private static final Logger log=LoggerFactory.getLogger(Payments.class);
    private final JdbcTemplate db;
    private final PaymentCommands commands;
    private final PaymentSimulation simulation;
    private final ObjectMapper mapper;
    private final TransactionTemplate tx;

    public Payments(JdbcTemplate db,PaymentCommands commands,PaymentSimulation simulation,ObjectMapper mapper,PlatformTransactionManager manager) {
        this.db=db; this.commands=commands; this.simulation=simulation; this.mapper=mapper;
        tx=new TransactionTemplate(manager); tx.setTimeout(2);
    }
    record Input(String orderId,String amount,String currency) {}
    record Stored(String id,String orderId,String key,String hash,BigDecimal amount,String currency,String status,
                  String plannedOutcome,Instant resolveAt,String failureCode,String closedReason,long version,Instant createdAt,Instant updatedAt) {}

    static Input input(JsonNode body) {
        Checks.fields(body,"orderId","amount","currency");
        String order=Checks.uuid(Checks.string(body,"orderId",36,36));
        String amount=Checks.string(body,"amount",4,15);
        if(!amount.matches("(?:0|[1-9][0-9]{0,11})\\.[0-9]{2}") || new BigDecimal(amount).signum()<=0) throw ApiException.invalid();
        return new Input(order,amount,Checks.choice(body,"currency","CNY"));
    }
    private static Instant instant(ResultSet rs,String name) throws SQLException {
        LocalDateTime timestamp=rs.getObject(name,LocalDateTime.class);
        return timestamp==null?null:timestamp.toInstant(ZoneOffset.UTC);
    }
    private Stored byOrderRow(String order,boolean lock) {
        return db.query("SELECT * FROM payments WHERE order_id=?"+(lock?" FOR UPDATE":""),(rs,n)->new Stored(
            rs.getString("id"),rs.getString("order_id"),rs.getString("idempotency_key"),rs.getString("request_hash"),
            rs.getBigDecimal("amount"),rs.getString("currency"),rs.getString("status"),rs.getString("planned_outcome"),
            instant(rs,"resolve_at"),rs.getString("failure_code"),rs.getString("closed_reason"),rs.getLong("version"),
            instant(rs,"created_at"),instant(rs,"updated_at")),order).stream().findFirst().orElse(null);
    }
    private static ApiException missing() { return new ApiException(404,"PAYMENT_NOT_FOUND","Payment not found"); }
    private static String timestamp(Instant instant) { return instant==null?null:instant.toString(); }
    private Map<String,Object> dto(Stored row) {
        Map<String,Object> result=new LinkedHashMap<>();
        result.put("id",row.id()); result.put("orderId",row.orderId());
        result.put("amount",row.amount()==null?null:row.amount().toPlainString()); result.put("currency",row.currency());
        result.put("status",row.status()); result.put("resolveAt",timestamp(row.resolveAt()));
        result.put("failureCode",row.failureCode()); result.put("closedReason",row.closedReason()); result.put("version",row.version());
        result.put("createdAt",timestamp(row.createdAt())); result.put("updatedAt",timestamp(row.updatedAt()));
        return result;
    }
    private Stored settle(Stored row) {
        if(row==null) throw missing();
        if(row.status().equals("PROCESSING") && !row.resolveAt().isAfter(Instant.now())) {
            String failure=row.plannedOutcome().equals("FAILED")?"SIMULATED_DECLINED":null;
            db.update("UPDATE payments SET status=planned_outcome,failure_code=?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=? AND status='PROCESSING'",failure,row.id());
            log.info("payment_settled paymentId={} orderId={} status={}",row.id(),row.orderId(),row.plannedOutcome());
            return byOrderRow(row.orderId(),false);
        }
        return row;
    }
    @PostMapping("/internal/payments")
    ResponseEntity<?> create(@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.key(key); Input input=input(body);
        String hash=Fingerprint.hash(PaymentCommands.ORDER_ACTOR,"POST:/internal/payments",mapper.valueToTree(input));
        return tx.execute(status->{
            String id=UUID.randomUUID().toString(); PaymentSimulation.Plan plan=simulation.plan(Instant.now());
            // A unique order row serializes create with settle/close, including close-before-create fences.
            db.update("INSERT INTO payments (id,order_id,idempotency_key,request_hash,amount,currency,status,simulation_version,planned_outcome,resolve_at,version,created_at,updated_at) VALUES (?,?,?,?,?,?,'PROCESSING',?,?,?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",
                id,input.orderId(),key,hash,new BigDecimal(input.amount()),input.currency(),plan.version(),plan.outcome(),LocalDateTime.ofInstant(plan.resolveAt(),ZoneOffset.UTC));
            Stored current=byOrderRow(input.orderId(),true);
            if(current==null) throw ApiException.conflict("IDEMPOTENCY_CONFLICT"); // The key belongs to a different order.
            var keyOwners=db.query("SELECT order_id FROM payments WHERE idempotency_key=? FOR UPDATE",(rs,n)->rs.getString(1),key);
            if(!keyOwners.isEmpty() && !keyOwners.getFirst().equals(input.orderId())) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
            if(current.status().equals("CLOSED")) throw ApiException.conflict("PAYMENT_CLOSED");
            if(current.amount().compareTo(new BigDecimal(input.amount()))!=0 || !current.currency().equals(input.currency())) throw ApiException.conflict("AMOUNT_MISMATCH");
            if(!hash.equals(current.hash())) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
            boolean created=id.equals(current.id()); current=settle(current);
            int response=current.status().equals("PROCESSING")?202:created?201:200;
            return ResponseEntity.status(response).body(dto(current));
        });
    }
    @GetMapping("/internal/payments/by-order/{orderId}")
    Map<String,Object> byOrder(@PathVariable String orderId) {
        Checks.uuid(orderId);
        return tx.execute(status->dto(settle(byOrderRow(orderId,true))));
    }
    @GetMapping("/internal/payments/{paymentId}")
    Map<String,Object> byId(@PathVariable String paymentId) {
        Checks.uuid(paymentId);
        String order=db.query("SELECT order_id FROM payments WHERE id=?",(rs,n)->rs.getString(1),paymentId).stream().findFirst().orElseThrow(Payments::missing);
        return byOrder(order);
    }
    @PostMapping("/internal/payments/by-order/{orderId}/close")
    ResponseEntity<?> close(@PathVariable String orderId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.uuid(orderId); Checks.fields(body,"reason");
        String reason=Checks.choice(body,"reason","CANCELLED","EXPIRED","PAYMENT_FAILED","CREATE_FAILED");
        return commands.execute("POST:/internal/payments/by-order/"+orderId+"/close",key,body,()->{
            db.update("INSERT INTO payments (id,order_id,status,closed_reason,version,created_at,updated_at) VALUES (?,?,'CLOSED',?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",UUID.randomUUID().toString(),orderId,reason);
            Stored current=settle(byOrderRow(orderId,true));
            if(current.status().equals("PROCESSING")) {
                db.update("UPDATE payments SET status='CLOSED',closed_reason=?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=?",reason,current.id());
                current=byOrderRow(orderId,false);
                log.info("payment_closed paymentId={} orderId={} reason={}",current.id(),current.orderId(),reason);
            }
            return ResponseEntity.ok(dto(current));
        });
    }
    @Scheduled(fixedDelayString="${app.simulation.settlement-scan-ms:1000}")
    public void settleDue() {
        try {
            var orders=db.query("SELECT order_id FROM payments WHERE status='PROCESSING' AND resolve_at<=UTC_TIMESTAMP(6) ORDER BY resolve_at,order_id LIMIT 100",(rs,n)->rs.getString(1));
            for(String order:orders) {
                try { tx.execute(status->{ settle(byOrderRow(order,true)); return null; }); }
                catch(org.springframework.dao.DataAccessException failure) { log.warn("payment_settlement_retry orderId={} error=DB_UNAVAILABLE",order); }
            }
        } catch(org.springframework.dao.DataAccessException failure) { log.warn("payment_scan_retry error=DB_UNAVAILABLE"); }
    }
}
