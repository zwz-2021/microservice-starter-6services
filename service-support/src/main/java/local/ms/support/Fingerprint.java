package local.ms.support;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
public final class Fingerprint {
    private Fingerprint() {}
    static JsonNode sorted(JsonNode n) {
        if(n.isObject()) {
            ObjectNode result=JsonNodeFactory.instance.objectNode(); List<String> keys=new ArrayList<>(); n.fieldNames().forEachRemaining(keys::add); Collections.sort(keys);
            keys.forEach(k->result.set(k,sorted(n.get(k)))); return result;
        }
        if(n.isArray()) { ArrayNode result=JsonNodeFactory.instance.arrayNode(); n.forEach(v->result.add(sorted(v))); return result; }
        return n;
    }
    public static String hash(String actor,String action,JsonNode body) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest((actor+"\n"+action+"\n"+sorted(body)).getBytes(StandardCharsets.UTF_8))); }
        catch(java.security.NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
}
