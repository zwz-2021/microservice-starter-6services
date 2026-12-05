package local.ms.payment;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.sql.Connection;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.*;
import local.ms.support.ApiException;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.mock.env.MockEnvironment;
import static org.junit.jupiter.api.Assertions.*;

/** Uses isolated UUID fixtures in an already migrated real MySQL schema; never deletes or resets data. */
@EnabledIfEnvironmentVariable(named="PAYMENT_IT_DB_URL",matches=".+")
class PaymentsMysqlTest {
    final ObjectMapper mapper=new ObjectMapper();
    JdbcTemplate db; DataSourceTransactionManager manager; Payments payments;
    @BeforeEach void setup() {
        var source=new DriverManagerDataSource(System.getenv("PAYMENT_IT_DB_URL"),System.getenv("PAYMENT_IT_DB_USER"),System.getenv("PAYMENT_IT_DB_PASSWORD")) {
            @Override public Connection getConnection() throws java.sql.SQLException {
                Connection connection=super.getConnection(); connection.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
                try(var statement=connection.createStatement()) { statement.execute("SET SESSION time_zone='+00:00', innodb_lock_wait_timeout=1"); }
                return connection;
            }
        };
        db=new JdbcTemplate(source); manager=new DataSourceTransactionManager(source); payments=service("SUCCESS",0);
    }
    Payments service(String outcome,int delay) {
        var environment=new MockEnvironment(); environment.setActiveProfiles("test");
        return new Payments(db,new PaymentCommands(db,mapper,manager),new PaymentSimulation(environment,outcome,delay),mapper,manager);
    }
    JsonNode body(String order,String amount) { return mapper.valueToTree(Map.of("orderId",order,"amount",amount,"currency","CNY")); }
    JsonNode reason(String reason) { return mapper.valueToTree(Map.of("reason",reason)); }
    String status(String order) { return payments.byOrder(order).get("status").toString(); }
    JsonNode response(Object body) { return mapper.valueToTree(body); }
    @Test void repeatedPaymentUsesOnePersistentTransactionAndRejectsAmountTampering() {
        String order=UUID.randomUUID().toString(); var first=payments.create(body(order,"13.20"),"pay:"+order);
        assertEquals(201,first.getStatusCode().value()); assertEquals("SUCCESS",response(first.getBody()).path("status").asText());
        String id=response(first.getBody()).path("id").asText();
        assertEquals(200,payments.create(body(order,"13.20"),"pay:"+order).getStatusCode().value());
        assertEquals(id,response(payments.create(body(order,"13.20"),"other:"+order).getBody()).path("id").asText());
        assertEquals("AMOUNT_MISMATCH",assertThrows(ApiException.class,()->payments.create(body(order,"99.99"),"pay:"+order)).code);
        assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM payments WHERE order_id=?",Integer.class,order));
        assertEquals("SUCCESS",payments.byId(id).get("status"));
    }
    @Test void uniqueRequestKeyCannotPayAnotherOrder() {
        String order=UUID.randomUUID().toString(),other=UUID.randomUUID().toString();
        payments.create(body(order,"10.00"),"pay:"+order);
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->payments.create(body(other,"10.00"),"pay:"+order)).code);
        assertEquals("PAYMENT_NOT_FOUND",assertThrows(ApiException.class,()->payments.byOrder(other)).code);
        payments.create(body(other,"10.00"),"pay:"+other);
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->payments.create(body(other,"10.00"),"pay:"+order)).code);
    }
    @Test void closeBeforeCreatePersistsFenceAndItsIdempotentReceipt() throws Exception {
        String order=UUID.randomUUID().toString(); var first=payments.close(order,reason("CANCELLED"),"close:"+order);
        assertEquals("CLOSED",response(first.getBody()).path("status").asText());
        assertTrue(response(first.getBody()).path("amount").isNull()); assertTrue(response(first.getBody()).path("resolveAt").isNull());
        assertEquals(mapper.readTree(mapper.writeValueAsString(first.getBody())),response(payments.close(order,reason("CANCELLED"),"close:"+order).getBody()));
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->payments.close(order,reason("EXPIRED"),"close:"+order)).code);
        assertEquals("PAYMENT_CLOSED",assertThrows(ApiException.class,()->payments.create(body(order,"10.00"),"pay:"+order)).code);
    }
    @Test void restartAndChangedConfigurationNeverResampleSavedPlan() {
        String order=UUID.randomUUID().toString(); Payments delayed=service("FAILED",30);
        var first=delayed.create(body(order,"10.00"),"pay:"+order);
        assertEquals(202,first.getStatusCode().value());
        String resolveAt=response(first.getBody()).path("resolveAt").asText();
        assertTrue(java.time.Duration.between(java.time.Instant.now(),java.time.Instant.parse(resolveAt)).toSeconds()>=28);
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM payments WHERE order_id=? AND resolve_at<=UTC_TIMESTAMP(6)",Integer.class,order));
        Payments restarted=service("SUCCESS",0);
        var repeated=restarted.create(body(order,"10.00"),"pay:"+order);
        assertEquals(202,repeated.getStatusCode().value()); assertEquals(resolveAt,response(repeated.getBody()).path("resolveAt").asText());
        // Move the persisted due time only in this UUID fixture; no sleep or replacement fake result.
        db.update("UPDATE payments SET resolve_at='2000-01-01 00:00:00' WHERE order_id=?",order);
        assertEquals("FAILED",restarted.byOrder(order).get("status"));
        assertEquals("SIMULATED_DECLINED",restarted.byOrder(order).get("failureCode"));
        assertEquals("FAILED",response(restarted.close(order,reason("PAYMENT_FAILED"),"close:"+order).getBody()).path("status").asText());
        assertEquals("FAILED",response(restarted.create(body(order,"10.00"),"another:"+order).getBody()).path("status").asText());
    }
    @Test void closeSettlesAlreadyDueSuccessButClosesUnresolvedPayment() {
        String due=UUID.randomUUID().toString(),pending=UUID.randomUUID().toString(); Payments delayed=service("SUCCESS",30);
        delayed.create(body(due,"10.00"),"pay:"+due);
        db.update("UPDATE payments SET resolve_at='2000-01-01 00:00:00' WHERE order_id=?",due);
        assertEquals("SUCCESS",response(delayed.close(due,reason("CANCELLED"),"close:"+due).getBody()).path("status").asText());
        delayed.create(body(pending,"10.00"),"pay:"+pending);
        assertEquals("CLOSED",response(delayed.close(pending,reason("CANCELLED"),"close:"+pending).getBody()).path("status").asText());
        db.update("UPDATE payments SET resolve_at='2000-01-01 00:00:00' WHERE order_id=?",pending);
        delayed.settleDue(); assertEquals("CLOSED",status(pending));
    }
    @Test void simultaneousDuplicatePaymentsCreateOnlyOneTransaction() throws Exception {
        String order=UUID.randomUUID().toString(); var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(6);
        List<Future<Integer>> futures=new ArrayList<>();
        try {
            for(int i=0;i<6;i++) futures.add(pool.submit(()->{start.await(); return payments.create(body(order,"10.00"),"pay:"+order).getStatusCode().value();}));
            start.countDown(); List<Integer> statuses=new ArrayList<>(); for(var future:futures) statuses.add(future.get(20,TimeUnit.SECONDS));
            assertEquals(1,statuses.stream().filter(s->s==201).count()); assertEquals(5,statuses.stream().filter(s->s==200).count());
            assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM payments WHERE order_id=?",Integer.class,order)); assertEquals("SUCCESS",status(order));
        } finally {pool.shutdownNow();}
    }
    @Test void concurrentCreateCloseAndSettlementChooseOneIrreversibleResult() throws Exception {
        for(int i=0;i<6;i++) {
            String order=UUID.randomUUID().toString(); var start=new CountDownLatch(1); var pool=Executors.newFixedThreadPool(2);
            try {
                Future<String> create=pool.submit(()->{start.await(); try{return response(payments.create(body(order,"10.00"),"pay:"+order).getBody()).path("status").asText();}catch(ApiException e){return e.code;}});
                Future<String> close=pool.submit(()->{start.await(); return response(payments.close(order,reason("CANCELLED"),"close:"+order).getBody()).path("status").asText();});
                start.countDown(); String a=create.get(20,TimeUnit.SECONDS),b=close.get(20,TimeUnit.SECONDS),finalStatus=status(order);
                if(a.equals("PAYMENT_CLOSED")) {assertEquals("CLOSED",b); assertEquals("CLOSED",finalStatus);}
                else {assertEquals("SUCCESS",a); assertEquals("SUCCESS",b); assertEquals("SUCCESS",finalStatus);}
            } finally {pool.shutdownNow();}
        }
    }
}
