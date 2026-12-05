package local.ms.support;

public class ApiException extends RuntimeException {
    public final int status;
    public final String code;
    public ApiException(int status, String code, String message) {
        super(message); this.status = status; this.code = code;
    }
    public static ApiException invalid() { return new ApiException(400, "VALIDATION_ERROR", "Invalid request"); }
    public static ApiException missing() { return new ApiException(404, "RESOURCE_NOT_FOUND", "Resource not found"); }
    public static ApiException conflict(String code) { return new ApiException(409, code, "Request conflicts with stored state"); }
}
