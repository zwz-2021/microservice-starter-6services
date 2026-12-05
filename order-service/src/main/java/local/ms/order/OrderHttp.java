package local.ms.order;

import com.fasterxml.jackson.databind.*;
import java.io.IOException;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import local.ms.support.ApiException;
import local.ms.support.TraceCorrelation;
import org.slf4j.*;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/** Order-owned HTTP protocol client. Never opens another service's database. */
@Component
public class OrderHttp {
    private static final Logger log=LoggerFactory.getLogger(OrderHttp.class);
    private final HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofMillis(500)).followRedirects(HttpClient.Redirect.NEVER).build();
    private final ObjectMapper mapper;
    private final String token;
    private final Map<String,String> bases=new HashMap<>();
    public record Correlation(String requestId,String traceparent) {
        public static Correlation background(String order) { return new Correlation(order,null); }
    }
    public OrderHttp(Environment env,ObjectMapper mapper) {
        this.mapper=mapper; token=env.getProperty("app.order.service-token","");
        for(String name:List.of("user","product","inventory","cart","payment")) bases.put(name,env.getRequiredProperty("app.order."+name+"-base-url").replaceAll("/+$",""));
    }
    public JsonNode call(String service,String method,String path,JsonNode body,String key,long deadline,Correlation correlation) {
        boolean read=method.equals("GET") || service.equals("product");
        long callDeadline=Math.min(deadline,System.nanoTime()+Duration.ofSeconds(read?2:3).toNanos());
        for(int attempt=0;;attempt++) {
            try { return once(service,method,path,body,key,callDeadline,correlation); }
            catch(ApiException e) {
                if(!read || attempt>=1 || e.status!=503 || callDeadline-System.nanoTime()<Duration.ofMillis(100).toNanos()) throw e;
                try { Thread.sleep(100); } catch(InterruptedException interrupted) { Thread.currentThread().interrupt(); throw unavailable(); }
            }
        }
    }
    private JsonNode once(String service,String method,String path,JsonNode body,String key,long deadline,Correlation correlation) {
        if(TransactionSynchronizationManager.isActualTransactionActive()) throw new IllegalStateException("HTTP inside local transaction");
        if(token.length()<32) throw unavailable();
        long remaining=deadline-System.nanoTime();
        if(remaining<=0) throw timeout();
        long start=System.nanoTime();
        var builder=HttpRequest.newBuilder(URI.create(bases.get(service)+path)).timeout(Duration.ofNanos(remaining)).header("X-Service-Token",token).header("Accept","application/json");
        if(key!=null) builder.header("Idempotency-Key",key);
        if(correlation!=null) {
            if(correlation.requestId()!=null && correlation.requestId().matches("[A-Za-z0-9._:-]{1,80}")) builder.header("X-Request-Id",correlation.requestId());
            TraceCorrelation.forwardWhenUninstrumented(builder,correlation.traceparent());
        }
        builder.method(method,body==null?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofString(body.toString()));
        if(body!=null) builder.header("Content-Type","application/json");
        var future=client.sendAsync(builder.build(),HttpResponse.BodyHandlers.ofString());
        try {
            var response=future.get(remaining,TimeUnit.NANOSECONDS);
            log.info("downstream requestId={} service={} method={} status={} durationMs={}",correlation==null?null:correlation.requestId(),service,method,response.statusCode(),(System.nanoTime()-start)/1_000_000);
            if(response.statusCode()>=200 && response.statusCode()<300) {
                JsonNode result=mapper.readTree(response.body());
                if(result==null || !result.isObject()) throw unavailable();
                return result;
            }
            String code="DEPENDENCY_UNAVAILABLE";
            try { String supplied=mapper.readTree(response.body()).path("code").asText(); if(supplied.matches("[A-Z_]{1,64}")) code=supplied; } catch(Exception ignored) { }
            if(Set.of(400,404,409).contains(response.statusCode())) throw new ApiException(response.statusCode(),code,"Dependency rejected operation");
            throw unavailable();
        } catch(TimeoutException e) { future.cancel(true); failed(correlation,service,method,start,"DEPENDENCY_TIMEOUT"); throw timeout(); }
        catch(InterruptedException e) { future.cancel(true); Thread.currentThread().interrupt(); failed(correlation,service,method,start,"DEPENDENCY_UNAVAILABLE"); throw unavailable(); }
        catch(ExecutionException e) {
            Throwable cause=e.getCause(); while((cause instanceof CompletionException || cause instanceof ExecutionException) && cause.getCause()!=null) cause=cause.getCause();
            boolean timedOut=cause instanceof HttpTimeoutException;
            failed(correlation,service,method,start,timedOut?"DEPENDENCY_TIMEOUT":"DEPENDENCY_UNAVAILABLE");
            throw timedOut?timeout():unavailable();
        }
        catch(IOException e) { failed(correlation,service,method,start,"DEPENDENCY_UNAVAILABLE"); throw unavailable(); }
    }
    private void failed(Correlation correlation,String service,String method,long start,String code) {
        log.atWarn().addKeyValue("errorType", "DEPENDENCY_TIMEOUT".equals(code) ? "TIMEOUT" : "OTHER")
            .log("downstream requestId={} service={} method={} error={} durationMs={}",correlation==null?null:correlation.requestId(),service,method,code,(System.nanoTime()-start)/1_000_000);
    }
    public void active(String user,long deadline,Correlation correlation) {
        JsonNode result=call("user","GET","/internal/users/"+user+"/status",null,null,deadline,correlation);
        if(!user.equals(result.path("userId").asText())) throw unavailable();
        if(!"ACTIVE".equals(result.path("status").asText())) throw new ApiException(403,"USER_DISABLED","User is disabled");
    }
    static ApiException unavailable() { return new ApiException(503,"DEPENDENCY_UNAVAILABLE","Dependency unavailable"); }
    static ApiException timeout() { return new ApiException(504,"DEPENDENCY_TIMEOUT","Dependency deadline exceeded"); }
}
