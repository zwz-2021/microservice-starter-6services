package local.ms.order;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Duration;
import java.util.*;
import local.ms.support.*;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
public class Orders {
    private final OrderCoordinator coordinator;
    public Orders(OrderCoordinator coordinator) { this.coordinator=coordinator; }
    static OrderHttp.Correlation correlation(HttpServletRequest request) { return new OrderHttp.Correlation(Objects.toString(request.getAttribute("requestId"),null),request.getHeader("traceparent")); }
    static long budget() { return System.nanoTime()+Duration.ofSeconds(8).toNanos(); }
    @PostMapping("/api/orders")
    ResponseEntity<?> create(@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        long deadline=budget(); Checks.key(key); Checks.fields(body,"cartVersion"); JsonNode version=body.get("cartVersion");
        if(version==null || !version.isIntegralNumber() || !version.canConvertToLong() || version.longValue()<0 || version.longValue()>9007199254740991L) throw ApiException.invalid();
        var accepted=coordinator.create(jwt.getSubject(),key,version.longValue(),deadline,correlation(request));
        Map<String,Object> result;
        try { coordinator.drive(accepted.id(),deadline,correlation(request)); result=coordinator.get(accepted.id(),jwt.getSubject()); }
        catch(org.springframework.dao.DataAccessException|org.springframework.transaction.TransactionException e) { return acceptedUnavailable(accepted.id(),request); }
        String state=result.get("status").toString();
        if(state.equals("CREATE_FAILED")) {
            var error=Errors.body(request,409,Objects.toString(result.get("failureCode"),"CREATE_FAILED"),"Order creation failed");
            error.put("details",Map.of("orderId",accepted.id(),"status",state));
            return ResponseEntity.status(409).header("Location","/api/orders/"+accepted.id()).body(error);
        }
        boolean pending=Set.of("CREATING","COMPENSATING").contains(state);
        var response=ResponseEntity.status(pending?202:accepted.fresh()?201:200).header("Location","/api/orders/"+accepted.id());
        if(pending) response.header("Retry-After","2"); return response.body(result);
    }
    @GetMapping("/api/orders")
    Map<String,Object> list(@AuthenticationPrincipal Jwt jwt,@RequestParam(defaultValue="0") int page,@RequestParam(defaultValue="20") int size) { return coordinator.list(jwt.getSubject(),page,size); }
    @GetMapping("/api/orders/{id}")
    Map<String,Object> get(@PathVariable String id,@AuthenticationPrincipal Jwt jwt) { return coordinator.get(Checks.uuid(id),jwt.getSubject()); }
    @PostMapping("/api/orders/{id}/pay")
    ResponseEntity<?> pay(@PathVariable String id,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        return command(id,"PAY",body,key,jwt,request);
    }
    @PostMapping("/api/orders/{id}/cancel")
    ResponseEntity<?> cancel(@PathVariable String id,@RequestBody JsonNode body,@RequestHeader(value="Idempotency-Key",required=false) String key,@AuthenticationPrincipal Jwt jwt,HttpServletRequest request) {
        return command(id,"CANCEL",body,key,jwt,request);
    }
    ResponseEntity<?> command(String id,String action,JsonNode body,String key,Jwt jwt,HttpServletRequest request) {
        long deadline=budget(); Checks.uuid(id); Checks.key(key); Checks.fields(body);
        coordinator.command(id,jwt.getSubject(),action,key,deadline,correlation(request));
        Map<String,Object> result;
        try { coordinator.drive(id,deadline,correlation(request)); result=coordinator.get(id,jwt.getSubject()); }
        catch(org.springframework.dao.DataAccessException|org.springframework.transaction.TransactionException e) { return acceptedUnavailable(id,request); }
        boolean pending=!OrderCoordinator.TERMINAL.contains(result.get("status"));
        var response=ResponseEntity.status(pending?202:200).header("Location","/api/orders/"+id);
        if(pending) response.header("Retry-After","2"); return response.body(result);
    }
    ResponseEntity<?> acceptedUnavailable(String id,HttpServletRequest request) {
        var error=Errors.body(request,202,"ORDER_ACCEPTED_RECOVERY_PENDING","Order intent was accepted; query Location or replay the same key");
        error.put("details",Map.of("orderId",id,"accepted",true));
        return ResponseEntity.status(202).header("Location","/api/orders/"+id).header("Retry-After","2").body(error);
    }
}
