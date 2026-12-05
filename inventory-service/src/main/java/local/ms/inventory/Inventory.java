package local.ms.inventory;

import com.fasterxml.jackson.databind.*;
import jakarta.servlet.http.HttpServletRequest;
import java.sql.*;
import java.time.*;
import java.util.*;
import local.ms.support.*;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@RestController
public class Inventory {
    private static final long LIMIT=1_000_000_000_000L;
    // Authenticated Order is one service principal, never an end-user impersonation.
    private static final String ORDER_ACTOR="00000000-0000-4000-8000-000000000005";
    private final JdbcTemplate db;
    private final InventoryCommands commands;
    private final ProductClient products;
    private final ObjectMapper mapper;
    private final TransactionTemplate tx;

    public Inventory(JdbcTemplate db,InventoryCommands commands,ProductClient products,ObjectMapper mapper,PlatformTransactionManager manager) {
        this.db=db; this.commands=commands; this.products=products; this.mapper=mapper;
        tx=new TransactionTemplate(manager); tx.setTimeout(2);
    }
    record Item(String productId,int quantity) {}
    record Reserve(String orderId,List<Item> items,Instant expiresAt,JsonNode normalized) {}
    record Header(String id,String orderId,String hash,String status,Instant expiresAt,String reason,long version) {}

    static long integer(JsonNode body,String name,long min,long max) {
        JsonNode value=body.get(name);
        if(value==null || !value.isIntegralNumber() || !value.canConvertToLong() || value.longValue()<min || value.longValue()>max) throw ApiException.invalid();
        return value.longValue();
    }
    static List<Item> items(JsonNode body) {
        JsonNode input=body.get("items");
        if(input==null || !input.isArray() || input.isEmpty() || input.size()>100) throw ApiException.invalid();
        SortedMap<String,Item> sorted=new TreeMap<>();
        for(JsonNode item:input) {
            Checks.fields(item,"productId","quantity");
            String id=Checks.uuid(Checks.string(item,"productId",36,36));
            Item value=new Item(id,(int)integer(item,"quantity",1,999));
            if(sorted.putIfAbsent(id,value)!=null) throw ApiException.invalid();
        }
        return List.copyOf(sorted.values());
    }
    Reserve reserveRequest(JsonNode body) {
        Checks.fields(body,"orderId","items","expiresAt");
        String order=Checks.uuid(Checks.string(body,"orderId",36,36));
        List<Item> entries=items(body);
        Instant expiry;
        try {
            String value=Checks.string(body,"expiresAt",20,40);
            if(!value.endsWith("Z")) throw ApiException.invalid();
            expiry=Instant.parse(value);
            if(expiry.getNano()%1000!=0 || expiry.atOffset(ZoneOffset.UTC).getYear()<1970 || expiry.atOffset(ZoneOffset.UTC).getYear()>9999) throw ApiException.invalid();
        } catch(DateTimeException e) { throw ApiException.invalid(); }
        JsonNode normalized=mapper.valueToTree(Map.of("orderId",order,"items",entries,"expiresAt",expiry.toString()));
        return new Reserve(order,entries,expiry,normalized);
    }
    static Instant instant(ResultSet rs,String name) throws SQLException {
        LocalDateTime value=rs.getObject(name,LocalDateTime.class);
        return value==null?null:value.toInstant(ZoneOffset.UTC);
    }
    static Map<String,Object> stockDto(ResultSet rs) throws SQLException {
        return Map.of("productId",rs.getString("product_id"),"availableQty",rs.getLong("available_qty"),"reservedQty",rs.getLong("reserved_qty"),"soldQty",rs.getLong("sold_qty"),"version",rs.getLong("version"),"updatedAt",instant(rs,"updated_at").toString());
    }
    Map<String,Object> stock(String productId,boolean lock) {
        return db.query("SELECT * FROM stocks WHERE product_id=?"+(lock?" FOR UPDATE":""),(rs,n)->stockDto(rs),productId).stream().findFirst().orElseThrow(()->lock?ApiException.conflict("STOCK_NOT_INITIALIZED"):ApiException.missing());
    }
    Header header(String orderId,boolean lock) {
        return db.query("SELECT * FROM reservations WHERE order_id=?"+(lock?" FOR UPDATE":""),(rs,n)->new Header(rs.getString("id"),rs.getString("order_id"),rs.getString("reserve_request_hash"),rs.getString("status"),instant(rs,"expires_at"),rs.getString("terminal_reason"),rs.getLong("version")),orderId).stream().findFirst().orElse(null);
    }
    List<Item> reservationItems(String id) {
        return db.query("SELECT product_id,quantity FROM reservation_items WHERE reservation_id=? ORDER BY product_id",(rs,n)->new Item(rs.getString("product_id"),rs.getInt("quantity")),id);
    }
    Map<String,Object> reservation(Header h) {
        Map<String,Object> result=new LinkedHashMap<>();
        result.put("id",h.id()); result.put("orderId",h.orderId()); result.put("status",h.status()); result.put("items",reservationItems(h.id()));
        result.put("expiresAt",h.expiresAt()==null?null:h.expiresAt().toString()); result.put("terminalReason",h.reason()); result.put("version",h.version());
        return result;
    }
    @GetMapping("/api/inventory/{productId}") Map<String,Object> available(@PathVariable String productId) {
        Map<String,Object> stock=stock(Checks.uuid(productId),false);
        return Map.of("productId",stock.get("productId"),"availableQty",stock.get("availableQty"),"updatedAt",stock.get("updatedAt"));
    }
    @GetMapping("/api/admin/inventory/{productId}") Map<String,Object> adminStock(@PathVariable String productId) {
        return stock(Checks.uuid(productId),false);
    }
    @PutMapping("/api/admin/inventory/{productId}/stock") ResponseEntity<?> initialize(@PathVariable String productId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        Checks.uuid(productId); Checks.fields(body,"initialQty"); long initial=integer(body,"initialQty",0,1_000_000_000);
        String actor=jwt.getSubject(),action="PUT:/api/admin/inventory/"+productId+"/stock";
        return commands.execute(actor,action,key,body,true,()->{
            if(db.queryForObject("SELECT COUNT(*) FROM stocks WHERE product_id=?",Long.class,productId)!=0) throw ApiException.conflict("STATE_CONFLICT");
            products.validate(List.of(productId),false,request);
        },()->{
            // INSERT IGNORE only arbitrates an already validated, unique product ID; no quantities are overwritten.
            if(db.update("INSERT IGNORE INTO stocks (product_id,available_qty,reserved_qty,sold_qty,version,created_at,updated_at) VALUES (?,?,0,0,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",productId,initial)!=1) throw ApiException.conflict("STATE_CONFLICT");
            db.update("INSERT INTO stock_adjustments (id,product_id,actor_id,kind,request_key,request_hash,delta,reason,created_at) VALUES (?,?,?,'INITIAL',?,?,?,'Initial stock',UTC_TIMESTAMP(6))",UUID.randomUUID().toString(),productId,actor,key,Fingerprint.hash(actor,action,body),initial);
            return ResponseEntity.status(201).body(stock(productId,false));
        });
    }
    @PostMapping("/api/admin/inventory/{productId}/adjustments") ResponseEntity<?> adjust(@PathVariable String productId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt) {
        Checks.uuid(productId); Checks.fields(body,"delta","expectedVersion","reason");
        long delta=integer(body,"delta",-LIMIT,LIMIT),version=Checks.version(body); String reason=Checks.string(body,"reason",1,200);
        if(delta==0 || reason.isBlank()) throw ApiException.invalid();
        String actor=jwt.getSubject(),action="POST:/api/admin/inventory/"+productId+"/adjustments";
        return commands.execute(actor,action,key,body,false,()->{},()->{
            Map<String,Object> current=stock(productId,true);
            if(((Number)current.get("version")).longValue()!=version) throw ApiException.conflict("VERSION_CONFLICT");
            long available=((Number)current.get("availableQty")).longValue(),reserved=((Number)current.get("reservedQty")).longValue(),sold=((Number)current.get("soldQty")).longValue();
            if(available+delta<0 || available+reserved+sold+delta>LIMIT) throw ApiException.conflict("STOCK_ADJUSTMENT_CONFLICT");
            db.update("UPDATE stocks SET available_qty=available_qty+?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE product_id=?",delta,productId);
            String id=UUID.randomUUID().toString();
            db.update("INSERT INTO stock_adjustments (id,product_id,actor_id,kind,request_key,request_hash,delta,reason,created_at) VALUES (?,?,?,'ADJUSTMENT',?,?,?,?,UTC_TIMESTAMP(6))",id,productId,actor,key,Fingerprint.hash(actor,action,body),delta,reason);
            return ResponseEntity.status(201).body(Map.of("adjustmentId",id,"stock",stock(productId,false)));
        });
    }
    @PostMapping("/internal/inventory/reservations") ResponseEntity<?> reserve(@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.key(key); Reserve input=reserveRequest(body);
        String hash=Fingerprint.hash(ORDER_ACTOR,"POST:/internal/inventory/reservations",input.normalized());
        return tx.execute(status -> {
            Header existing=header(input.orderId(),true);
            if(existing!=null) return reserveReplay(existing,hash);
            if(!input.expiresAt().isAfter(Instant.now())) throw ApiException.conflict("STATE_CONFLICT");
            String id=UUID.randomUUID().toString();
            // Unique order/key insertion serializes reserve with a concurrent release fence.
            db.update("INSERT INTO reservations (id,order_id,reserve_key,reserve_request_hash,status,expires_at,version,created_at,updated_at) VALUES (?,?,?,?,'RESERVED',?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",id,input.orderId(),key,hash,LocalDateTime.ofInstant(input.expiresAt(),ZoneOffset.UTC));
            Header current=header(input.orderId(),true);
            if(current==null) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
            if(!id.equals(current.id())) return reserveReplay(current,hash);
            // Lock every stock in a deterministic order, then validate the whole batch before moving any quantity.
            for(Item item:input.items()) {
                Map<String,Object> currentStock=stock(item.productId(),true);
                if(((Number)currentStock.get("availableQty")).longValue()<item.quantity()) throw ApiException.conflict("INSUFFICIENT_STOCK");
            }
            for(Item item:input.items()) {
                db.update("UPDATE stocks SET available_qty=available_qty-?,reserved_qty=reserved_qty+?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE product_id=?",item.quantity(),item.quantity(),item.productId());
                db.update("INSERT INTO reservation_items (reservation_id,product_id,quantity) VALUES (?,?,?)",id,item.productId(),item.quantity());
            }
            return ResponseEntity.status(201).body(reservation(current));
        });
    }
    ResponseEntity<?> reserveReplay(Header existing,String hash) {
        if(existing.hash()==null) throw ApiException.conflict("STATE_CONFLICT");
        if(!hash.equals(existing.hash())) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
        return ResponseEntity.ok(reservation(existing));
    }
    @GetMapping("/internal/inventory/reservations/by-order/{orderId}") Map<String,Object> byOrder(@PathVariable String orderId) {
        Header current=header(Checks.uuid(orderId),false);
        if(current==null) throw new ApiException(404,"RESERVATION_NOT_FOUND","Reservation not found");
        return reservation(current);
    }
    @PostMapping("/internal/inventory/reservations/by-order/{orderId}/confirm") ResponseEntity<?> confirm(@PathVariable String orderId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.uuid(orderId); Checks.fields(body);
        return commands.execute(ORDER_ACTOR,"POST:/internal/inventory/reservations/by-order/"+orderId+"/confirm",key,body,false,()->{},()->{
            Header current=header(orderId,true);
            if(current==null) throw new ApiException(404,"RESERVATION_NOT_FOUND","Reservation not found");
            if(current.status().equals("CONFIRMED")) return ResponseEntity.ok(reservation(current));
            if(!current.status().equals("RESERVED")) throw ApiException.conflict("STATE_CONFLICT");
            transfer(current,true);
            db.update("UPDATE reservations SET status='CONFIRMED',version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=?",current.id());
            return ResponseEntity.ok(reservation(header(orderId,false)));
        });
    }
    @PostMapping("/internal/inventory/reservations/by-order/{orderId}/release") ResponseEntity<?> release(@PathVariable String orderId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.uuid(orderId); Checks.fields(body,"reason"); String reason=Checks.choice(body,"reason","CANCELLED","EXPIRED","PAYMENT_FAILED","CREATE_FAILED");
        return commands.execute(ORDER_ACTOR,"POST:/internal/inventory/reservations/by-order/"+orderId+"/release",key,body,false,()->{},()->{
            String terminal=reason.equals("EXPIRED")?"EXPIRED":"RELEASED";
            db.update("INSERT INTO reservations (id,order_id,status,terminal_reason,version,created_at,updated_at) VALUES (?,?,?,?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE id=id",UUID.randomUUID().toString(),orderId,terminal,reason);
            Header current=header(orderId,true);
            if(current.status().equals("CONFIRMED")) throw ApiException.conflict("STATE_CONFLICT");
            if(current.status().equals("RESERVED")) {
                transfer(current,false);
                db.update("UPDATE reservations SET status=?,terminal_reason=?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=?",terminal,reason,current.id());
            }
            // First terminal reason wins; later requests with a new key return the original terminal resource.
            return ResponseEntity.ok(reservation(header(orderId,false)));
        });
    }
    private void transfer(Header current,boolean confirm) {
        List<Item> entries=reservationItems(current.id());
        for(Item item:entries) {
            Map<String,Object> stock=stock(item.productId(),true);
            if(((Number)stock.get("reservedQty")).longValue()<item.quantity()) throw ApiException.conflict("STATE_CONFLICT");
        }
        for(Item item:entries) {
            String destination=confirm?"sold_qty":"available_qty";
            db.update("UPDATE stocks SET reserved_qty=reserved_qty-?,"+destination+"="+destination+"+?,version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE product_id=?",item.quantity(),item.quantity(),item.productId());
        }
    }
}
