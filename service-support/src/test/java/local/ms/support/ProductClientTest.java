package local.ms.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.*;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.MockHttpServletRequest;
import static org.junit.jupiter.api.Assertions.*;

/** Uses real loopback HTTP, including a response whose headers precede a stalled body. */
class ProductClientTest {
    private static final String PRODUCT="11111111-1111-4111-8111-111111111111";
    private static final String OTHER="22222222-2222-4222-8222-222222222222";
    private static final String TOKEN="local-test-service-token-at-least-32-characters";
    private static final ObjectMapper MAPPER=new ObjectMapper();
    private final AtomicInteger requests=new AtomicInteger();
    private final AtomicInteger status=new AtomicInteger(200);
    private final AtomicInteger firstFailures=new AtomicInteger();
    private final AtomicReference<String> response=new AtomicReference<>(success(PRODUCT,"ON_SALE"));
    private final AtomicReference<String> requestBody=new AtomicReference<>();
    private final AtomicReference<String> serviceToken=new AtomicReference<>();
    private final AtomicReference<String> traceparent=new AtomicReference<>();
    private final AtomicReference<String> requestId=new AtomicReference<>();
    private final AtomicLong delayBodyMillis=new AtomicLong();
    private HttpServer server;
    private ExecutorService executor;
    private ProductClient client;

    private static String success(String id,String state) {
        return "{\"products\":[{\"id\":\""+id+"\",\"name\":\"Local test product\",\"unitPrice\":\"39.90\",\"currency\":\"CNY\",\"status\":\""+state+"\",\"version\":0}]}";
    }
    @BeforeEach void start() throws IOException {
        server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        executor=Executors.newCachedThreadPool(); server.setExecutor(executor);
        server.createContext("/internal/products/batch-validate",exchange->{
            try(exchange) {
                int attempt=requests.incrementAndGet();
                requestBody.set(new String(exchange.getRequestBody().readAllBytes(),StandardCharsets.UTF_8));
                serviceToken.set(exchange.getRequestHeaders().getFirst("X-Service-Token"));
                traceparent.set(exchange.getRequestHeaders().getFirst("traceparent"));
                requestId.set(exchange.getRequestHeaders().getFirst("X-Request-Id"));
                byte[] body=response.get().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type","application/json");
                int actualStatus=attempt<=firstFailures.get()?503:status.get();
                exchange.sendResponseHeaders(actualStatus,body.length==0?-1:body.length);
                if(body.length>0) {
                    // Deliver headers and an initial body byte immediately, proving
                    // the deadline must remain active throughout body consumption.
                    exchange.getResponseBody().write(body,0,1); exchange.getResponseBody().flush();
                    if(actualStatus==200 && delayBodyMillis.get()>0) Thread.sleep(delayBodyMillis.get());
                    exchange.getResponseBody().write(body,1,body.length-1);
                }
            } catch(InterruptedException e) { Thread.currentThread().interrupt(); }
            catch(IOException ignored) { /* Expected when the timed-out client cancels. */ }
        });
        server.start();
        client=new ProductClient(new MockEnvironment()
            .withProperty("app.product.base-url","http://127.0.0.1:"+server.getAddress().getPort())
            .withProperty("app.product.service-token",TOKEN),MAPPER);
    }
    @AfterEach void stop() throws InterruptedException {
        if(server!=null) server.stop(0);
        if(executor!=null) { executor.shutdownNow(); assertTrue(executor.awaitTermination(5,TimeUnit.SECONDS)); }
    }
    @Test void sendsRealBatchRequestServiceCredentialAndTraceContext() throws Exception {
        MockHttpServletRequest incoming=new MockHttpServletRequest();
        String trace="00-0123456789abcdef0123456789abcdef-0123456789abcdef-01";
        incoming.addHeader("traceparent",trace); incoming.setAttribute("requestId","local-request-id");
        client.validate(List.of(PRODUCT),true,incoming);
        assertEquals(1,requests.get()); assertEquals(TOKEN,serviceToken.get());
        assertEquals(trace,traceparent.get()); assertEquals("local-request-id",requestId.get());
        assertEquals(MAPPER.readTree("{\"productIds\":[\""+PRODUCT+"\"],\"requireOnSale\":true}"),MAPPER.readTree(requestBody.get()));
    }
    @Test void acceptsExistingOffSaleProductForInventoryExistenceCheck() {
        response.set(success(PRODUCT,"OFF_SALE"));
        assertDoesNotThrow(()->client.validate(List.of(PRODUCT),false,null));
    }
    @Test void boundsWholeBodyEvenWhenHeadersArriveImmediately() {
        delayBodyMillis.set(4_000);
        long started=System.nanoTime();
        ApiException failure=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        Duration elapsed=Duration.ofNanos(System.nanoTime()-started);
        assertEquals(504,failure.status); assertEquals("DEPENDENCY_TIMEOUT",failure.code);
        assertTrue(elapsed.compareTo(Duration.ofSeconds(3))<0,"Headers must not cancel the complete-body deadline: "+elapsed);
        assertEquals(1,requests.get());
    }
    @Test void rejectsEmptyMalformedAndInvalidSuccessDocumentsAsDependencyFailures() {
        for(String invalid:List.of("","not-json","null","[]","{}","{\"products\":null}",success(OTHER,"ON_SALE"),success(PRODUCT,"OFF_SALE"))) {
            response.set(invalid);
            ApiException failure=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null),"Unexpected response: "+invalid);
            assertEquals(503,failure.status); assertEquals("DEPENDENCY_UNAVAILABLE",failure.code);
        }
    }
    @Test void retryKeepsOriginalTotalDeadlineIncludingBackoffAndResponseBody() {
        firstFailures.set(1); delayBodyMillis.set(4_000);
        long started=System.nanoTime();
        ApiException failure=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        Duration elapsed=Duration.ofNanos(System.nanoTime()-started);
        assertEquals(504,failure.status); assertEquals("DEPENDENCY_TIMEOUT",failure.code); assertEquals(2,requests.get());
        assertTrue(elapsed.compareTo(Duration.ofSeconds(3))<0,"Retry must share the initial two-second budget: "+elapsed);
    }
    @Test void mapsProductMissingAndOffSaleToBusinessRejectionWithoutRetries() {
        status.set(404);
        ApiException missing=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        assertEquals(404,missing.status); assertEquals("RESOURCE_NOT_FOUND",missing.code); assertEquals(1,requests.get());
        status.set(409);
        ApiException offSale=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        assertEquals(409,offSale.status); assertEquals("PRODUCT_NOT_PURCHASABLE",offSale.code); assertEquals(2,requests.get());
    }
    @Test void retriesServerFailureOnceWithinTheSameBudgetAndHidesRemoteAuthenticationFailure() {
        status.set(503);
        ApiException unavailable=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        assertEquals(503,unavailable.status); assertEquals("DEPENDENCY_UNAVAILABLE",unavailable.code); assertEquals(2,requests.get());
        status.set(401);
        ApiException badCredential=assertThrows(ApiException.class,()->client.validate(List.of(PRODUCT),true,null));
        assertEquals(503,badCredential.status); assertEquals("DEPENDENCY_UNAVAILABLE",badCredential.code); assertEquals(3,requests.get());
    }
}
