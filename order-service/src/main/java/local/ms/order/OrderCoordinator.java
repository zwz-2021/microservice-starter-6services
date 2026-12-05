package local.ms.order;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.math.BigDecimal;
import java.sql.*;
import java.time.*;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import local.ms.support.*;
import org.slf4j.*;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/** Durable HTTP saga. Only short, local transactions hold an Order row lock. */
@Component
public class OrderCoordinator {
    private static final Logger log=LoggerFactory.getLogger(OrderCoordinator.class);
    static final Set<String> TERMINAL=Set.of("PAID","CANCELLED","EXPIRED","PAYMENT_FAILED","CREATE_FAILED");
    private final JdbcTemplate db;
    private final ObjectMapper mapper;
    private final OrderHttp http;
    private final TransactionTemplate tx,reads;
    private final AtomicBoolean failAfterReserve;
    record Row(String id,String user,String createHash,long cartVersion,String status,BigDecimal amount,String currency,
               String reservationId,String reservationStatus,String paymentId,String paymentStatus,Instant expires,
               Instant creationDeadline,Instant frozen,String failure,String target,boolean review,long version,Instant created,Instant updated) { }
    record Task(String id,String order,String action,JsonNode payload,int attempts,long version) { }
    record Item(String productId,String productName,long productVersion,String unitPrice,int quantity,String lineAmount,long itemRevision) { }
    public OrderCoordinator(JdbcTemplate db,ObjectMapper mapper,OrderHttp http,PlatformTransactionManager manager,Environment env) {
        this.db=db; this.mapper=mapper; this.http=http;
        tx=new TransactionTemplate(manager); tx.setTimeout(2);
        reads=new TransactionTemplate(manager); reads.setReadOnly(true); reads.setTimeout(2); reads.setIsolationLevel(org.springframework.transaction.TransactionDefinition.ISOLATION_REPEATABLE_READ);
        boolean fault=env.getProperty("app.order.faults.fail-after-reserve-once",Boolean.class,false);
        if(fault && (!Arrays.stream(env.getActiveProfiles()).anyMatch(p->Set.of("local","test").contains(p)) || !Set.of("127.0.0.1","::1","localhost").contains(env.getProperty("server.address","127.0.0.1")))) throw new IllegalStateException("Order fault requires local/test profile and loopback binding");
        failAfterReserve=new AtomicBoolean(fault);
    }
    static Instant instant(ResultSet rs,String name) throws SQLException {
        LocalDateTime value=rs.getObject(name,LocalDateTime.class); return value==null?null:value.toInstant(ZoneOffset.UTC);
    }
    static LocalDateTime timestamp(Instant value) { return value==null?null:LocalDateTime.ofInstant(value,ZoneOffset.UTC); }
    static Row row(ResultSet rs,int n) throws SQLException {
        return new Row(rs.getString("id"),rs.getString("user_id"),rs.getString("create_request_hash"),rs.getLong("cart_version"),rs.getString("status"),rs.getBigDecimal("total_amount"),rs.getString("currency"),rs.getString("reservation_id"),rs.getString("reservation_status"),rs.getString("payment_id"),rs.getString("payment_status"),instant(rs,"expires_at"),instant(rs,"creation_deadline"),instant(rs,"snapshot_frozen_at"),rs.getString("failure_code"),rs.getString("compensation_target"),rs.getBoolean("manual_review_required"),rs.getLong("version"),instant(rs,"created_at"),instant(rs,"updated_at"));
    }
    Row find(String id,boolean lock) { return db.query("SELECT * FROM orders WHERE id=?"+(lock?" FOR UPDATE":""),OrderCoordinator::row,id).stream().findFirst().orElse(null); }
    Row owned(String id,String user,boolean lock) { Row row=find(id,lock); if(row==null || !row.user().equals(user)) throw ApiException.missing(); return row; }
    Row byKey(String user,String key) { return db.query("SELECT * FROM orders WHERE user_id=? AND create_key=?",OrderCoordinator::row,user,key).stream().findFirst().orElse(null); }
    List<Item> items(String order) {
        return db.query("SELECT * FROM order_items WHERE order_id=? ORDER BY product_id",(rs,n)->new Item(rs.getString("product_id"),rs.getString("product_name_snapshot"),rs.getLong("product_version"),rs.getBigDecimal("unit_price_snapshot").toPlainString(),rs.getInt("quantity"),rs.getBigDecimal("line_amount").toPlainString(),rs.getLong("cart_item_revision")),order);
    }
    Map<String,Object> dto(Row row) {
        var result=new LinkedHashMap<String,Object>();
        result.put("id",row.id()); result.put("userId",row.user()); result.put("status",row.status()); result.put("cartVersion",row.cartVersion()); result.put("items",items(row.id()));
        result.put("totalAmount",row.amount()==null?null:row.amount().toPlainString()); result.put("currency",row.currency());
        result.put("reservationId",row.reservationId()); result.put("reservationStatus",row.reservationStatus()); result.put("paymentId",row.paymentId()); result.put("paymentStatus",row.paymentStatus());
        result.put("expiresAt",row.expires()==null?null:row.expires().toString()); result.put("failureCode",row.failure()); result.put("compensationTarget",row.target()); result.put("manualReviewRequired",row.review());
        result.put("version",row.version()); result.put("createdAt",row.created().toString()); result.put("updatedAt",row.updated().toString()); return result;
    }
    Map<String,Object> get(String id,String user) { return reads.execute(s->dto(owned(id,user,false))); }
    Map<String,Object> list(String user,int page,int size) {
        if(page<0 || size<1 || size>100 || page>1_000_000) throw ApiException.invalid();
        return reads.execute(s->{
            var rows=db.query("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",OrderCoordinator::row,user,size,(long)page*size);
            long count=db.queryForObject("SELECT COUNT(*) FROM orders WHERE user_id=?",Long.class,user);
            return Map.of("items",rows.stream().map(this::dto).toList(),"page",page,"size",size,"totalElements",count);
        });
    }
    record Created(String id,boolean fresh) { }
    Created create(String user,String key,long cartVersion,long deadline,OrderHttp.Correlation correlation) {
        JsonNode body=mapper.valueToTree(Map.of("cartVersion",cartVersion)); String hash=Fingerprint.hash(user,"CREATE_ORDER",body);
        Row existing=byKey(user,key);
        if(existing!=null) { sameHash(existing,hash); return new Created(existing.id(),false); }
        http.active(user,deadline,correlation);
        return tx.execute(s->{
            String id=UUID.randomUUID().toString();
            db.update("INSERT INTO orders(id,user_id,create_key,create_request_hash,cart_version,creation_deadline,status,reservation_status,payment_status,manual_review_required,version,created_at,updated_at) VALUES(?,?,?,?,?,TIMESTAMPADD(SECOND,60,UTC_TIMESTAMP(6)),'CREATING','UNKNOWN','NOT_STARTED',FALSE,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",id,user,key,hash,cartVersion);
            Row row=byKey(user,key); sameHash(row,hash);
            if(row.id().equals(id)) queue(row,"BUILD_SNAPSHOT",mapper.valueToTree(Map.of("userId",user,"cartVersion",cartVersion)));
            return new Created(row.id(),row.id().equals(id));
        });
    }
    static void sameHash(Row row,String hash) { if(!hash.equals(row.createHash())) throw ApiException.conflict("IDEMPOTENCY_CONFLICT"); }
    boolean operationExists(String user,String id,String action,String key) {
        return db.queryForObject("SELECT COUNT(*) FROM order_operations WHERE user_id=? AND order_id=? AND action=? AND operation_key=?",Integer.class,user,id,action,key)>0;
    }
    void command(String id,String user,String action,String key,long deadline,OrderHttp.Correlation correlation) {
        Row before=owned(id,user,false);
        if(operationExists(user,id,action,key)) return;
        if(action.equals("PAY")) http.active(user,deadline,correlation);
        tx.executeWithoutResult(s->{
            Row row=owned(id,user,true);
            if(operationExists(user,id,action,key)) return;
            if(action.equals("PAY")) {
                if(row.status().equals("PENDING_PAYMENT")) {
                    if(!row.expires().isAfter(Instant.now())) compensate(row,"EXPIRED","ORDER_EXPIRED");
                    else {
                        change(row,"PAYING","payment_status='UNKNOWN'",new Object[]{});
                        queue(find(id,false),"SUBMIT_PAYMENT",paymentPayload(row));
                    }
                } else if(!Set.of("PAYING","PAYMENT_RECONCILING","STOCK_CONFIRMING","PAID").contains(row.status())) throw ApiException.conflict("STATE_CONFLICT");
            } else {
                if(Set.of("PAID","STOCK_CONFIRMING").contains(row.status())) throw ApiException.conflict("STATE_CONFLICT");
                if(!TERMINAL.contains(row.status()) && !row.status().equals("COMPENSATING")) compensate(row,"CANCELLED",null);
            }
            db.update("INSERT INTO order_operations(id,order_id,user_id,action,operation_key,request_hash,created_at) VALUES(?,?,?,?,?,?,UTC_TIMESTAMP(6))",UUID.randomUUID().toString(),id,user,action,key,Fingerprint.hash(user,action+":"+id,mapper.createObjectNode()));
        });
    }
    JsonNode paymentPayload(Row row) { return mapper.valueToTree(Map.of("orderId",row.id(),"amount",row.amount().toPlainString(),"currency",row.currency())); }
    void change(Row row,String state,String columns,Object... values) {
        List<Object> params=new ArrayList<>(); params.add(state); params.addAll(Arrays.asList(values)); params.add(row.id()); params.add(row.version());
        int changed=db.update("UPDATE orders SET status=?,"+(columns.isEmpty()?"":columns+",")+"version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=? AND version=?",params.toArray());
        if(changed!=1) throw new IllegalStateException("Order CAS lost");
        String nextAction=action(find(row.id(),false));
        if(nextAction==null) db.update("UPDATE coordination_tasks SET status='DONE',lease_until=NULL,updated_at=UTC_TIMESTAMP(6) WHERE order_id=? AND status<>'DONE'",row.id());
        else db.update("UPDATE coordination_tasks SET status='DONE',lease_until=NULL,updated_at=UTC_TIMESTAMP(6) WHERE order_id=? AND action<>? AND status<>'DONE'",row.id(),nextAction);
        log.info("coordination orderId={} from={} state={} version={}",row.id(),row.status(),state,row.version()+1);
    }
    void compensate(Row row,String target,String failure) {
        if(row.status().equals("COMPENSATING")) return;
        change(row,"COMPENSATING","compensation_target=?,failure_code=COALESCE(?,failure_code)",target,failure);
        Row current=find(row.id(),false);
        queue(current,"CLOSE_PAYMENT",mapper.valueToTree(Map.of("reason",target)));
    }
    void queue(Row row,String action,JsonNode payload) {
        String hash=Fingerprint.hash(row.id(),action,payload);
        db.update("INSERT INTO coordination_tasks(id,order_id,action,payload_json,request_hash,status,attempts,next_attempt_at,created_at,updated_at) VALUES(?,?,?,?,?,'PENDING',0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",UUID.randomUUID().toString(),row.id(),action,payload.toString(),hash);
        String saved=db.queryForObject("SELECT request_hash FROM coordination_tasks WHERE order_id=? AND action=?",String.class,row.id(),action);
        if(!hash.equals(saved)) throw new IllegalStateException("Fixed task payload changed");
    }
    String action(Row row) {
        return switch(row.status()) {
            case "CREATING" -> row.frozen()==null?"BUILD_SNAPSHOT":"RESERVE";
            case "PAYING" -> "SUBMIT_PAYMENT";
            case "PAYMENT_RECONCILING" -> "QUERY_PAYMENT";
            case "COMPENSATING" -> Set.of("FAILED","CLOSED").contains(row.paymentStatus())?"RELEASE_STOCK":"CLOSE_PAYMENT";
            case "STOCK_CONFIRMING" -> "CONFIRM_STOCK";
            case "PAID" -> "CLEANUP_CART";
            default -> null;
        };
    }
    Task claim(String order) {
        return tx.execute(s->{
            Row row=find(order,true); if(row==null) return null;
            expire(row); row=find(order,false); String action=action(row); if(action==null) return null;
            List<Map<String,Object>> candidates=db.queryForList("SELECT * FROM coordination_tasks WHERE order_id=? AND action=? AND ((status='PENDING' AND next_attempt_at<=UTC_TIMESTAMP(6)) OR (status='RUNNING' AND lease_until<=UTC_TIMESTAMP(6))) FOR UPDATE",order,action);
            if(candidates.isEmpty()) return null;
            var task=candidates.get(0); int attempts=((Number)task.get("attempts")).intValue()+1;
            db.update("UPDATE coordination_tasks SET status='RUNNING',attempts=?,lease_until=TIMESTAMPADD(SECOND,30,UTC_TIMESTAMP(6)),updated_at=UTC_TIMESTAMP(6) WHERE id=?",attempts,task.get("id"));
            try { return new Task(task.get("id").toString(),order,action,mapper.readTree(task.get("payload_json").toString()),attempts,row.version()); }
            catch(java.io.IOException e) { throw new IllegalStateException("Invalid durable task",e); }
        });
    }
    void expire(Row row) {
        if(row.status().equals("CREATING") && !row.creationDeadline().isAfter(Instant.now())) compensate(row,"CREATE_FAILED","CREATION_TIMEOUT");
        else if(Set.of("PENDING_PAYMENT","PAYING","PAYMENT_RECONCILING").contains(row.status()) && !row.expires().isAfter(Instant.now())) compensate(row,"EXPIRED","ORDER_EXPIRED");
    }
    public void drive(String order,long deadline,OrderHttp.Correlation correlation) {
        for(int step=0;step<8 && deadline-System.nanoTime()>Duration.ofMillis(100).toNanos();step++) {
            Task task=claim(order); if(task==null) return;
            try {
                JsonNode result=execute(task,deadline,correlation);
                apply(task,result);
            } catch(Exception failure) {
                failed(task,failure); return;
            }
        }
    }
    JsonNode execute(Task task,long deadline,OrderHttp.Correlation correlation) {
        Row row=find(task.order(),false);
        String inventory="/internal/inventory/reservations/by-order/"+task.order(),payment="/internal/payments/by-order/"+task.order();
        return switch(task.action()) {
            case "BUILD_SNAPSHOT" -> buildSnapshot(task,deadline,correlation);
            case "RESERVE" -> http.call("inventory","POST","/internal/inventory/reservations",task.payload(),"reserve:"+task.order(),deadline,correlation);
            case "SUBMIT_PAYMENT" -> http.call("payment","POST","/internal/payments",task.payload(),"pay:"+task.order(),deadline,correlation);
            case "QUERY_PAYMENT" -> {
                try { yield http.call("payment","GET",payment,null,null,deadline,correlation); }
                catch(ApiException e) { if(e.status!=404) throw e; yield http.call("payment","POST","/internal/payments",paymentPayload(row),"pay:"+task.order(),deadline,correlation); }
            }
            case "CLOSE_PAYMENT" -> http.call("payment","POST",payment+"/close",task.payload(),"close:"+task.order(),deadline,correlation);
            case "CONFIRM_STOCK" -> http.call("inventory","POST",inventory+"/confirm",task.payload(),"confirm:"+task.order(),deadline,correlation);
            case "RELEASE_STOCK" -> http.call("inventory","POST",inventory+"/release",task.payload(),"release:"+task.order(),deadline,correlation);
            case "CLEANUP_CART" -> http.call("cart","POST","/internal/carts/"+row.user()+"/checkout-cleanup",task.payload(),"cleanup:"+task.order(),deadline,correlation);
            default -> throw new IllegalStateException("Unknown task");
        };
    }
    JsonNode buildSnapshot(Task task,long deadline,OrderHttp.Correlation correlation) {
        String user=task.payload().path("userId").asText(); long version=task.payload().path("cartVersion").asLong();
        JsonNode cart=http.call("cart","GET","/internal/carts/"+user+"/snapshot?expectedVersion="+version,null,null,deadline,correlation);
        if(!user.equals(cart.path("userId").asText()) || cart.path("cartVersion").asLong(-1)!=version || !cart.path("items").isArray() || cart.path("items").isEmpty() || cart.path("items").size()>100) throw OrderHttp.unavailable();
        SortedMap<String,JsonNode> cartItems=new TreeMap<>();
        for(JsonNode item:cart.path("items")) {
            String id=Checks.uuid(item.path("productId").asText());
            if(cartItems.put(id,item)!=null || !item.path("quantity").isIntegralNumber() || item.path("quantity").asLong()<1 || item.path("quantity").asLong()>999 || !item.path("itemRevision").isIntegralNumber() || item.path("itemRevision").asLong()<1 || item.path("itemRevision").asLong()>9007199254740991L) throw OrderHttp.unavailable();
        }
        JsonNode productResponse=http.call("product","POST","/internal/products/batch-validate",mapper.valueToTree(Map.of("productIds",cartItems.keySet(),"requireOnSale",true)),null,deadline,correlation);
        if(!productResponse.path("products").isArray() || productResponse.path("products").size()!=cartItems.size()) throw OrderHttp.unavailable();
        List<Item> frozen=new ArrayList<>(); Set<String> seen=new HashSet<>(); BigDecimal total=BigDecimal.ZERO.setScale(2);
        for(JsonNode product:productResponse.path("products")) {
            String id=product.path("id").asText(); JsonNode entry=cartItems.get(id);
            if(entry==null || !seen.add(id) || !"ON_SALE".equals(product.path("status").asText()) || !"CNY".equals(product.path("currency").asText()) || !product.path("unitPrice").isTextual() || !product.path("unitPrice").asText().matches("(?:0|[1-9][0-9]{0,5})\\.[0-9]{2}") || !product.path("version").isIntegralNumber() || product.path("version").asLong()<0 || product.path("version").asLong()>9007199254740991L || !product.path("name").isTextual() || product.path("name").asText().isBlank() || product.path("name").asText().codePointCount(0,product.path("name").asText().length())>120) throw OrderHttp.unavailable();
            BigDecimal price=new BigDecimal(product.path("unitPrice").asText()); if(price.signum()<=0) throw OrderHttp.unavailable();
            int quantity=entry.path("quantity").asInt(); BigDecimal line=price.multiply(BigDecimal.valueOf(quantity)); total=total.add(line);
            frozen.add(new Item(id,product.path("name").asText(),product.path("version").asLong(),price.toPlainString(),quantity,line.toPlainString(),entry.path("itemRevision").asLong()));
        }
        if(total.signum()<=0 || total.compareTo(new BigDecimal("999999999999.99"))>0) throw new ApiException(409,"ORDER_AMOUNT_OVERFLOW","Order total too large");
        frozen.sort(Comparator.comparing(Item::productId)); return mapper.valueToTree(Map.of("items",frozen,"totalAmount",total.toPlainString()));
    }
    boolean lease(Task task) {
        return db.queryForObject("SELECT COUNT(*) FROM coordination_tasks WHERE id=? AND status='RUNNING' AND attempts=? AND lease_until>UTC_TIMESTAMP(6)",Integer.class,task.id(),task.attempts())==1;
    }
    void done(Task task) { db.update("UPDATE coordination_tasks SET status='DONE',lease_until=NULL,last_error_code=NULL,updated_at=UTC_TIMESTAMP(6) WHERE id=? AND attempts=?",task.id(),task.attempts()); }
    void apply(Task task,JsonNode result) {
        tx.executeWithoutResult(s->{
            Row row=find(task.order(),true); if(!lease(task)) return;
            if(row.version()!=task.version() || !task.action().equals(action(row))) { done(task); return; }
            switch(task.action()) {
                case "BUILD_SNAPSHOT" -> {
                    Instant frozen=Instant.now().truncatedTo(ChronoUnit.MICROS),expires=frozen.plusSeconds(900);
                    for(JsonNode item:result.path("items")) db.update("INSERT INTO order_items(order_id,product_id,product_name_snapshot,product_version,unit_price_snapshot,quantity,line_amount,cart_item_revision) VALUES(?,?,?,?,?,?,?,?)",row.id(),item.path("productId").asText(),item.path("productName").asText(),item.path("productVersion").asLong(),item.path("unitPrice").asText(),item.path("quantity").asInt(),item.path("lineAmount").asText(),item.path("itemRevision").asLong());
                    change(row,"CREATING","snapshot_frozen_at=?,total_amount=?,currency='CNY',expires_at=?",timestamp(frozen),result.path("totalAmount").asText(),timestamp(expires));
                    List<Map<String,Object>> entries=new ArrayList<>(); for(JsonNode item:result.path("items")) entries.add(Map.of("productId",item.path("productId").asText(),"quantity",item.path("quantity").asInt()));
                    queue(find(row.id(),false),"RESERVE",mapper.valueToTree(Map.of("orderId",row.id(),"items",entries,"expiresAt",expires.toString())));
                }
                case "RESERVE" -> {
                    inventoryResult(row,result,"RESERVED");
                    if(failAfterReserve.compareAndSet(true,false)) { log.warn("fault injected orderId={} action=RESERVE point=local-save-after-reserve",row.id()); throw new SaveAfterReserveFailure(); }
                    change(row,"PENDING_PAYMENT","reservation_id=?,reservation_status='RESERVED'",result.path("id").asText());
                }
                case "SUBMIT_PAYMENT","QUERY_PAYMENT","CLOSE_PAYMENT" -> paymentResult(task,row,result);
                case "CONFIRM_STOCK" -> {
                    inventoryResult(row,result,"CONFIRMED"); change(row,"PAID","reservation_id=?,reservation_status='CONFIRMED'",result.path("id").asText());
                    List<Map<String,Object>> entries=items(row.id()).stream().map(i->Map.<String,Object>of("productId",i.productId(),"quantity",i.quantity(),"itemRevision",i.itemRevision())).toList();
                    queue(find(row.id(),false),"CLEANUP_CART",mapper.valueToTree(Map.of("orderId",row.id(),"items",entries)));
                }
                case "RELEASE_STOCK" -> {
                    inventoryResult(row,result,row.target().equals("EXPIRED")?"EXPIRED":"RELEASED");
                    change(row,row.target(),"reservation_id=?,reservation_status=?",result.path("id").asText(),result.path("status").asText());
                }
                case "CLEANUP_CART" -> { if(!row.id().equals(result.path("orderId").asText())) throw OrderHttp.unavailable(); }
                default -> throw new IllegalStateException("Unknown task");
            }
            // QUERY must stay pending while PROCESSING. Its next query is durably scheduled.
            if(task.action().equals("QUERY_PAYMENT") && result.path("status").asText().equals("PROCESSING")) pending(task,"PAYMENT_PROCESSING",1); else done(task);
        });
    }
    void inventoryResult(Row row,JsonNode result,String expected) {
        if(!row.id().equals(result.path("orderId").asText()) || !expected.equals(result.path("status").asText())) throw new InvariantFailure();
        try { Checks.uuid(result.path("id").asText()); } catch(ApiException e) { throw new InvariantFailure(); }
        if(Set.of("RESERVED","CONFIRMED").contains(expected)) {
            SortedMap<String,Integer> expectedItems=new TreeMap<>(),actual=new TreeMap<>(); for(Item item:items(row.id())) expectedItems.put(item.productId(),item.quantity());
            if(!result.path("items").isArray()) throw new InvariantFailure();
            for(JsonNode item:result.path("items")) if(actual.put(item.path("productId").asText(),item.path("quantity").asInt())!=null) throw new InvariantFailure();
            if(!expectedItems.equals(actual)) throw new InvariantFailure();
        }
    }
    void paymentResult(Task task,Row row,JsonNode result) {
        if(!row.id().equals(result.path("orderId").asText())) throw new InvariantFailure();
        try { Checks.uuid(result.path("id").asText()); } catch(ApiException e) { throw new InvariantFailure(); }
        String status=result.path("status").asText(); if(!Set.of("PROCESSING","SUCCESS","FAILED","CLOSED").contains(status)) throw new InvariantFailure();
        if(!result.path("amount").isNull() && !result.path("amount").isMissingNode()) {
            try { if(row.amount()==null || row.amount().compareTo(new BigDecimal(result.path("amount").asText()))!=0 || !row.currency().equals(result.path("currency").asText())) throw new InvariantFailure(); }
            catch(NumberFormatException e) { throw new InvariantFailure(); }
        } else if(!status.equals("CLOSED")) throw new InvariantFailure();
        if(status.equals("SUCCESS")) {
            change(row,"STOCK_CONFIRMING","payment_id=?,payment_status='SUCCESS',failure_code=CASE WHEN compensation_target IS NOT NULL THEN 'CANCEL_REJECTED_PAYMENT_SUCCESS' ELSE failure_code END",result.path("id").asText());
            queue(find(row.id(),false),"CONFIRM_STOCK",mapper.createObjectNode());
        } else if(status.equals("FAILED") || status.equals("CLOSED")) {
            String target=row.target()==null?"PAYMENT_FAILED":row.target();
            change(row,"COMPENSATING","payment_id=?,payment_status=?,compensation_target=COALESCE(compensation_target,?),failure_code=COALESCE(failure_code,?)",result.path("id").asText(),status,target,status.equals("FAILED")?"SIMULATED_PAYMENT_FAILED":"PAYMENT_CLOSED");
            queue(find(row.id(),false),"RELEASE_STOCK",mapper.valueToTree(Map.of("reason",target)));
        } else {
            if(task.action().equals("CLOSE_PAYMENT")) throw new InvariantFailure();
            change(row,"PAYMENT_RECONCILING","payment_id=?,payment_status='PROCESSING'",result.path("id").asText());
            queue(find(row.id(),false),"QUERY_PAYMENT",mapper.valueToTree(Map.of("orderId",row.id())));
        }
    }
    void pending(Task task,String code,int seconds) {
        db.update("UPDATE coordination_tasks SET status='PENDING',lease_until=NULL,last_error_code=?,next_attempt_at=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)),updated_at=UTC_TIMESTAMP(6) WHERE id=? AND attempts=?",code,seconds,task.id(),task.attempts());
    }
    void failed(Task task,Exception failure) {
        String code=failure instanceof ApiException api?api.code:failure instanceof SaveAfterReserveFailure?"ORDER_SAVE_FAILED":failure instanceof InvariantFailure?"REMOTE_INVARIANT_VIOLATION":"COORDINATION_RETRY";
        log.warn("coordination orderId={} action={} attempt={} error={}",task.order(),task.action(),task.attempts(),code);
        try {
            tx.executeWithoutResult(s->{
                Row row=find(task.order(),true); if(!lease(task)) return;
                if(row.version()!=task.version() || !task.action().equals(action(row))) { done(task); return; }
                if(failure instanceof SaveAfterReserveFailure) { compensate(row,"CREATE_FAILED",code); done(task); }
                else if(task.action().equals("SUBMIT_PAYMENT")) {
                    change(row,"PAYMENT_RECONCILING","payment_status='UNKNOWN'",new Object[]{});
                    queue(find(row.id(),false),"QUERY_PAYMENT",mapper.valueToTree(Map.of("orderId",row.id()))); done(task);
                } else if((task.action().equals("BUILD_SNAPSHOT") || task.action().equals("RESERVE")) && failure instanceof ApiException api && Set.of(400,404,409).contains(api.status)) {
                    compensate(row,"CREATE_FAILED",code); done(task);
                } else {
                    pending(task,code,(int)Math.min(30,1L<<Math.min(5,task.attempts()-1)));
                    if(failure instanceof InvariantFailure || row.created().plusSeconds(300).isBefore(Instant.now())) db.update("UPDATE orders SET manual_review_required=TRUE WHERE id=?",row.id());
                }
            });
        } catch(Exception retryFailure) { log.warn("coordination orderId={} action={} error=LOCAL_RETRY_PERSIST_FAILED",task.order(),task.action()); }
    }
    List<String> dueOrders() {
        // A retry advances its due time, so an undispatched order cannot stay behind
        // the same hot LIMIT 50 batch when processing takes longer than the backoff.
        return db.queryForList("""
            SELECT due.id FROM (
                SELECT id,creation_deadline AS due_at FROM orders
                WHERE status='CREATING' AND creation_deadline<=UTC_TIMESTAMP(6)
                UNION ALL
                SELECT id,expires_at AS due_at FROM orders
                WHERE status IN ('PENDING_PAYMENT','PAYING','PAYMENT_RECONCILING') AND expires_at<=UTC_TIMESTAMP(6)
                UNION ALL
                SELECT order_id AS id,next_attempt_at AS due_at FROM coordination_tasks
                WHERE status='PENDING' AND next_attempt_at<=UTC_TIMESTAMP(6)
                UNION ALL
                SELECT order_id AS id,lease_until AS due_at FROM coordination_tasks
                WHERE status='RUNNING' AND lease_until<=UTC_TIMESTAMP(6)
            ) due
            GROUP BY due.id ORDER BY MIN(due.due_at),due.id LIMIT 50
            """,String.class);
    }
    @Scheduled(fixedDelay=5000,initialDelay=5000)
    public void recover() {
        try {
            var due=dueOrders();
            for(String id:due) drive(id,System.nanoTime()+Duration.ofSeconds(8).toNanos(),OrderHttp.Correlation.background(id));
        } catch(Exception e) { log.warn("coordination recovery error=LOCAL_RECOVERY_RETRY"); }
    }
    static class InvariantFailure extends RuntimeException { }
    static class SaveAfterReserveFailure extends RuntimeException { }
}
