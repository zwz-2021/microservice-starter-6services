package local.ms.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

/** Read-only Product protocol client; contains no business entities or database access. */
@Component
@ConditionalOnProperty(name="app.product.base-url")
public class ProductClient {
    private final HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofMillis(500)).followRedirects(HttpClient.Redirect.NEVER).build();
    private final URI endpoint;
    private final String token;
    private final ObjectMapper mapper;
    public ProductClient(Environment env,ObjectMapper mapper) {
        endpoint=URI.create(env.getRequiredProperty("app.product.base-url").replaceAll("/+$","")+"/internal/products/batch-validate");
        token=env.getProperty("app.product.service-token",""); this.mapper=mapper;
    }
    public void validate(List<String> ids,boolean requireOnSale,HttpServletRequest incoming) {
        if(token.length()<32) throw unavailable();
        long deadline=System.nanoTime()+Duration.ofSeconds(2).toNanos();
        try {
            String json=mapper.writeValueAsString(Map.of("productIds",ids,"requireOnSale",requireOnSale));
            for(int attempt=0;attempt<2;attempt++) {
                long remaining=deadline-System.nanoTime();
                if(remaining<=0) throw timeout();
                var builder=HttpRequest.newBuilder(endpoint).timeout(Duration.ofNanos(remaining))
                    .header("Content-Type","application/json").header("X-Service-Token",token)
                    .POST(HttpRequest.BodyPublishers.ofString(json));
                if(incoming!=null) {
                    TraceCorrelation.forwardWhenUninstrumented(builder,incoming.getHeader("traceparent"));
                    Object requestId=incoming.getAttribute("requestId");
                    if(requestId!=null) builder.header("X-Request-Id",requestId.toString());
                }
                try {
                    // HttpRequest.timeout stops at response headers on JDK21. Bound
                    // the future as well so a stalled body cannot outlive the call.
                    var response=send(builder.build(),deadline);
                    if(response.statusCode()==200) {
                        var document=mapper.readTree(response.body());
                        if(document==null || !document.isObject()) throw unavailable();
                        var products=document.path("products");
                        if(!products.isArray() || products.size()!=ids.size()) throw unavailable();
                        Set<String> returned=new HashSet<>();
                        for(var product:products) {
                            returned.add(product.path("id").asText());
                            if(requireOnSale && !product.path("status").asText().equals("ON_SALE")) throw unavailable();
                        }
                        if(!returned.equals(new HashSet<>(ids))) throw unavailable();
                        return;
                    }
                    if(response.statusCode()==404) throw ApiException.missing();
                    if(response.statusCode()==409) throw ApiException.conflict("PRODUCT_NOT_PURCHASABLE");
                    if(response.statusCode()<500 || attempt==1) throw unavailable();
                } catch(HttpTimeoutException e) { throw timeout(); }
                catch(IOException e) { if(attempt==1) throw unavailable(); }
                remaining=deadline-System.nanoTime();
                if(remaining<=Duration.ofMillis(100).toNanos()) throw timeout();
                Thread.sleep(100);
            }
            throw unavailable();
        } catch(InterruptedException e) { Thread.currentThread().interrupt(); throw unavailable(); }
        catch(IOException e) { throw unavailable(); }
    }
    private HttpResponse<String> send(HttpRequest request,long deadline) throws IOException,InterruptedException {
        var future=client.sendAsync(request,HttpResponse.BodyHandlers.ofString());
        try {
            long remaining=deadline-System.nanoTime();
            if(remaining<=0) throw new TimeoutException();
            return future.get(remaining,TimeUnit.NANOSECONDS);
        } catch(TimeoutException e) {
            future.cancel(true);
            throw timeout();
        } catch(InterruptedException e) {
            future.cancel(true);
            throw e;
        } catch(ExecutionException e) {
            Throwable cause=e.getCause();
            while((cause instanceof CompletionException || cause instanceof ExecutionException) && cause.getCause()!=null) cause=cause.getCause();
            if(cause instanceof IOException failure) throw failure;
            throw unavailable();
        }
    }
    private static ApiException unavailable() { return new ApiException(503,"DEPENDENCY_UNAVAILABLE","Product service unavailable"); }
    private static ApiException timeout() { return new ApiException(504,"DEPENDENCY_TIMEOUT","Product service deadline exceeded"); }
}
