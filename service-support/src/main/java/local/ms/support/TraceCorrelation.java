package local.ms.support;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import java.net.http.HttpRequest;
import java.util.regex.Pattern;

/** Let the agent create and propagate a client span whenever a server span is active. */
public final class TraceCorrelation {
    private static final Pattern W3C_PARENT = Pattern.compile("00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}");

    private TraceCorrelation() {}

    static String activeTraceId() {
        SpanContext span = Span.current().getSpanContext();
        return span.isValid() ? span.getTraceId() : null;
    }

    static String traceId(String parent) {
        String active = activeTraceId();
        if (active != null) return active;
        return validParent(parent) ? parent.substring(3, 35) : null;
    }

    public static void forwardWhenUninstrumented(HttpRequest.Builder request, String parent) {
        if (activeTraceId() == null && validParent(parent)) request.header("traceparent", parent);
    }

    private static boolean validParent(String parent) {
        return parent != null && W3C_PARENT.matcher(parent).matches()
            && !parent.substring(3, 35).equals("00000000000000000000000000000000")
            && !parent.substring(36, 52).equals("0000000000000000");
    }
}
