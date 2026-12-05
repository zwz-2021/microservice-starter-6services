package local.ms.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.*;
import java.util.*;
import org.springframework.web.filter.OncePerRequestFilter;

public class RequestGuard extends OncePerRequestFilter {
    private final ObjectMapper mapper;
    private final Map<String,Window> windows = new LinkedHashMap<>();
    private record Window(long minute, int count) {}
    public RequestGuard(ObjectMapper mapper) { this.mapper = mapper; }
    private synchronized boolean limited(String ip) {
        long minute = System.currentTimeMillis()/60000;
        windows.entrySet().removeIf(e -> e.getValue().minute() != minute);
        Window w = windows.get(ip);
        if (w == null && windows.size() >= 4096) return true;
        int count = w == null ? 1 : w.count()+1;
        windows.put(ip, new Window(minute,count)); return count > 60;
    }
    @Override protected void doFilterInternal(HttpServletRequest r, HttpServletResponse s, FilterChain chain) throws ServletException, IOException {
        String id = UUID.randomUUID().toString(); r.setAttribute("requestId",id); s.setHeader("X-Request-Id",id);
        if (r.getRequestURI().equals("/api/auth/login") && limited(r.getRemoteAddr())) { Errors.write(r,s,mapper,429,"RATE_LIMITED"); return; }
        if (Set.of("POST","PATCH","PUT").contains(r.getMethod())) {
            byte[] data = r.getInputStream().readNBytes(16385);
            if (data.length > 16384) { Errors.write(r,s,mapper,413,"PAYLOAD_TOO_LARGE"); return; }
            HttpServletRequestWrapper wrapped = new HttpServletRequestWrapper(r) {
                @Override public ServletInputStream getInputStream() {
                    ByteArrayInputStream input = new ByteArrayInputStream(data);
                    return new ServletInputStream() {
                        public int read() { return input.read(); }
                        public boolean isFinished() { return input.available()==0; }
                        public boolean isReady() { return true; }
                        public void setReadListener(ReadListener listener) { throw new UnsupportedOperationException(); }
                    };
                }
            };
            chain.doFilter(wrapped,s);
        } else chain.doFilter(r,s);
    }
}
