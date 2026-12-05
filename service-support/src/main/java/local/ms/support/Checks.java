package local.ms.support;

import com.fasterxml.jackson.databind.JsonNode;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.*;

public final class Checks {
    private Checks() {}
    public static void fields(JsonNode body, String... allowed) {
        if (body == null || !body.isObject()) throw ApiException.invalid();
        Set<String> names = Set.of(allowed);
        body.fieldNames().forEachRemaining(n -> { if (!names.contains(n) || body.get(n).isNull()) throw ApiException.invalid(); });
    }
    public static String string(JsonNode body, String name, int min, int max) {
        JsonNode value = body.get(name);
        if (value == null || !value.isTextual()) throw ApiException.invalid();
        String s = value.textValue();
        int length = s.codePointCount(0, s.length());
        if (length < min || length > max) throw ApiException.invalid();
        return s;
    }
    public static String username(JsonNode body) {
        String s = string(body, "username", 3, 32);
        if (!s.matches("[A-Za-z0-9_]{3,32}")) throw ApiException.invalid();
        return s.toLowerCase(Locale.ROOT);
    }
    public static String password(JsonNode body) {
        return password(body,10);
    }
    public static String password(JsonNode body, int minimumBytes) {
        if (minimumBytes!=6 && minimumBytes!=10) throw new IllegalArgumentException("Unsupported password policy");
        String s = string(body, "password", 1, 72);
        int bytes = s.getBytes(StandardCharsets.UTF_8).length;
        if (bytes < minimumBytes || bytes > 72) throw ApiException.invalid();
        return s;
    }
    public static long version(JsonNode body) {
        JsonNode n = body.get("expectedVersion");
        if (n == null || !n.isIntegralNumber() || !n.canConvertToLong() || n.longValue() < 0 || n.longValue() >= 9007199254740991L) throw ApiException.invalid();
        return n.longValue();
    }
    public static String uuid(String id) {
        try { if (!UUID.fromString(id).toString().equals(id)) throw ApiException.invalid(); return id; }
        catch (IllegalArgumentException e) { throw ApiException.invalid(); }
    }
    /** Existing UUID identities and locally seeded, normalized account identities are both valid. */
    public static boolean isUserId(String id) {
        return id!=null && (id.matches("[a-z0-9_]{3,32}") || id.matches("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"));
    }
    public static String userId(String id) {
        if (!isUserId(id)) throw ApiException.invalid();
        return id;
    }
    public static String choice(JsonNode body, String field, String... choices) {
        String v = string(body, field, 1, 32);
        if (!Set.of(choices).contains(v)) throw ApiException.invalid();
        return v;
    }
    public static String money(JsonNode body) {
        String s = string(body, "unitPrice", 4, 9);
        if (!s.matches("(?:0|[1-9][0-9]{0,5})\\.[0-9]{2}") || new BigDecimal(s).signum() <= 0) throw ApiException.invalid();
        return s;
    }
    public static String key(String key) {
        if (key == null || !key.matches("[A-Za-z0-9._:-]{1,64}")) throw new ApiException(400, "IDEMPOTENCY_KEY_REQUIRED", "Valid Idempotency-Key required");
        return key;
    }
}
