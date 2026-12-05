package local.ms.order;

import com.fasterxml.jackson.databind.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import local.ms.support.ApiException;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.*;
import org.springframework.mock.env.MockEnvironment;
import static org.junit.jupiter.api.Assertions.*;

/** Local state-machine tests on real migrated MySQL; scripted dependencies are not six-service evidence. */
@EnabledIfEnvironmentVariable(named="ORDER_IT_DB_URL",matches=".+")
class OrderMysqlTest {
    final ObjectMapper mapper=new ObjectMapper();
    JdbcTemplate db; OrderCoordinator service; ScriptedHttp remote;
    String user=UUID.randomUUID().toString(),product=UUID.randomUUID().toString();
    @BeforeAll static void migrate() {
        Flyway.configure().dataSource(System.getenv("ORDER_IT_DB_URL"),System.getenv("ORDER_MIGRATION_USER"),System.getenv("ORDER_MIGRATION_PASSWORD")).cleanDisabled(true).load().migrate();
    }
    static MockEnvironment env() {
        var env=new MockEnvironment().withProperty("app.order.service-token","t".repeat(40));
        for(String target:List.of("user","product","cart","inventory","payment")) env.withProperty("app.order."+target+"-base-url","http://127.0.0.1:1");
        return env;
    }
    @BeforeEach void setup() { setup(false); }
    void setup(boolean fail) {
        var source=new DriverManagerDataSource(System.getenv("ORDER_IT_DB_URL"),System.getenv("ORDER_IT_DB_USER"),System.getenv("ORDER_IT_DB_PASSWORD")) {
            @Override public java.sql.Connection getConnection() throws java.sql.SQLException {
                var connection=super.getConnection(); connection.setTransactionIsolation(java.sql.Connection.TRANSACTION_READ_COMMITTED);
                try(var statement=connection.createStatement()) { statement.execute("SET SESSION time_zone='+00:00', innodb_lock_wait_timeout=1"); } return connection;
            }
        };
        db=new JdbcTemplate(source); remote=new ScriptedHttp(); var environment=env(); environment.setActiveProfiles("test");
        if(fail) environment.withProperty("app.order.faults.fail-after-reserve-once","true");
        service=new OrderCoordinator(db,mapper,remote,new DataSourceTransactionManager(source),environment);
    }
    long deadline() { return System.nanoTime()+Duration.ofSeconds(8).toNanos(); }
    String create() { String id=service.create(user,UUID.randomUUID().toString(),7,deadline(),null).id(); service.drive(id,deadline(),null); return id; }
    String state(String id) { return service.get(id,user).get("status").toString(); }
    void pay(String id) { service.command(id,user,"PAY","pay-once",deadline(),null); service.drive(id,deadline(),null); }
    void cancel(String id) { service.command(id,user,"CANCEL","cancel-once",deadline(),null); service.drive(id,deadline(),null); }
    @Test void snapshotIsFrozenAndRepeatedPayCannotChangeAmountOrCreateAnotherPayment() {
        String key=UUID.randomUUID().toString(); String id=service.create(user,key,7,deadline(),null).id(); service.drive(id,deadline(),null);
        assertEquals("PENDING_PAYMENT",state(id)); assertEquals("25.00",service.get(id,user).get("totalAmount"));
        remote.price="999.99"; assertEquals(id,service.create(user,key,7,deadline(),null).id());
        pay(id); pay(id); assertEquals("PAID",state(id)); assertEquals(1,remote.paymentCreates); assertEquals("25.00",remote.paymentAmount); assertEquals("pay:"+id,remote.paymentKey);
        assertEquals(7,remote.cleanup.path("items").get(0).path("itemRevision").asInt());
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM coordination_tasks WHERE order_id=? AND status<>'DONE'",Integer.class,id));
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->service.create(user,key,8,deadline(),null)).code);
    }
    @Test void unknownAfterRemoteSuccessKeepsStockUntilQueryConfirmsPayment() {
        String id=create(); remote.timeoutSubmit.set(true); pay(id);
        assertEquals("PAYMENT_RECONCILING",state(id)); assertEquals("UNKNOWN",service.get(id,user).get("paymentStatus")); assertEquals("RESERVED",remote.inventoryState);
        service.drive(id,deadline(),null); assertEquals("PAID",state(id)); assertEquals(1,remote.paymentCreates); assertEquals("CONFIRMED",remote.inventoryState);
    }
    @Test void processingQueryRemainsPendingAndCancellationRetiresOldAction() {
        String id=create(); remote.paymentState="PROCESSING"; pay(id);
        assertEquals("PAYMENT_RECONCILING",state(id));
        assertEquals("PENDING",db.queryForObject("SELECT status FROM coordination_tasks WHERE order_id=? AND action='QUERY_PAYMENT'",String.class,id));
        cancel(id); assertEquals("CANCELLED",state(id)); assertEquals("CLOSED",remote.paymentState); assertEquals("RELEASED",remote.inventoryState);
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM coordination_tasks WHERE order_id=? AND status<>'DONE'",Integer.class,id));
    }
    @Test void reserveSuccessThenSaveFailureCompensatesUsingPersistedIntent() {
        setup(true); String id=create(); assertEquals("COMPENSATING",state(id)); assertEquals("RESERVED",remote.inventoryState);
        assertEquals("UNKNOWN",service.get(id,user).get("reservationStatus"));
        service.drive(id,deadline(),null); assertEquals("CREATE_FAILED",state(id)); assertEquals("RELEASED",remote.inventoryState); assertEquals("ORDER_SAVE_FAILED",service.get(id,user).get("failureCode"));
        assertEquals("CLOSED",remote.paymentState);
    }
    @Test void staleReserveWorkerCannotOverwriteCancellationAndTargetStaysFixed() {
        String id=service.create(user,UUID.randomUUID().toString(),7,deadline(),null).id();
        var build=service.claim(id); service.apply(build,service.execute(build,deadline(),null));
        var reserve=service.claim(id); JsonNode reserved=service.execute(reserve,deadline(),null);
        service.command(id,user,"CANCEL","cancel",deadline(),null); service.apply(reserve,reserved);
        assertEquals("COMPENSATING",state(id)); service.drive(id,deadline(),null); assertEquals("CANCELLED",state(id)); assertEquals("RELEASED",remote.inventoryState);
    }
    @Test void failedPaymentKeepsFirstCompensationTargetAndStockReleaseIsRecoverable() {
        String id=create(); remote.paymentState="FAILED"; remote.releaseFailure=true; pay(id);
        assertEquals("COMPENSATING",state(id)); assertEquals("PAYMENT_FAILED",service.get(id,user).get("compensationTarget"));
        service.command(id,user,"CANCEL","cancel-late",deadline(),null); assertEquals("PAYMENT_FAILED",service.get(id,user).get("compensationTarget"));
        remote.releaseFailure=false; db.update("UPDATE coordination_tasks SET next_attempt_at=UTC_TIMESTAMP(6) WHERE order_id=?",id);
        service.drive(id,deadline(),null); assertEquals("PAYMENT_FAILED",state(id)); assertEquals("RELEASED",remote.inventoryState);
    }
    @Test void creatingTimeoutInstallsCloseAndReleaseFencesAndNeverSubmitsPayment() {
        String id=service.create(user,UUID.randomUUID().toString(),7,deadline(),null).id();
        db.update("UPDATE orders SET creation_deadline='2000-01-01 00:00:00' WHERE id=?",id);
        service.drive(id,deadline(),null); assertEquals("CREATE_FAILED",state(id)); assertEquals("CLOSED",remote.paymentState); assertEquals("RELEASED",remote.inventoryState); assertEquals(0,remote.paymentCreates);
    }
    @Test void successfulPaymentWithConfirmFailureRetainsStockAndNeverChargesAgain() {
        String id=create(); remote.confirmFailure=true; pay(id);
        assertEquals("STOCK_CONFIRMING",state(id)); assertEquals("SUCCESS",service.get(id,user).get("paymentStatus")); assertEquals("RESERVED",remote.inventoryState);
        assertEquals("STATE_CONFLICT",assertThrows(ApiException.class,()->cancel(id)).code);
        remote.confirmFailure=false; db.update("UPDATE coordination_tasks SET next_attempt_at=UTC_TIMESTAMP(6) WHERE order_id=?",id); service.drive(id,deadline(),null);
        assertEquals("PAID",state(id)); assertEquals(1,remote.paymentCreates); assertEquals("CONFIRMED",remote.inventoryState);
    }
    @Test void cartCleanupFailureRemainsDurableAfterPaidWithoutReversingPayment() {
        String id=create(); remote.cleanupFailure=true; pay(id);
        assertEquals("PAID",state(id)); assertEquals("CONFIRMED",remote.inventoryState);
        assertEquals("PENDING",db.queryForObject("SELECT status FROM coordination_tasks WHERE order_id=? AND action='CLEANUP_CART'",String.class,id));
        remote.cleanupFailure=false; db.update("UPDATE coordination_tasks SET next_attempt_at=UTC_TIMESTAMP(6) WHERE order_id=?",id); service.drive(id,deadline(),null);
        assertEquals("PAID",state(id)); assertEquals("DONE",db.queryForObject("SELECT status FROM coordination_tasks WHERE order_id=? AND action='CLEANUP_CART'",String.class,id)); assertEquals(1,remote.paymentCreates);
    }
    @Test void concurrentIdenticalCreateKeysPersistExactlyOneIntent() throws Exception {
        String key=UUID.randomUUID().toString(); var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(4); List<Future<String>> futures=new ArrayList<>();
        try {
            for(int i=0;i<4;i++) futures.add(pool.submit(()->{ start.await(); return service.create(user,key,7,deadline(),null).id(); }));
            start.countDown(); Set<String> ids=new HashSet<>(); for(var future:futures) ids.add(future.get(10,TimeUnit.SECONDS)); assertEquals(1,ids.size());
            assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM orders WHERE user_id=? AND create_key=?",Integer.class,user,key));
        } finally { pool.shutdownNow(); }
    }
    @Test void utcDatetimeRoundTripsRegardlessOfJvmDefaultZone() {
        String id=create(); TimeZone previous=TimeZone.getDefault();
        try { TimeZone.setDefault(TimeZone.getTimeZone("Pacific/Honolulu")); var row=service.find(id,false); assertTrue(Math.abs(Duration.between(Instant.now(),row.created()).toSeconds())<10); assertTrue(row.expires().isAfter(Instant.now().plusSeconds(890))); }
        finally { TimeZone.setDefault(previous); }
    }
    @Test void recoveryBatchPrioritizesUndispatchedOrdersOverAlreadyRetriedHotBatch() {
        List<String> ids=new ArrayList<>();
        try {
            for(int i=0;i<51;i++) {
                String id=service.create(user,UUID.randomUUID().toString(),7,deadline(),null).id(); ids.add(id);
                service.command(id,user,"CANCEL","cancel-batch",deadline(),null);
            }
            String placeholders=String.join(",",Collections.nCopies(ids.size(),"?"));
            db.update("UPDATE coordination_tasks SET next_attempt_at=TIMESTAMPADD(SECOND,-60,UTC_TIMESTAMP(6)) WHERE action='CLOSE_PAYMENT' AND order_id IN ("+placeholders+")",ids.toArray());
            // Execute the production MySQL query, restricting only its input to this
            // fixture before GROUP/LIMIT; existing development orders remain untouched.
            JdbcTemplate scopedDb=new JdbcTemplate(db.getDataSource()) {
                @Override public <T> List<T> queryForList(String sql,Class<T> elementType) {
                    return super.queryForList(sql.replace("GROUP BY due.id","WHERE due.id IN ("+placeholders+") GROUP BY due.id"),elementType,ids.toArray());
                }
            };
            var scoped=new OrderCoordinator(scopedDb,mapper,remote,new DataSourceTransactionManager(db.getDataSource()),env());
            List<String> first=scoped.dueOrders(); assertEquals(50,first.size());
            String undispatched=ids.stream().filter(id->!first.contains(id)).findFirst().orElseThrow();
            // A slow recovery pass can outlast all retry backoffs. The first fifty
            // are still due, but their rescheduled time is newer than the untouched one.
            for(String id:first) db.update("UPDATE coordination_tasks SET next_attempt_at=TIMESTAMPADD(SECOND,-1,UTC_TIMESTAMP(6)) WHERE order_id=? AND action='CLOSE_PAYMENT'",id);
            List<String> second=scoped.dueOrders(); assertEquals(50,second.size());
            assertEquals(undispatched,second.getFirst());
            assertFalse(first.equals(second));
        } finally {
            // Complete only this fixture through the scripted close/release path;
            // retain audit rows without leaving artificial retries in the local DB.
            for(String id:ids) {
                db.update("UPDATE coordination_tasks SET next_attempt_at=UTC_TIMESTAMP(6) WHERE order_id=?",id);
                service.drive(id,deadline(),null);
            }
        }
    }
    class ScriptedHttp extends OrderHttp {
        String price="12.50",inventoryState="UNKNOWN",paymentState="SUCCESS",paymentAmount,paymentKey; int paymentCreates; boolean releaseFailure,confirmFailure,cleanupFailure;
        final AtomicBoolean timeoutSubmit=new AtomicBoolean(); JsonNode cleanup,reserveBody; String paymentId=UUID.randomUUID().toString(),reservationId=UUID.randomUUID().toString();
        ScriptedHttp() { super(env(),mapper); }
        @Override public void active(String user,long deadline,Correlation correlation) { }
        @Override public JsonNode call(String name,String method,String path,JsonNode body,String key,long deadline,Correlation correlation) {
            assertFalse(org.springframework.transaction.support.TransactionSynchronizationManager.isActualTransactionActive());
            if(name.equals("cart") && method.equals("GET")) return mapper.valueToTree(Map.of("userId",user,"cartVersion",7,"items",List.of(Map.of("productId",product,"quantity",2,"itemRevision",7))));
            if(name.equals("product")) return mapper.valueToTree(Map.of("products",List.of(Map.of("id",product,"name","Snapshot product","version",3,"unitPrice",price,"currency","CNY","status","ON_SALE"))));
            if(name.equals("cart")) { if(cleanupFailure) throw OrderHttp.timeout(); cleanup=body; return mapper.valueToTree(Map.of("orderId",body.path("orderId").asText())); }
            String order=path.contains("by-order/")?path.substring(path.indexOf("by-order/")+9).split("/")[0]:body.path("orderId").asText();
            if(name.equals("inventory")) {
                if(path.endsWith("/reservations")) { reserveBody=body; inventoryState="RESERVED"; }
                else if(path.endsWith("/confirm")) { if(confirmFailure) throw OrderHttp.timeout(); inventoryState="CONFIRMED"; }
                else if(path.endsWith("/release")) { if(releaseFailure) throw OrderHttp.timeout(); inventoryState=body.path("reason").asText().equals("EXPIRED")?"EXPIRED":"RELEASED"; }
                return mapper.valueToTree(Map.of("id",reservationId,"orderId",order,"status",inventoryState,"items",reserveBody==null?List.of():reserveBody.path("items")));
            }
            if(name.equals("payment")) {
                if(path.equals("/internal/payments")) { paymentCreates++; paymentAmount=body.path("amount").asText(); paymentKey=key; if(timeoutSubmit.compareAndSet(true,false)) throw OrderHttp.timeout(); }
                else if(path.endsWith("/close") && !paymentState.equals("SUCCESS") || path.endsWith("/close") && paymentAmount==null) paymentState="CLOSED";
                var result=mapper.createObjectNode().put("id",paymentId).put("orderId",order).put("status",paymentState);
                if(paymentAmount!=null) result.put("amount",paymentAmount).put("currency","CNY"); else result.putNull("amount").putNull("currency");
                return result;
            }
            throw new IllegalStateException("Unexpected dependency");
        }
    }
}
