package local.ms.support;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.opentelemetry.api.trace.*;
import io.opentelemetry.context.Scope;
import java.net.URI;
import java.net.http.HttpRequest;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.springframework.http.server.observation.ServerRequestObservationContext;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.*;
import org.springframework.web.servlet.HandlerMapping;

import static org.junit.jupiter.api.Assertions.*;

class ObservabilityTest {
    private static final String ACTIVE = "11111111111111111111111111111111";
    private static final String INCOMING = "00-22222222222222222222222222222222-2222222222222222-01";

    @Test void usesActiveSpanForJsonAndDoesNotForwardAnObsoleteParent() throws Exception {
        var span = Span.wrap(SpanContext.create(ACTIVE, "1111111111111111", TraceFlags.getSampled(), TraceState.getDefault()));
        var request = new MockHttpServletRequest("GET", "/internal/users/private-account/status");
        var response = new MockHttpServletResponse();
        request.addHeader("traceparent", INCOMING);
        request.addHeader("Authorization", "Bearer private-token");
        var logger = (Logger) LoggerFactory.getLogger(RequestLog.class);
        var events = new ListAppender<ILoggingEvent>();
        events.start();
        logger.addAppender(events);
        try (Scope ignored = span.makeCurrent()) {
            var outbound = HttpRequest.newBuilder(URI.create("http://localhost"));
            TraceCorrelation.forwardWhenUninstrumented(outbound, INCOMING);
            assertTrue(outbound.build().headers().firstValue("traceparent").isEmpty());
            new RequestLog().doFilter(request, response, (req, res) -> {
                req.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/internal/users/{id}/status");
                req.setAttribute("requestId", "test-request");
                Errors.write(request, response, new ObjectMapper(), 503, "DB_UNAVAILABLE");
            });
            assertEquals(ACTIVE, new ObjectMapper().readTree(response.getContentAsString()).get("traceId").asText());
        } finally {
            logger.detachAppender(events);
        }
        var formatter = new ServiceLogFormatter(new MockEnvironment()
            .withProperty("spring.application.name", "user-service").withProperty("APP_ENVIRONMENT", "test"));
        String line = formatter.format(events.list.getFirst());
        var row = new ObjectMapper().readTree(line);
        assertEquals(ACTIVE, row.get("traceId").asText());
        assertEquals("user-service", row.get("service").asText());
        assertEquals("test", row.get("environment").asText());
        assertEquals("ERROR", row.get("level").asText());
        assertEquals("DB_CONNECTION_FAILURE", row.get("errorType").asText());
        assertEquals("http_request", row.get("message").asText());
        assertEquals("/internal/users/{id}/status", row.get("route").asText());
        assertEquals(503, row.get("status").asInt());
        assertTrue(row.get("timestamp").asText().endsWith("Z"));
        assertFalse(line.contains("private-account"));
        assertFalse(line.contains("private-token"));
        assertEquals(1, line.lines().count());
    }

    @Test void scrapeAndHealthTrafficAreExcludedFromBusinessObservations() {
        var predicate = new BusinessMetrics().excludeManagementRequests();
        for (String path : new String[]{"/actuator", "/actuator/health", "/actuator/prometheus", "/api/cart"}) {
            var context = new ServerRequestObservationContext(new MockHttpServletRequest("GET", path), new MockHttpServletResponse());
            assertEquals(path.equals("/api/cart"), predicate.test("http.server.requests", context));
        }
    }
}
