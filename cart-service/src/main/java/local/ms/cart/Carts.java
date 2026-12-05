package local.ms.cart;

import com.fasterxml.jackson.databind.*;
import jakarta.servlet.http.HttpServletRequest;
import java.sql.*;
import java.time.*;
import java.util.*;
import local.ms.support.*;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.*;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@RestController
public class Carts {
    private static final long MAX_VERSION=9007199254740991L;
    private final JdbcTemplate db;
    private final ObjectMapper mapper;
    private final CartCommands commands;
    private final ProductClient products;
    private final TransactionTemplate reads, snapshots;
    record CartRow(String id,long version,String updatedAt) {}
    public Carts(JdbcTemplate db,ObjectMapper mapper,CartCommands commands,ProductClient products,PlatformTransactionManager manager) {
        this.db=db; this.mapper=mapper; this.commands=commands; this.products=products;
        reads=new TransactionTemplate(manager); reads.setReadOnly(true); reads.setTimeout(2); reads.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
        snapshots=new TransactionTemplate(manager); snapshots.setTimeout(2);
    }
    static String timestamp(ResultSet rs,String column) throws SQLException {
        return rs.getObject(column,LocalDateTime.class).toInstant(ZoneOffset.UTC).toString();
    }
    CartRow cart(String user,boolean locked) {
        return db.query("SELECT id,version,updated_at FROM carts WHERE user_id=?"+(locked?" FOR UPDATE":""),
            (rs,n)->new CartRow(rs.getString("id"),rs.getLong("version"),timestamp(rs,"updated_at")),user).stream().findFirst().orElse(null);
    }
    List<Map<String,Object>> items(CartRow row) {
        if(row==null) return List.of();
        return db.query("SELECT product_id,quantity,item_revision FROM cart_items WHERE cart_id=? ORDER BY product_id",
            (rs,n)->Map.<String,Object>of("productId",rs.getString("product_id"),"quantity",rs.getInt("quantity"),"itemRevision",rs.getLong("item_revision")),row.id());
    }
    Map<String,Object> dto(String user,CartRow row) {
        Map<String,Object> result=new LinkedHashMap<>(); result.put("id",row==null?null:row.id()); result.put("userId",user);
        result.put("version",row==null?0:row.version()); result.put("items",items(row)); result.put("updatedAt",row==null?null:row.updatedAt()); return result;
    }
    static int quantity(JsonNode body) {
        JsonNode value=body.get("quantity");
        if(value==null || !value.isIntegralNumber() || !value.canConvertToInt() || value.intValue()<1 || value.intValue()>999) throw ApiException.invalid();
        return value.intValue();
    }
    static void expected(CartRow row,long version,String code) {
        if((row==null?0:row.version())!=version) throw ApiException.conflict(code);
    }
    CartRow lock(String user,long version,boolean create) {
        // Upsert serializes concurrent first adds on the unique user_id without a cross-service lock.
        if(create) db.update("INSERT INTO carts (id,user_id,version,created_at,updated_at) VALUES (?,?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE user_id=user_id",UUID.randomUUID().toString(),user);
        CartRow row=cart(user,true); expected(row,version,"VERSION_CONFLICT"); return row;
    }
    long advance(CartRow row) {
        if(row.version()>=MAX_VERSION) throw ApiException.conflict("VERSION_CONFLICT");
        long next=row.version()+1;
        db.update("UPDATE carts SET version=?,updated_at=UTC_TIMESTAMP(6) WHERE id=?",next,row.id()); return next;
    }
    Map<String,Object> item(List<Map<String,Object>> items,String product) {
        return items.stream().filter(i->product.equals(i.get("productId"))).findFirst().orElse(null);
    }
    ResponseEntity<?> preflight(String user,String action,String key,JsonNode body,Runnable operation) {
        try { operation.run(); return null; }
        catch(ApiException failure) {
            // Another copy can commit after the initial replay check. Local read transactions have
            // ended here, so recover its saved result before rejecting stale state or Product failure.
            ResponseEntity<?> saved=commands.replay(user,action,key,body);
            if(saved!=null) return saved;
            throw failure;
        }
    }
    @GetMapping("/api/cart") Map<String,Object> get(@AuthenticationPrincipal Jwt jwt) {
        String user=jwt.getSubject(); return reads.execute(tx->dto(user,cart(user,false)));
    }
    @PostMapping("/api/cart/items") ResponseEntity<?> add(@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        Checks.fields(body,"productId","quantity","expectedVersion"); String product=Checks.uuid(Checks.string(body,"productId",36,36)); int amount=quantity(body); long version=Checks.version(body);
        String user=jwt.getSubject(),action="POST:/api/cart/items";
        ResponseEntity<?> saved=commands.replay(user,action,key,body); if(saved!=null) return saved;
        saved=preflight(user,action,key,body,()->products.validate(List.of(product),true,request)); if(saved!=null) return saved;
        return commands.execute(user,action,key,body,()->{
            CartRow row=lock(user,version,true); List<Map<String,Object>> all=items(row); Map<String,Object> old=item(all,product);
            int total=amount+(old==null?0:((Number)old.get("quantity")).intValue());
            if(total>999 || old==null && all.size()>=100) throw ApiException.invalid();
            long revision=advance(row);
            db.update("INSERT INTO cart_items (cart_id,product_id,quantity,item_revision,updated_at) VALUES (?,?,?,?,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE quantity=VALUES(quantity),item_revision=VALUES(item_revision),updated_at=UTC_TIMESTAMP(6)",row.id(),product,total,revision);
            return ResponseEntity.ok(dto(user,cart(user,false)));
        });
    }
    @PatchMapping("/api/cart/items/{productId}") ResponseEntity<?> patch(@PathVariable String productId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        Checks.uuid(productId); Checks.fields(body,"quantity","expectedVersion"); int amount=quantity(body); long version=Checks.version(body);
        String user=jwt.getSubject(),action="PATCH:/api/cart/items/"+productId;
        ResponseEntity<?> saved=commands.replay(user,action,key,body); if(saved!=null) return saved;
        saved=preflight(user,action,key,body,()->{
            // Read and release the local transaction before the real Product HTTP request.
            Map<String,Object> before=reads.execute(tx->{ CartRow row=cart(user,false); expected(row,version,"VERSION_CONFLICT"); Map<String,Object> current=item(items(row),productId); if(current==null) throw ApiException.missing(); return current; });
            if(amount>((Number)before.get("quantity")).intValue()) products.validate(List.of(productId),true,request);
        });
        if(saved!=null) return saved;
        return commands.execute(user,action,key,body,()->{
            CartRow row=lock(user,version,false); Map<String,Object> old=item(items(row),productId); if(old==null) throw ApiException.missing();
            if(amount!=((Number)old.get("quantity")).intValue()) {
                long revision=advance(row);
                db.update("UPDATE cart_items SET quantity=?,item_revision=?,updated_at=UTC_TIMESTAMP(6) WHERE cart_id=? AND product_id=?",amount,revision,row.id(),productId);
            }
            return ResponseEntity.ok(dto(user,cart(user,false)));
        });
    }
    @DeleteMapping("/api/cart/items/{productId}") ResponseEntity<?> delete(@PathVariable String productId,@RequestParam long expectedVersion,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt) {
        Checks.uuid(productId); JsonNode body=mapper.valueToTree(Map.of("expectedVersion",expectedVersion)); long version=Checks.version(body);
        String user=jwt.getSubject(),action="DELETE:/api/cart/items/"+productId;
        return commands.execute(user,action,key,body,()->{
            CartRow row=lock(user,version,false);
            if(row!=null && db.update("DELETE FROM cart_items WHERE cart_id=? AND product_id=?",row.id(),productId)>0) advance(row);
            return ResponseEntity.ok(dto(user,cart(user,false)));
        });
    }
    @GetMapping("/internal/carts/{userId}/snapshot") Map<String,Object> snapshot(@PathVariable String userId,@RequestParam long expectedVersion) {
        Checks.userId(userId); Checks.version(mapper.valueToTree(Map.of("expectedVersion",expectedVersion)));
        return snapshots.execute(tx->{
            CartRow row=cart(userId,true); expected(row,expectedVersion,"CART_VERSION_MISMATCH"); List<Map<String,Object>> all=items(row);
            if(all.isEmpty()) throw ApiException.conflict("CART_EMPTY");
            return Map.of("cartId",row.id(),"userId",userId,"cartVersion",row.version(),"items",all,"capturedAt",Instant.now().toString());
        });
    }
    JsonNode cleanupBody(JsonNode body) {
        Checks.fields(body,"orderId","items"); String order=Checks.uuid(Checks.string(body,"orderId",36,36)); JsonNode input=body.get("items");
        if(input==null || !input.isArray() || input.size()<1 || input.size()>100) throw ApiException.invalid();
        Map<String,Map<String,Object>> sorted=new TreeMap<>();
        for(JsonNode entry:input) {
            Checks.fields(entry,"productId","quantity","itemRevision"); String product=Checks.uuid(Checks.string(entry,"productId",36,36)); int amount=quantity(entry); JsonNode revision=entry.get("itemRevision");
            if(revision==null || !revision.isIntegralNumber() || !revision.canConvertToLong() || revision.longValue()<1 || revision.longValue()>MAX_VERSION || sorted.containsKey(product)) throw ApiException.invalid();
            sorted.put(product,Map.of("productId",product,"quantity",amount,"itemRevision",revision.longValue()));
        }
        return mapper.valueToTree(Map.of("orderId",order,"items",new ArrayList<>(sorted.values())));
    }
    Map<String,Object> cleanupResult(String order,Map<String,Object> record) {
        try { return Map.of("orderId",order,"removedProductIds",mapper.readTree(record.get("removed_json").toString()),"skippedProductIds",mapper.readTree(record.get("skipped_json").toString()),"cartVersion",((Number)record.get("resulting_cart_version")).longValue()); }
        catch(java.io.IOException ex) { throw new IllegalStateException("Invalid stored cleanup result",ex); }
    }
    @PostMapping("/internal/carts/{userId}/checkout-cleanup") ResponseEntity<?> cleanup(@PathVariable String userId,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key) {
        Checks.userId(userId); JsonNode normalized=cleanupBody(body); String order=normalized.path("orderId").textValue(),action="POST:/internal/carts/"+userId+"/checkout-cleanup";
        return commands.execute("order",action,key,normalized,()->{
            String hash=Fingerprint.hash(userId,"checkout-cleanup",normalized);
            // An uncompleted marker is only visible inside this transaction; INSERT serializes an absent order fence.
            db.update("INSERT INTO checkout_cleanups (order_id,user_id,request_hash,removed_json,skipped_json,resulting_cart_version,created_at) VALUES (?,?,?,'[]','[]',NULL,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE order_id=order_id",order,userId,hash);
            Map<String,Object> record=db.queryForMap("SELECT * FROM checkout_cleanups WHERE order_id=? FOR UPDATE",order);
            if(!hash.equals(record.get("request_hash"))) throw ApiException.conflict("IDEMPOTENCY_CONFLICT");
            if(record.get("resulting_cart_version")!=null) return ResponseEntity.ok(cleanupResult(order,record));
            CartRow row=cart(userId,true); List<Map<String,Object>> all=items(row); List<String> removed=new ArrayList<>(),skipped=new ArrayList<>();
            for(JsonNode entry:normalized.path("items")) {
                String product=entry.path("productId").textValue(); Map<String,Object> current=item(all,product);
                if(current!=null && ((Number)current.get("quantity")).intValue()==entry.path("quantity").intValue() && ((Number)current.get("itemRevision")).longValue()==entry.path("itemRevision").longValue()) {
                    db.update("DELETE FROM cart_items WHERE cart_id=? AND product_id=?",row.id(),product); removed.add(product);
                } else skipped.add(product);
            }
            long version=row==null?0:row.version(); if(!removed.isEmpty()) version=advance(row);
            db.update("UPDATE checkout_cleanups SET removed_json=?,skipped_json=?,resulting_cart_version=? WHERE order_id=?",mapper.valueToTree(removed).toString(),mapper.valueToTree(skipped).toString(),version,order);
            return ResponseEntity.ok(Map.of("orderId",order,"removedProductIds",removed,"skippedProductIds",skipped,"cartVersion",version));
        });
    }
}
