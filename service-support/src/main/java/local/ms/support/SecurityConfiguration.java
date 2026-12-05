package local.ms.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.security.interfaces.*;
import java.security.spec.*;
import java.time.Duration;
import java.util.*;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.*;
import org.springframework.core.env.Environment;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.*;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.security.oauth2.server.resource.authentication.*;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.filter.OncePerRequestFilter;

@Configuration
public class SecurityConfiguration {
    public static byte[] pem(String path) throws Exception {
        String s = Files.readString(Path.of(path)).replaceAll("-----[^-]+-----", "").replaceAll("\\s", "");
        return Base64.getDecoder().decode(s);
    }
    @Bean public JwtDecoder decoder(Environment env) throws Exception {
        RSAPublicKey key = (RSAPublicKey)KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(pem(env.getRequiredProperty("app.jwt.public-key"))));
        NimbusJwtDecoder decoder = NimbusJwtDecoder.withPublicKey(key).signatureAlgorithm(SignatureAlgorithm.RS256).build();
        OAuth2TokenValidator<Jwt> contract = jwt -> {
            boolean valid = jwt.getAudience().contains("ms-business") && jwt.getExpiresAt()!=null && jwt.getIssuedAt()!=null
                && Checks.isUserId(jwt.getSubject())
                && env.getRequiredProperty("app.jwt.kid").equals(jwt.getHeaders().get("kid"));
            return valid ? OAuth2TokenValidatorResult.success() : OAuth2TokenValidatorResult.failure(new OAuth2Error("invalid_token"));
        };
        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(new JwtTimestampValidator(Duration.ofSeconds(30)), new JwtIssuerValidator("ms-user"), contract));
        return decoder;
    }
    @Bean FilterRegistrationBean<RequestGuard> guard(ObjectMapper mapper) {
        FilterRegistrationBean<RequestGuard> bean = new FilterRegistrationBean<>(new RequestGuard(mapper)); bean.setOrder(-200); return bean;
    }
    @Bean SecurityFilterChain security(HttpSecurity http, ObjectMapper mapper, Environment env) throws Exception {
        JwtGrantedAuthoritiesConverter authorities = new JwtGrantedAuthoritiesConverter(); authorities.setAuthoritiesClaimName("roles"); authorities.setAuthorityPrefix("ROLE_");
        JwtAuthenticationConverter converter = new JwtAuthenticationConverter(); converter.setJwtGrantedAuthoritiesConverter(authorities);
        http.csrf(c -> c.disable()).sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .authorizeHttpRequests(a -> a.requestMatchers("/internal/**").permitAll()
                .requestMatchers(org.springframework.http.HttpMethod.POST,"/api/users/register","/api/auth/login").permitAll()
                .requestMatchers(org.springframework.http.HttpMethod.GET,"/api/products","/api/products/*","/api/inventory/*","/actuator/health","/actuator/prometheus").permitAll()
                .requestMatchers("/api/admin/**").hasRole("ADMIN").requestMatchers("/api/users/me","/api/cart","/api/cart/items","/api/cart/items/*","/api/orders","/api/orders/*","/api/orders/*/pay","/api/orders/*/cancel").hasAnyRole("USER","ADMIN").anyRequest().denyAll())
            .exceptionHandling(e -> e.authenticationEntryPoint((r,s,x) -> Errors.write(r,s,mapper,401,"UNAUTHENTICATED")).accessDeniedHandler((r,s,x) -> Errors.write(r,s,mapper,403,"FORBIDDEN")))
            .oauth2ResourceServer(o -> o.jwt(j -> j.jwtAuthenticationConverter(converter))
                .authenticationEntryPoint((r,s,x) -> Errors.write(r,s,mapper,401,"UNAUTHENTICATED")));
        http.addFilterBefore(new OncePerRequestFilter() {
            @Override protected void doFilterInternal(HttpServletRequest r, HttpServletResponse s, FilterChain chain) throws java.io.IOException, ServletException {
                if (r.getRequestURI().startsWith("/internal/")) {
                    String supplied = r.getHeader("X-Service-Token"); String caller = null;
                    for (String candidate : List.of("order","cart","inventory")) {
                        String secret = env.getProperty("app.internal."+candidate, "");
                        if (secret.length()>=32 && supplied!=null && MessageDigest.isEqual(secret.getBytes(StandardCharsets.UTF_8),supplied.getBytes(StandardCharsets.UTF_8))) caller=candidate;
                    }
                    if (caller==null) { Errors.write(r,s,mapper,401,"INVALID_SERVICE_CREDENTIAL"); return; }
                    boolean product = r.getMethod().equals("POST") && r.getRequestURI().equals("/internal/products/batch-validate");
                    boolean user = caller.equals("order") && r.getMethod().equals("GET") && r.getRequestURI().matches("/internal/users/[^/]+/status");
                    boolean inventory = caller.equals("order") && (
                        r.getMethod().equals("POST") && (r.getRequestURI().equals("/internal/inventory/reservations") || r.getRequestURI().matches("/internal/inventory/reservations/by-order/[^/]+/(confirm|release)"))
                        || r.getMethod().equals("GET") && r.getRequestURI().matches("/internal/inventory/reservations/by-order/[^/]+"));
                    boolean cart = caller.equals("order") && (
                        r.getMethod().equals("GET") && r.getRequestURI().matches("/internal/carts/[^/]+/snapshot")
                        || r.getMethod().equals("POST") && r.getRequestURI().matches("/internal/carts/[^/]+/checkout-cleanup"));
                    boolean payment = caller.equals("order") && (
                        r.getMethod().equals("POST") && (r.getRequestURI().equals("/internal/payments") || r.getRequestURI().matches("/internal/payments/by-order/[^/]+/close"))
                        || r.getMethod().equals("GET") && (r.getRequestURI().matches("/internal/payments/by-order/[^/]+") || r.getRequestURI().matches("/internal/payments/[^/]+")));
                    if (!product && !user && !inventory && !cart && !payment) { Errors.write(r,s,mapper,403,"FORBIDDEN"); return; }
                }
                chain.doFilter(r,s);
            }
        }, UsernamePasswordAuthenticationFilter.class);
        return http.build();
    }
}
