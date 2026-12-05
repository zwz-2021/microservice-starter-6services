package local.ms.payment;

import java.time.Instant;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import static org.junit.jupiter.api.Assertions.*;

class PaymentSimulationTest {
    @Test void productionDefaultIsImmediateSuccess() {
        var now=Instant.parse("2026-10-23T01:02:03.123456789Z");
        var plan=new PaymentSimulation(new MockEnvironment(),"SUCCESS",0).plan(now);
        assertEquals("SUCCESS",plan.outcome()); assertEquals("local-fixed-v1",plan.version());
        assertEquals(Instant.parse("2026-10-23T01:02:03.123456Z"),plan.resolveAt());
    }
    @Test void failureAndDelayRequireExplicitLocalOrTestProfile() {
        assertThrows(IllegalArgumentException.class,()->new PaymentSimulation(new MockEnvironment(),"FAILED",0));
        assertThrows(IllegalArgumentException.class,()->new PaymentSimulation(new MockEnvironment(),"SUCCESS",1));
        for(String profile:new String[]{"local","test"}) {
            var environment=new MockEnvironment(); environment.setActiveProfiles(profile);
            var simulation=new PaymentSimulation(environment,"FAILED",30);
            var plan=simulation.plan(Instant.parse("2026-10-23T01:00:00Z"));
            assertEquals("FAILED",plan.outcome()); assertEquals(Instant.parse("2026-10-23T01:00:30Z"),plan.resolveAt());
        }
    }
    @Test void rejectsUnknownOutcomeAndUnboundedDelay() {
        var environment=new MockEnvironment(); environment.setActiveProfiles("local");
        assertThrows(IllegalArgumentException.class,()->new PaymentSimulation(environment,"UNKNOWN",0));
        assertThrows(IllegalArgumentException.class,()->new PaymentSimulation(environment,"SUCCESS",-1));
        assertThrows(IllegalArgumentException.class,()->new PaymentSimulation(environment,"SUCCESS",31));
    }
}
