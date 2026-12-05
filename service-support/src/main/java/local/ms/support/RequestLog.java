package local.ms.support;

import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.util.Objects;
import org.slf4j.*;
import org.slf4j.event.Level;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.servlet.HandlerMapping;

/** Never emit a literal URL, query string, header, credential or body. */
@Component
@Order(-210) // Also observe rejections from RequestGuard (-200) and Spring Security.
public class RequestLog extends OncePerRequestFilter {
    private static final Logger log = LoggerFactory.getLogger(RequestLog.class);
    static final String ERROR_CODE = RequestLog.class.getName() + ".errorCode";

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        long start = System.nanoTime();
        int failedStatus = 0;
        try {
            chain.doFilter(request, response);
        } catch (ServletException | IOException | RuntimeException ex) {
            failedStatus = 500;
            throw ex;
        } finally {
            int status = Math.max(response.getStatus(), failedStatus);
            Level level = status >= 500 ? Level.ERROR : status >= 400 ? Level.WARN : Level.INFO;
            log.atLevel(level)
                .addKeyValue("traceId", traceId(request))
                .addKeyValue("errorType", errorType(request, status))
                .addKeyValue("requestId", request.getAttribute("requestId"))
                .addKeyValue("method", request.getMethod())
                .addKeyValue("route", Objects.toString(request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE), "UNKNOWN"))
                .addKeyValue("status", status)
                .addKeyValue("durationMs", (System.nanoTime() - start) / 1_000_000)
                .log("http_request");
        }
    }

    static String traceId(HttpServletRequest request) {
        return TraceCorrelation.traceId(request.getHeader("traceparent"));
    }

    static String errorType(HttpServletRequest request, int status) {
        if (status < 400) return null;
        String code = Objects.toString(request.getAttribute(ERROR_CODE), "");
        if (status == 504 || code.equals("DEPENDENCY_TIMEOUT")) return "TIMEOUT";
        if (code.equals("DB_UNAVAILABLE")) return "DB_CONNECTION_FAILURE";
        if (status == 401 || status == 403) return "AUTH_FAILURE";
        if (code.equals("INSUFFICIENT_STOCK") || code.startsWith("STOCK_")
            || (status == 409 && (request.getRequestURI().startsWith("/internal/inventory/")
                                  || request.getRequestURI().startsWith("/api/admin/inventory/")))) return "INVENTORY_CONFLICT";
        return status >= 500 ? "HTTP_5XX" : "OTHER";
    }
}
