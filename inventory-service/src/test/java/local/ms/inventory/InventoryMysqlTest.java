package local.ms.inventory;

import com.fasterxml.jackson.databind.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;

/** Runs against an already migrated, real MySQL schema. Adds isolated UUID fixtures; never resets data. */
@EnabledIfEnvironmentVariable(named="INVENTORY_IT_DB_URL",matches=".+")
class InventoryMysqlTest {
    JdbcTemplate db; Inventory inventory; ObjectMapper mapper=new ObjectMapper();
    @BeforeEach void setup() {
        var source=new DriverManagerDataSource(System.getenv("INVENTORY_IT_DB_URL"),System.getenv("INVENTORY_IT_DB_USER"),System.getenv("INVENTORY_IT_DB_PASSWORD")) {
            @Override public java.sql.Connection getConnection() throws java.sql.SQLException {
                var connection=super.getConnection();
                connection.setTransactionIsolation(java.sql.Connection.TRANSACTION_READ_COMMITTED);
                try(var statement=connection.createStatement()) { statement.execute("SET SESSION time_zone='+00:00', innodb_lock_wait_timeout=1"); }
                return connection;
            }
        };
        db=new JdbcTemplate(source); var manager=new DataSourceTransactionManager(source);
        inventory=new Inventory(db,new InventoryCommands(db,mapper,manager),mock(ProductClient.class),mapper,manager);
    }
    String stock(int quantity) {
        String id=UUID.randomUUID().toString();
        db.update("INSERT INTO stocks (product_id,available_qty,reserved_qty,sold_qty,version,created_at,updated_at) VALUES (?,?,0,0,0,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",id,quantity);
        db.update("INSERT INTO stock_adjustments (id,product_id,actor_id,kind,request_key,request_hash,delta,reason,created_at) VALUES (?,?,?,'INITIAL',?,'0000000000000000000000000000000000000000000000000000000000000000',?,'MySQL test fixture',UTC_TIMESTAMP(6))",UUID.randomUUID().toString(),id,UUID.randomUUID().toString(),UUID.randomUUID().toString(),quantity);
        return id;
    }
    JsonNode body(String order,List<Map<String,Object>> entries) {
        return mapper.valueToTree(Map.of("orderId",order,"items",entries,"expiresAt",Instant.now().plusSeconds(300).truncatedTo(java.time.temporal.ChronoUnit.MICROS).toString()));
    }
    JsonNode empty() { return mapper.createObjectNode(); }
    JsonNode reason(String reason) { return mapper.valueToTree(Map.of("reason",reason)); }
    long qty(String product,String column) { return db.queryForObject("SELECT "+column+" FROM stocks WHERE product_id=?",Long.class,product); }
    String status(String order) { return inventory.byOrder(order).get("status").toString(); }
    @Test void administrativeReadReflectsReservedSoldAndVersionWithoutChangingPersistedStock() {
        String product=stock(20),paid=UUID.randomUUID().toString(),pending=UUID.randomUUID().toString();
        inventory.reserve(body(paid,List.of(Map.of("productId",product,"quantity",4))),"reserve:"+paid);
        inventory.confirm(paid,empty(),"confirm:"+paid);
        inventory.reserve(body(pending,List.of(Map.of("productId",product,"quantity",3))),"reserve:"+pending);
        Map<String,Object> before=inventory.stock(product,false),result=inventory.adminStock(product);
        assertEquals(Set.of("productId","availableQty","reservedQty","soldQty","version","updatedAt"),result.keySet());
        assertEquals(product,result.get("productId")); assertEquals(13L,result.get("availableQty"));
        assertEquals(3L,result.get("reservedQty")); assertEquals(4L,result.get("soldQty")); assertEquals(3L,result.get("version"));
        assertEquals(db.queryForObject("SELECT updated_at FROM stocks WHERE product_id=?",LocalDateTime.class,product).toInstant(ZoneOffset.UTC).toString(),result.get("updatedAt"));
        assertEquals(before,result); assertEquals(before,inventory.stock(product,false));
        assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM stock_adjustments WHERE product_id=?",Integer.class,product));
        assertEquals(Set.of("productId","availableQty","updatedAt"),inventory.available(product).keySet());
    }
    @Test void reservationExpiryPersistsExactUtcTimeAndSurvivesJvmTimeZoneChange() {
        TimeZone previous=TimeZone.getDefault();
        try {
            for(String zone:List.of("UTC","Asia/Shanghai","America/Los_Angeles")) {
                TimeZone.setDefault(TimeZone.getTimeZone(zone));
                String product=stock(3),order=UUID.randomUUID().toString();
                Instant expiry=Instant.now().plusSeconds(300).truncatedTo(java.time.temporal.ChronoUnit.MICROS);
                JsonNode input=mapper.valueToTree(Map.of("orderId",order,"items",List.of(Map.of("productId",product,"quantity",1)),"expiresAt",expiry.toString()));
                inventory.reserve(input,"reserve:"+order);
                assertEquals(LocalDateTime.ofInstant(expiry,ZoneOffset.UTC),db.queryForObject("SELECT expires_at FROM reservations WHERE order_id=?",LocalDateTime.class,order),zone+" stored expiry");
                assertEquals(expiry.toString(),inventory.byOrder(order).get("expiresAt"),zone+" response expiry");
                assertEquals(db.queryForObject("SELECT updated_at FROM stocks WHERE product_id=?",LocalDateTime.class,product).toInstant(ZoneOffset.UTC).toString(),inventory.available(product).get("updatedAt"),zone+" stock update time");
                TimeZone.setDefault(TimeZone.getTimeZone("UTC"));
                assertEquals(expiry.toString(),inventory.byOrder(order).get("expiresAt"),zone+" restart in UTC");
                assertEquals(200,inventory.reserve(input,"reserve:"+order).getStatusCode().value());
                inventory.release(order,reason("CANCELLED"),"release:"+order);
            }
        } finally { TimeZone.setDefault(previous); }
    }
    @Test void insufficientBatchRollsBackAllStockAndReservationHeader() {
        String ample=stock(20),shortage=stock(1),order=UUID.randomUUID().toString();
        ApiException error=assertThrows(ApiException.class,()->inventory.reserve(body(order,List.of(Map.of("productId",ample,"quantity",5),Map.of("productId",shortage,"quantity",2))),"reserve:"+order));
        assertEquals("INSUFFICIENT_STOCK",error.code); assertEquals(20,qty(ample,"available_qty")); assertEquals(0,qty(ample,"reserved_qty")); assertEquals(1,qty(shortage,"available_qty"));
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM reservations WHERE order_id=?",Integer.class,order));
    }
    @Test void competingReservationsNeverOversellAndRemainConserved() throws Exception {
        String product=stock(7); int count=12;
        var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(count); List<Future<String>> attempts=new ArrayList<>();
        try {
            for(int i=0;i<count;i++) attempts.add(pool.submit(()->{
                String order=UUID.randomUUID().toString(); start.await();
                try { inventory.reserve(body(order,List.of(Map.of("productId",product,"quantity",1))),"reserve:"+order); return "RESERVED"; }
                catch(ApiException e) { return e.code; }
            }));
            start.countDown(); List<String> outcomes=new ArrayList<>();
            for(var attempt:attempts) outcomes.add(attempt.get(20,TimeUnit.SECONDS));
            assertEquals(7,outcomes.stream().filter("RESERVED"::equals).count()); assertEquals(5,outcomes.stream().filter("INSUFFICIENT_STOCK"::equals).count());
            assertEquals(0,qty(product,"available_qty")); assertEquals(7,qty(product,"reserved_qty")); assertEquals(0,qty(product,"sold_qty"));
        } finally { pool.shutdownNow(); }
    }
    @Test void confirmAndReleaseAreIdempotentAndTerminalStatesCannotReverse() {
        String product=stock(20),paid=UUID.randomUUID().toString(),cancelled=UUID.randomUUID().toString();
        JsonNode paidBody=body(paid,List.of(Map.of("productId",product,"quantity",4)));
        inventory.reserve(paidBody,"reserve:"+paid); inventory.confirm(paid,empty(),"confirm:"+paid); inventory.confirm(paid,empty(),"confirm:"+paid); inventory.confirm(paid,empty(),"another-confirm");
        assertEquals("CONFIRMED",status(paid)); assertEquals("CONFIRMED",((Map<?,?>)inventory.reserve(paidBody,"reserve:"+paid).getBody()).get("status"));
        assertEquals("STATE_CONFLICT",assertThrows(ApiException.class,()->inventory.release(paid,reason("CANCELLED"),"release:"+paid)).code);
        inventory.reserve(body(cancelled,List.of(Map.of("productId",product,"quantity",5))),"reserve:"+cancelled);
        inventory.release(cancelled,reason("CANCELLED"),"release:"+cancelled); inventory.release(cancelled,reason("CANCELLED"),"release:"+cancelled); inventory.release(cancelled,reason("EXPIRED"),"different-release");
        assertEquals("RELEASED",status(cancelled)); assertEquals("CANCELLED",inventory.byOrder(cancelled).get("terminalReason"));
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->inventory.release(cancelled,reason("EXPIRED"),"release:"+cancelled)).code);
        assertEquals("STATE_CONFLICT",assertThrows(ApiException.class,()->inventory.confirm(cancelled,empty(),"confirm:"+cancelled)).code);
        assertEquals(16,qty(product,"available_qty")); assertEquals(0,qty(product,"reserved_qty")); assertEquals(4,qty(product,"sold_qty"));
    }
    @Test void releaseFenceRejectsLateReserveAndExpiryNeverAutomaticallyReturnsStock() {
        String product=stock(10),late=UUID.randomUUID().toString(),expired=UUID.randomUUID().toString();
        inventory.release(late,reason("CREATE_FAILED"),"release:"+late);
        assertEquals("STATE_CONFLICT",assertThrows(ApiException.class,()->inventory.reserve(body(late,List.of(Map.of("productId",product,"quantity",3))),"reserve:"+late)).code);
        assertTrue(((List<?>)inventory.byOrder(late).get("items")).isEmpty()); assertNull(inventory.byOrder(late).get("expiresAt"));
        inventory.reserve(body(expired,List.of(Map.of("productId",product,"quantity",3))),"reserve:"+expired);
        db.update("UPDATE reservations SET expires_at='2000-01-01 00:00:00' WHERE order_id=?",expired);
        assertEquals("RESERVED",status(expired)); assertEquals(7,qty(product,"available_qty")); assertEquals(3,qty(product,"reserved_qty"));
        // Payment success may be discovered after expiry; confirming remains valid.
        inventory.confirm(expired,empty(),"confirm:"+expired); assertEquals("CONFIRMED",status(expired));
        assertEquals(3,qty(product,"sold_qty"));
    }
    @Test void orderFingerprintRejectsChangedItemsAndConcurrentSameOrderOnlyMovesOnce() throws Exception {
        String product=stock(10),order=UUID.randomUUID().toString();
        JsonNode input=body(order,List.of(Map.of("productId",product,"quantity",2)));
        var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(4); List<Future<Integer>> attempts=new ArrayList<>();
        try {
            for(int i=0;i<4;i++) attempts.add(pool.submit(()->{ start.await(); return inventory.reserve(input,"reserve:"+order).getStatusCode().value(); }));
            start.countDown(); List<Integer> statuses=new ArrayList<>(); for(var attempt:attempts) statuses.add(attempt.get(20,TimeUnit.SECONDS));
            assertEquals(1,statuses.stream().filter(code->code==201).count()); assertEquals(3,statuses.stream().filter(code->code==200).count());
        } finally { pool.shutdownNow(); }
        assertEquals(8,qty(product,"available_qty")); assertEquals(2,qty(product,"reserved_qty"));
        JsonNode changed=input.deepCopy(); ((com.fasterxml.jackson.databind.node.ObjectNode)changed.path("items").get(0)).put("quantity",3);
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->inventory.reserve(changed,"different-key")).code);
    }
    @Test void confirmReleaseRaceChoosesOneTerminalStateAndPreservesQuantities() throws Exception {
        String product=stock(10),order=UUID.randomUUID().toString();
        inventory.reserve(body(order,List.of(Map.of("productId",product,"quantity",3))),"reserve:"+order);
        var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(2);
        try {
            Future<String> confirming=pool.submit(()->{
                start.await();
                try { inventory.confirm(order,empty(),"confirm:"+order); return "CONFIRMED"; }
                catch(ApiException e) { return e.code; }
            });
            Future<String> releasing=pool.submit(()->{
                start.await();
                try { inventory.release(order,reason("CANCELLED"),"release:"+order); return "RELEASED"; }
                catch(ApiException e) { return e.code; }
            });
            start.countDown();
            List<String> outcomes=List.of(confirming.get(20,TimeUnit.SECONDS),releasing.get(20,TimeUnit.SECONDS));
            assertEquals(1,outcomes.stream().filter("STATE_CONFLICT"::equals).count());
            assertEquals(0,qty(product,"reserved_qty"));
            if(status(order).equals("CONFIRMED")) { assertEquals(7,qty(product,"available_qty")); assertEquals(3,qty(product,"sold_qty")); }
            else { assertEquals("RELEASED",status(order)); assertEquals(10,qty(product,"available_qty")); assertEquals(0,qty(product,"sold_qty")); }
        } finally { pool.shutdownNow(); }
    }
}
