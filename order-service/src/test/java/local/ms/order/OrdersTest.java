package local.ms.order;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import local.ms.support.ApiException;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.security.oauth2.jwt.Jwt;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class OrdersTest {
    final ObjectMapper mapper=new ObjectMapper();
    final String id=UUID.randomUUID().toString(),user=UUID.randomUUID().toString();
    final Jwt jwt=Jwt.withTokenValue("test").header("alg","RS256").subject(user).build();
    @Test void pendingCommandsExposeLocationAndRetryWithoutAcceptingClientAmount() {
        OrderCoordinator service=mock(OrderCoordinator.class); Orders api=new Orders(service);
        when(service.get(id,user)).thenReturn(Map.of("id",id,"status","PAYMENT_RECONCILING"));
        var result=api.pay(id,mapper.createObjectNode(),"pay-one",jwt,new MockHttpServletRequest());
        assertEquals(202,result.getStatusCode().value()); assertEquals("/api/orders/"+id,result.getHeaders().getFirst("Location")); assertEquals("2",result.getHeaders().getFirst("Retry-After"));
        assertThrows(ApiException.class,()->api.pay(id,mapper.valueToTree(Map.of("amount","0.01")),"bad",jwt,new MockHttpServletRequest()));
        verify(service,times(1)).command(eq(id),eq(user),eq("PAY"),anyString(),anyLong(),any());
    }
    @Test void acceptedIntentSurvivesUnreadableDatabaseResponse() {
        OrderCoordinator service=mock(OrderCoordinator.class); Orders api=new Orders(service);
        when(service.create(eq(user),eq("create-one"),eq(4L),anyLong(),any())).thenReturn(new OrderCoordinator.Created(id,true));
        doThrow(new DataAccessResourceFailureException("offline")).when(service).drive(eq(id),anyLong(),any());
        var result=api.create(mapper.valueToTree(Map.of("cartVersion",4)),"create-one",jwt,new MockHttpServletRequest());
        assertEquals(202,result.getStatusCode().value()); assertEquals("/api/orders/"+id,result.getHeaders().getFirst("Location"));
        assertEquals(true,((Map<?,?>)((Map<?,?>)result.getBody()).get("details")).get("accepted"));
    }
    @Test void failedCreateReplaysStableOrderIdInErrorDetails() {
        OrderCoordinator service=mock(OrderCoordinator.class); Orders api=new Orders(service);
        when(service.create(eq(user),eq("create-one"),eq(4L),anyLong(),any())).thenReturn(new OrderCoordinator.Created(id,false));
        when(service.get(id,user)).thenReturn(Map.of("id",id,"status","CREATE_FAILED","failureCode","INSUFFICIENT_STOCK"));
        var result=api.create(mapper.valueToTree(Map.of("cartVersion",4)),"create-one",jwt,new MockHttpServletRequest());
        assertEquals(409,result.getStatusCode().value()); assertEquals(id,((Map<?,?>)((Map<?,?>)result.getBody()).get("details")).get("orderId"));
    }
}
