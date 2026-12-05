package local.ms.support;

import jakarta.servlet.http.*;
import java.io.IOException;
import java.util.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.resource.NoResourceFoundException;

@RestControllerAdvice
public class Errors {
    public static Map<String,Object> body(HttpServletRequest r, int status, String code, String message) {
        r.setAttribute(RequestLog.ERROR_CODE, code);
        Map<String,Object> b = new LinkedHashMap<>();
        b.put("code", code); b.put("message", message); b.put("requestId", r.getAttribute("requestId"));
        b.put("traceId", RequestLog.traceId(r)); b.put("retryable", status == 503); b.put("details", Map.of());
        return b;
    }
    public static void write(HttpServletRequest r, HttpServletResponse s, ObjectMapper mapper, int status, String code) throws IOException {
        s.setStatus(status); s.setContentType("application/json;charset=UTF-8");
        mapper.writeValue(s.getOutputStream(), body(r, status, code, "Request rejected"));
    }
    @ExceptionHandler(ApiException.class)
    ResponseEntity<?> api(ApiException e, HttpServletRequest r) { return ResponseEntity.status(e.status).body(body(r,e.status,e.code,e.getMessage())); }
    @ExceptionHandler(NoResourceFoundException.class)
    ResponseEntity<?> missing(HttpServletRequest r) { return ResponseEntity.status(404).body(body(r,404,"RESOURCE_NOT_FOUND","Resource not found")); }
    @ExceptionHandler({org.springframework.web.HttpRequestMethodNotSupportedException.class,
        org.springframework.web.HttpMediaTypeNotSupportedException.class,
        org.springframework.web.HttpMediaTypeNotAcceptableException.class})
    ResponseEntity<?> protocol(Exception e,HttpServletRequest r) {
        var failure=(org.springframework.web.ErrorResponse)e;
        return ResponseEntity.status(failure.getStatusCode()).headers(failure.getHeaders()).contentType(MediaType.APPLICATION_JSON)
            .body(body(r,failure.getStatusCode().value(),"VALIDATION_ERROR","Request could not be completed"));
    }
    @ExceptionHandler(Exception.class)
    ResponseEntity<?> other(Exception e, HttpServletRequest r) {
        boolean db = e instanceof org.springframework.dao.DataAccessException || e instanceof org.springframework.transaction.TransactionException;
        boolean bad = e instanceof org.springframework.http.converter.HttpMessageNotReadableException || e instanceof org.springframework.web.bind.ServletRequestBindingException || e instanceof org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
        int status = db ? 503 : bad ? 400 : 500;
        return ResponseEntity.status(status).body(body(r,status,db ? "DB_UNAVAILABLE" : bad ? "VALIDATION_ERROR" : "INTERNAL_ERROR","Request could not be completed"));
    }
}
