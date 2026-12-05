package local.ms.payment;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import java.util.UUID;
import local.ms.support.ApiException;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PaymentsTest {
    final ObjectMapper mapper=new ObjectMapper();
    final String order=UUID.randomUUID().toString();
    @Test void acceptsLargestExactAmountWithoutFloatingPoint() {
        var parsed=Payments.input(mapper.valueToTree(Map.of("orderId",order,"amount","999999999999.99","currency","CNY")));
        assertEquals("999999999999.99",parsed.amount()); assertEquals(order,parsed.orderId());
    }
    @Test void rejectsZeroNegativeExponentsWrongPrecisionLeadingZerosAndOverflow() {
        for(String amount:new String[]{"0.00","-1.00","1e2","1.0","1.001","01.00","1000000000000.00"})
            assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("orderId",order,"amount",amount,"currency","CNY"))),amount);
    }
    @Test void rejectsNumericMoneyInvalidCurrencyAndClientSimulationFields() {
        assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("orderId",order,"amount",12.34,"currency","CNY"))));
        assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("orderId",order,"amount","12.34","currency","USD"))));
        assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("orderId",order,"amount","12.34","currency","CNY","outcome","SUCCESS"))));
    }
    @Test void rejectsMissingOrNonCanonicalIdentity() {
        assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("amount","12.34","currency","CNY"))));
        assertThrows(ApiException.class,()->Payments.input(mapper.valueToTree(Map.of("orderId","1-1-1-1-1","amount","12.34","currency","CNY"))));
    }
}
