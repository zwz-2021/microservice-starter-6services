package local.ms.order;

import com.fasterxml.jackson.databind.*;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import local.ms.support.ApiException;
import org.junit.jupiter.api.*;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import static org.junit.jupiter.api.Assertions.*;

/** Real loopback protocol/deadline checks; the fixture is not a business-service acceptance run. */
class OrderHttpTest {
    final ObjectMapper mapper=new ObjectMapper();
    HttpServer server; ExecutorService workers; OrderHttp http;
    AtomicInteger requests=new AtomicInteger(),failureCount=new AtomicInteger(),status=new AtomicInteger(200);
    AtomicLong delay=new AtomicLong(); AtomicBoolean delayHeaders=new AtomicBoolean();
    AtomicReference<String> seenKey=new AtomicReference<>(),seenToken=new AtomicReference<>(),seenTrace=new AtomicReference<>(),seenBody=new AtomicReference<>();
    @BeforeEach void start() throws Exception {
        server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0); workers=Executors.newCachedThreadPool(); server.setExecutor(workers);
        server.createContext("/",exchange->{
            try(exchange) {
                int count=requests.incrementAndGet(); seenKey.set(exchange.getRequestHeaders().getFirst("Idempotency-Key")); seenToken.set(exchange.getRequestHeaders().getFirst("X-Service-Token")); seenTrace.set(exchange.getRequestHeaders().getFirst("traceparent")); seenBody.set(new String(exchange.getRequestBody().readAllBytes(),StandardCharsets.UTF_8));
                if(delayHeaders.get()) Thread.sleep(delay.get());
                byte[] response="{\"status\":\"SUCCESS\"}".getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(count<=failureCount.get()?503:status.get(),response.length);
                exchange.getResponseBody().write(response,0,1); exchange.getResponseBody().flush();
                if(!delayHeaders.get()) Thread.sleep(delay.get());
                exchange.getResponseBody().write(response,1,response.length-1);
            } catch(InterruptedException e) { Thread.currentThread().interrupt(); } catch(java.io.IOException ignored) { }
        }); server.start();
        var env=new MockEnvironment().withProperty("app.order.service-token","x".repeat(40));
        for(String service:List.of("user","product","inventory","cart","payment")) env.withProperty("app.order."+service+"-base-url","http://127.0.0.1:"+server.getAddress().getPort());
        http=new OrderHttp(env,mapper);
    }
    @AfterEach void stop() throws Exception { server.stop(0); workers.shutdownNow(); assertTrue(workers.awaitTermination(5,TimeUnit.SECONDS)); }
    long deadline() { return System.nanoTime()+Duration.ofSeconds(8).toNanos(); }
    @Test void writeCarriesFixedKeyAndTraceAndNeverRetriesUnknownWrite() {
        String trace="00-12345678901234567890123456789012-1234567890123456-01";
        failureCount.set(1); JsonNode body=mapper.valueToTree(Map.of("orderId","some-order","amount","12.50","currency","CNY"));
        ApiException failure=assertThrows(ApiException.class,()->http.call("payment","POST","/internal/payments",body,"pay:some-order",deadline(),new OrderHttp.Correlation("request-one",trace)));
        assertEquals(503,failure.status); assertEquals(1,requests.get()); assertEquals("pay:some-order",seenKey.get()); assertEquals("x".repeat(40),seenToken.get()); assertEquals(trace,seenTrace.get()); assertEquals(body.toString(),seenBody.get());
    }
    @Test void readRetriesOnceWithBackoffWithinOneTwoSecondBudget() {
        failureCount.set(1); long started=System.nanoTime();
        assertEquals("SUCCESS",http.call("product","POST","/batch",mapper.createObjectNode(),null,deadline(),null).path("status").asText());
        assertEquals(2,requests.get()); assertTrue(Duration.ofNanos(System.nanoTime()-started).toMillis()>=100);
    }
    @Test void stalledBodyTimesOutEvenAfterImmediateHeadersAndNoReadBudgetReset() {
        delay.set(4000); long started=System.nanoTime();
        ApiException failure=assertThrows(ApiException.class,()->http.call("payment","GET","/status",null,null,deadline(),null));
        assertEquals(504,failure.status); assertEquals("DEPENDENCY_TIMEOUT",failure.code); assertTrue(Duration.ofNanos(System.nanoTime()-started).toMillis()<2900); assertEquals(1,requests.get());
    }
    @Test void jdkHeaderTimeoutAndParentDeadlineBothRemainTimeoutErrors() {
        delayHeaders.set(true); delay.set(4000);
        ApiException failure=assertThrows(ApiException.class,()->http.call("payment","POST","/pay",mapper.createObjectNode(),"pay:key",System.nanoTime()+Duration.ofMillis(150).toNanos(),null));
        assertEquals(504,failure.status); assertEquals("DEPENDENCY_TIMEOUT",failure.code);
    }
    @Test void localTransactionsRejectRemoteHttpBeforeAnyRequest() {
        TransactionSynchronizationManager.setActualTransactionActive(true);
        try { assertThrows(IllegalStateException.class,()->http.call("payment","GET","/status",null,null,deadline(),null)); assertEquals(0,requests.get()); }
        finally { TransactionSynchronizationManager.setActualTransactionActive(false); }
    }
}
