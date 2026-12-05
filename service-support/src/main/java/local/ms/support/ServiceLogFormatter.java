package local.ms.support;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.spi.ILoggingEvent;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.Set;
import org.slf4j.event.KeyValuePair;
import org.springframework.boot.logging.structured.StructuredLogFormatter;
import org.springframework.core.env.Environment;

/** One JSON object per event. Only explicitly named request fields may leave the process. */
public class ServiceLogFormatter implements StructuredLogFormatter<ILoggingEvent> {
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final Set<String> EVENT_FIELDS = Set.of("traceId", "errorType", "requestId", "route", "method", "status", "durationMs");
    private final String service;
    private final String environment;

    public ServiceLogFormatter(Environment properties) {
        service = properties.getRequiredProperty("spring.application.name");
        environment = properties.getProperty("APP_ENVIRONMENT", "local");
    }

    @Override
    public String format(ILoggingEvent event) {
        ObjectNode row = JSON.createObjectNode();
        row.put("timestamp", event.getInstant().toString());
        row.put("service", service);
        row.put("level", event.getLevel().toString());
        row.put("traceId", event.getMDCPropertyMap().get("trace_id"));
        row.put("errorType", event.getLevel().isGreaterOrEqual(Level.WARN) ? "OTHER" : null);
        row.put("message", event.getFormattedMessage());
        row.put("environment", environment);
        row.put("logger", event.getLoggerName());
        if (event.getKeyValuePairs() != null) {
            for (KeyValuePair pair : event.getKeyValuePairs()) {
                if (EVENT_FIELDS.contains(pair.key)) row.set(pair.key, JSON.valueToTree(pair.value));
            }
        }
        if (event.getThrowableProxy() != null) row.put("exceptionType", event.getThrowableProxy().getClassName());
        return row.toString() + "\n";
    }
}
