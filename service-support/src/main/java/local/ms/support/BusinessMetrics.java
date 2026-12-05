package local.ms.support;

import io.micrometer.observation.ObservationPredicate;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.server.observation.ServerRequestObservationContext;

@Configuration(proxyBeanMethods = false)
public class BusinessMetrics {
    @Bean
    ObservationPredicate excludeManagementRequests() {
        return (name, context) -> {
            if (!(context instanceof ServerRequestObservationContext server)) return true;
            String path = server.getCarrier().getRequestURI();
            return !path.equals("/actuator") && !path.startsWith("/actuator/");
        };
    }
}
