package local.ms.payment;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Arrays;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

/** Startup-only deterministic simulation. Each accepted payment persists its plan once. */
@Component
public class PaymentSimulation {
    static final String VERSION="local-fixed-v1";
    private final String outcome;
    private final int delaySeconds;

    public PaymentSimulation(Environment environment,
            @Value("${app.simulation.outcome:SUCCESS}") String outcome,
            @Value("${app.simulation.delay-seconds:0}") int delaySeconds) {
        if(!Set.of("SUCCESS","FAILED").contains(outcome) || delaySeconds<0 || delaySeconds>30)
            throw new IllegalArgumentException("Payment simulation must use SUCCESS/FAILED and delay 0..30 seconds");
        boolean local=Arrays.stream(environment.getActiveProfiles()).anyMatch(p->p.equals("local")||p.equals("test"));
        if(!local && (!outcome.equals("SUCCESS") || delaySeconds!=0))
            throw new IllegalArgumentException("Payment failure/delay simulation requires local or test profile");
        this.outcome=outcome; this.delaySeconds=delaySeconds;
    }
    record Plan(String version,String outcome,Instant resolveAt) {}
    Plan plan(Instant now) {
        return new Plan(VERSION,outcome,now.plusSeconds(delaySeconds).truncatedTo(ChronoUnit.MICROS));
    }
}
