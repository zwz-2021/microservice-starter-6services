package local.ms.product;

import com.fasterxml.jackson.databind.*;
import java.sql.*;
import java.time.*;
import java.util.*;
import local.ms.support.*;
import org.springframework.http.*;
import org.springframework.jdbc.core.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.*;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@RestController
public class Products {
    private final JdbcTemplate db;
    private final ProductCommands commands;
    private final TransactionTemplate reads;
    public Products(JdbcTemplate db,ProductCommands commands,PlatformTransactionManager tx) {
        this.db=db; this.commands=commands; reads=new TransactionTemplate(tx); reads.setReadOnly(true); reads.setTimeout(2);
        reads.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
    }
    static Map<String,Object> dto(ResultSet rs) throws SQLException {
        Map<String,Object> p=new LinkedHashMap<>();
        for (String key : List.of("id","name","description","currency","status")) p.put(key,rs.getString(key));
        p.put("unitPrice",rs.getBigDecimal("unit_price").toPlainString()); p.put("version",rs.getLong("version"));
        p.put("createdAt",rs.getObject("created_at",LocalDateTime.class).toInstant(ZoneOffset.UTC).toString());
        p.put("updatedAt",rs.getObject("updated_at",LocalDateTime.class).toInstant(ZoneOffset.UTC).toString());
        return p;
    }
    Map<String,Object> get(String id) {
        return db.query("SELECT * FROM products WHERE id=?",(rs,n)->dto(rs),id).stream().findFirst().orElseThrow(ApiException::missing);
    }
    @GetMapping("/api/products/{id}") Map<String,Object> detail(@PathVariable String id) { return get(Checks.uuid(id)); }
    @GetMapping("/api/products") Map<String,Object> list(@RequestParam(defaultValue="0") int page,@RequestParam(defaultValue="20") int size,@RequestParam(defaultValue="") String q) {
        if (page<0 || size<1 || size>100 || q.codePointCount(0,q.length())>120) throw ApiException.invalid();
        return reads.execute(tx -> {
            String pattern="%"+q.toLowerCase(Locale.ROOT).replace("!","!!").replace("%","!%").replace("_","!_")+"%";
            String where=" FROM products WHERE status='ON_SALE' AND LOWER(name) LIKE ? ESCAPE '!'";
            List<Map<String,Object>> items=db.query(
                    "SELECT *"+where+" ORDER BY id ASC LIMIT ? OFFSET ?",(rs,n)->dto(rs),pattern,size,(long)page*size);
            Long count=db.queryForObject("SELECT COUNT(*)"+where,Long.class,pattern);
            return Map.of("items",items,"page",page,"size",size,"totalElements",count);
        });
    }
    @PostMapping("/api/admin/products") ResponseEntity<?> create(@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt) {
        Checks.fields(body,"name","description","unitPrice","currency","status");
        String name=Checks.string(body,"name",1,120),description=Checks.string(body,"description",0,2000),price=Checks.money(body),currency=Checks.choice(body,"currency","CNY"),status=Checks.choice(body,"status","DRAFT","ON_SALE","OFF_SALE");
        if (name.isBlank()) throw ApiException.invalid();
        return commands.execute(jwt.getSubject(),"POST:/api/admin/products",key,body,()->{
            String id=UUID.randomUUID().toString();
            db.update("INSERT INTO products (id,name,description,unit_price,currency,status,version,created_at,updated_at) VALUES (?,?,?,?,?,?,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",id,name,description,price,currency,status);
            return ResponseEntity.status(201).body(get(id));
        });
    }
    @PatchMapping("/api/admin/products/{id}") ResponseEntity<?> patch(@PathVariable String id,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt) {
        Checks.uuid(id); Checks.fields(body,"expectedVersion","name","description","unitPrice","status"); long version=Checks.version(body);
        if (body.size()<2) throw ApiException.invalid();
        Map<String,Object> updates=new LinkedHashMap<>();
        if (body.has("name")) { String name=Checks.string(body,"name",1,120); if(name.isBlank()) throw ApiException.invalid(); updates.put("name",name); }
        if (body.has("description")) updates.put("description",Checks.string(body,"description",0,2000));
        if (body.has("unitPrice")) updates.put("unit_price",Checks.money(body));
        if (body.has("status")) updates.put("status",Checks.choice(body,"status","DRAFT","ON_SALE","OFF_SALE"));
        return commands.execute(jwt.getSubject(),"PATCH:/api/admin/products/"+id,key,body,()->{
            get(id);
            List<Object> args=new ArrayList<>(updates.values()); args.add(id); args.add(version);
            String columns=String.join(",",updates.keySet().stream().map(k->k+"=?").toList());
            if(db.update("UPDATE products SET "+columns+",version=version+1,updated_at=UTC_TIMESTAMP(6) WHERE id=? AND version=?",args.toArray())!=1) throw ApiException.conflict("VERSION_CONFLICT");
            return ResponseEntity.ok(get(id));
        });
    }
    @PostMapping("/internal/products/batch-validate") Map<String,Object> batch(@RequestBody JsonNode body) {
        Checks.fields(body,"productIds","requireOnSale");
        JsonNode ids=body.get("productIds"),flag=body.get("requireOnSale");
        if(ids==null || !ids.isArray() || ids.size()<1 || ids.size()>100 || flag==null || !flag.isBoolean()) throw ApiException.invalid();
        Set<String> unique=new TreeSet<>();
        for(JsonNode id:ids) { if(!id.isTextual() || !unique.add(Checks.uuid(id.textValue()))) throw ApiException.invalid(); }
        return reads.execute(tx -> {
            String markers=String.join(",",Collections.nCopies(unique.size(),"?"));
            List<Map<String,Object>> products=db.query("SELECT * FROM products WHERE id IN ("+markers+") ORDER BY id",(rs,n)->dto(rs),unique.toArray());
            if(products.size()!=unique.size()) throw ApiException.missing();
            if(flag.booleanValue() && products.stream().anyMatch(p->!p.get("status").equals("ON_SALE"))) throw ApiException.conflict("PRODUCT_NOT_PURCHASABLE");
            List<Map<String,Object>> summaries=new ArrayList<>();
            for(Map<String,Object> p:products) { Map<String,Object> summary=new LinkedHashMap<>(p); summary.remove("description"); summary.remove("createdAt"); summary.remove("updatedAt"); summaries.add(summary); }
            return Map.of("products",summaries);
        });
    }
}
