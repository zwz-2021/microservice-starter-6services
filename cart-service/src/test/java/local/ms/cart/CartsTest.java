package local.ms.cart;

import com.fasterxml.jackson.databind.*;
import java.util.*;
import java.util.function.Supplier;
import local.ms.support.*;
import org.junit.jupiter.api.*;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.mockito.ArgumentMatchers.*;

class CartsTest {
    JdbcTemplate db; CartCommands commands; ProductClient products; Carts carts; Jwt jwt;
    final ObjectMapper mapper=new ObjectMapper();
    final String user=UUID.randomUUID().toString(),product=UUID.randomUUID().toString(),cart=UUID.randomUUID().toString();
    @BeforeEach void setup() {
        db=mock(JdbcTemplate.class); commands=mock(CartCommands.class); products=mock(ProductClient.class); jwt=mock(Jwt.class); when(jwt.getSubject()).thenReturn(user);
        PlatformTransactionManager tx=mock(PlatformTransactionManager.class); when(tx.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
        carts=spy(new Carts(db,mapper,commands,products,tx));
        when(commands.execute(anyString(),anyString(),anyString(),any(),any())).thenAnswer(call->((Supplier<ResponseEntity<?>>)call.getArgument(4)).get());
    }
    JsonNode add(int amount,long version) { return mapper.valueToTree(Map.of("productId",product,"quantity",amount,"expectedVersion",version)); }
    JsonNode patch(int amount,long version) { return mapper.valueToTree(Map.of("quantity",amount,"expectedVersion",version)); }
    Carts.CartRow row(long version) { return new Carts.CartRow(cart,version,"2026-10-23T00:00:00Z"); }
    Map<String,Object> item(int amount,long revision) { return Map.of("productId",product,"quantity",amount,"itemRevision",revision); }
    void state(long version,List<Map<String,Object>> items) {
        doReturn(row(version)).when(carts).cart(eq(user),anyBoolean()); doReturn(items).when(carts).items(any());
    }
    @Test void invalidQuantitiesIdsAndClientFieldsCannotReachDependencies() throws Exception {
        for(int amount:List.of(0,-1,1000)) assertThrows(ApiException.class,()->carts.add(add(amount,0),"k",jwt,null));
        for(String json:List.of("{\"productId\":\"bad\",\"quantity\":1,\"expectedVersion\":0}","{\"productId\":\""+product+"\",\"quantity\":1.5,\"expectedVersion\":0}","{\"productId\":\""+product+"\",\"quantity\":1,\"expectedVersion\":0,\"unitPrice\":\"1.00\"}"))
            assertThrows(ApiException.class,()->carts.add(mapper.readTree(json),"k",jwt,null));
        verifyNoInteractions(db,commands,products);
    }
    @Test void virtualEmptyCartIsStableAndNotPersistedByGetOrAbsentDelete() {
        doReturn(null).when(carts).cart(eq(user),anyBoolean());
        Map<String,Object> empty=carts.get(jwt); assertNull(empty.get("id")); assertEquals(0L,empty.get("version")); assertEquals(List.of(),empty.get("items"));
        ResponseEntity<?> result=carts.delete(product,0,"remove",jwt); assertEquals(empty,result.getBody());
        verify(db,never()).update(startsWith("INSERT INTO carts"),any(Object[].class)); verifyNoInteractions(products);
    }
    @Test void storedAddResultReplaysWithoutProductOrLocalMutation() {
        ResponseEntity<?> first=ResponseEntity.ok(Map.of("version",1)); JsonNode body=add(1,0);
        doReturn(first).when(commands).replay(user,"POST:/api/cart/items","key",body);
        assertSame(first,carts.add(body,"key",jwt,null)); verifyNoInteractions(db,products);
        verify(commands,never()).execute(anyString(),anyString(),anyString(),any(),any());
    }
    @Test void nonexistentAndOffSaleProductRejectBeforeCartWrite() {
        for(ApiException failure:List.of(ApiException.missing(),ApiException.conflict("PRODUCT_NOT_PURCHASABLE"),new ApiException(503,"DEPENDENCY_UNAVAILABLE","Unavailable"))) {
            doThrow(failure).when(products).validate(List.of(product),true,null);
            assertSame(failure,assertThrows(ApiException.class,()->carts.add(add(1,0),"key",jwt,null)));
        }
        verifyNoInteractions(db); verify(commands,never()).execute(anyString(),anyString(),anyString(),any(),any());
    }
    @Test void addRecoversConcurrentCommitWhenProductValidationThenFails() {
        JsonNode body=add(1,0); ResponseEntity<?> stored=ResponseEntity.ok(Map.of("version",1));
        doReturn(null,stored).when(commands).replay(user,"POST:/api/cart/items","overlap",body);
        doThrow(ApiException.conflict("PRODUCT_NOT_PURCHASABLE")).when(products).validate(List.of(product),true,null);
        assertSame(stored,carts.add(body,"overlap",jwt,null));
        verify(commands,times(2)).replay(user,"POST:/api/cart/items","overlap",body);
        verify(commands,never()).execute(anyString(),anyString(),anyString(),any(),any()); verifyNoInteractions(db);
    }
    @Test void patchRecoversConcurrentCommitAfterStaleVersionOrMissingItemPreRead() {
        JsonNode body=patch(2,1); String action="PATCH:/api/cart/items/"+product;
        for(boolean stale:List.of(true,false)) {
            String key=stale?"stale-overlap":"missing-overlap"; ResponseEntity<?> stored=ResponseEntity.ok(Map.of("version",2));
            doReturn(null,stored).when(commands).replay(user,action,key,body);
            state(stale?2:1,List.of());
            assertSame(stored,carts.patch(product,body,key,jwt,null));
            verify(commands,times(2)).replay(user,action,key,body);
        }
        verify(commands,never()).execute(anyString(),anyString(),anyString(),any(),any()); verifyNoInteractions(db,products);
    }
    @Test void patchRecoversConcurrentCommitWhenIncreaseProductValidationThenFails() {
        JsonNode body=patch(3,1); String action="PATCH:/api/cart/items/"+product; ResponseEntity<?> stored=ResponseEntity.ok(Map.of("version",2));
        state(1,List.of(item(1,1))); doReturn(null,stored).when(commands).replay(user,action,"increase-overlap",body);
        doThrow(new ApiException(503,"DEPENDENCY_UNAVAILABLE","Unavailable")).when(products).validate(List.of(product),true,null);
        assertSame(stored,carts.patch(product,body,"increase-overlap",jwt,null));
        verify(commands,times(2)).replay(user,action,"increase-overlap",body);
        verify(commands,never()).execute(anyString(),anyString(),anyString(),any(),any()); verifyNoInteractions(db);
    }
    @Test void addAccumulatesQuantityAndUsesNextCartVersionForRevision() {
        state(4,List.of(item(2,3)));
        carts.add(add(3,4),"add",jwt,null);
        verify(products).validate(List.of(product),true,null);
        verify(db).update(startsWith("INSERT INTO cart_items"),eq(cart),eq(product),eq(5),eq(5L));
        verify(db).update(startsWith("UPDATE carts SET version"),eq(5L),eq(cart));
    }
    @Test void additionBeyondQuantityOrItemLimitDoesNotMutateItems() {
        state(1,List.of(item(999,1))); assertThrows(ApiException.class,()->carts.add(add(1,1),"overflow",jwt,null));
        List<Map<String,Object>> hundred=new ArrayList<>(); for(int i=0;i<100;i++) hundred.add(Map.of("productId",UUID.randomUUID().toString(),"quantity",1,"itemRevision",1));
        state(1,hundred); assertThrows(ApiException.class,()->carts.add(add(1,1),"full",jwt,null));
        verify(db,never()).update(startsWith("INSERT INTO cart_items"),any(Object[].class)); verify(db,never()).update(startsWith("UPDATE carts SET version"),any(Object[].class));
    }
    @Test void offSaleItemCanDecreaseAndDeleteWithoutProductDependency() {
        state(5,List.of(item(4,5))); carts.patch(product,patch(2,5),"decrease",jwt,null);
        verify(db).update(startsWith("UPDATE cart_items SET quantity"),eq(2),eq(6L),eq(cart),eq(product));
        when(db.update("DELETE FROM cart_items WHERE cart_id=? AND product_id=?",cart,product)).thenReturn(1);
        carts.delete(product,5,"delete",jwt); verifyNoInteractions(products);
    }
    @Test void increaseChecksProductAndRejectsStaleVersionBeforeHttp() {
        state(3,List.of(item(2,3))); carts.patch(product,patch(4,3),"increase",jwt,null); verify(products).validate(List.of(product),true,null);
        clearInvocations(products); ApiException error=assertThrows(ApiException.class,()->carts.patch(product,patch(4,2),"stale",jwt,null)); assertEquals("VERSION_CONFLICT",error.code); verifyNoInteractions(products);
    }
    @Test void snapshotRejectsWrongVersionAndEmptyCartAndCapturesRevision() {
        state(3,List.of(item(2,3))); Map<String,Object> snapshot=carts.snapshot(user,3); assertEquals(3L,snapshot.get("cartVersion")); assertEquals(List.of(item(2,3)),snapshot.get("items"));
        assertEquals("CART_VERSION_MISMATCH",assertThrows(ApiException.class,()->carts.snapshot(user,2)).code);
        state(3,List.of()); assertEquals("CART_EMPTY",assertThrows(ApiException.class,()->carts.snapshot(user,3)).code);
        verifyNoInteractions(products);
    }
    @Test void accountIdentityIsPreservedByInternalSnapshotAndCheckoutCleanup() {
        String account="00000000001",order=UUID.randomUUID().toString();
        doReturn(row(3)).when(carts).cart(eq(account),anyBoolean()); doReturn(List.of(item(2,3))).when(carts).items(any());
        Map<String,Object> snapshot=carts.snapshot(account,3);
        assertEquals(account,snapshot.get("userId")); assertEquals(3L,snapshot.get("cartVersion"));
        JsonNode body=mapper.valueToTree(Map.of("orderId",order,"items",List.of(item(2,3))));
        String hash=Fingerprint.hash(account,"checkout-cleanup",carts.cleanupBody(body));
        Map<String,Object> pending=new HashMap<>(); pending.put("request_hash",hash); pending.put("resulting_cart_version",null);
        when(db.queryForMap("SELECT * FROM checkout_cleanups WHERE order_id=? FOR UPDATE",order)).thenReturn(pending);
        Map<?,?> cleaned=(Map<?,?>)carts.cleanup(account,body,"account-cleanup").getBody();
        assertEquals(List.of(product),cleaned.get("removedProductIds")); assertEquals(4L,cleaned.get("cartVersion"));
        verify(db).update(startsWith("INSERT INTO checkout_cleanups"),eq(order),eq(account),eq(hash));
        verifyNoInteractions(products);
    }
    @Test void malformedAccountPathsFailBeforeTransactionsOrDependencies() {
        for(String invalid:List.of("../user","UPPER","a/b","a".repeat(33))) {
            assertThrows(ApiException.class,()->carts.snapshot(invalid,0));
            assertThrows(ApiException.class,()->carts.cleanup(invalid,mapper.createObjectNode(),"invalid-account"));
        }
        verifyNoInteractions(db,commands,products);
    }
    @Test void cleanupNormalizesOrderOfItemsAndRejectsDuplicateOrForgedRevisions() {
        String order=UUID.randomUUID().toString(),other=UUID.randomUUID().toString(); Map<String,Object> a=item(2,1),b=Map.of("productId",other,"quantity",1,"itemRevision",2);
        assertEquals(carts.cleanupBody(mapper.valueToTree(Map.of("orderId",order,"items",List.of(a,b)))),carts.cleanupBody(mapper.valueToTree(Map.of("orderId",order,"items",List.of(b,a)))));
        assertThrows(ApiException.class,()->carts.cleanupBody(mapper.valueToTree(Map.of("orderId",order,"items",List.of(a,a)))));
        assertThrows(ApiException.class,()->carts.cleanupBody(mapper.valueToTree(Map.of("orderId",order,"items",List.of(item(1,0))))));
        verifyNoInteractions(db,products);
    }
    @Test void cleanupSkipsChangedAndAbaReaddedItemsAndRemovesOnlyExactSnapshot() {
        String order=UUID.randomUUID().toString(); JsonNode body=mapper.valueToTree(Map.of("orderId",order,"items",List.of(item(2,1))));
        String hash=Fingerprint.hash(user,"checkout-cleanup",carts.cleanupBody(body)); Map<String,Object> pending=new HashMap<>(); pending.put("request_hash",hash); pending.put("resulting_cart_version",null);
        when(db.queryForMap("SELECT * FROM checkout_cleanups WHERE order_id=? FOR UPDATE",order)).thenReturn(pending);
        state(3,List.of(item(2,3))); Map<?,?> skipped=(Map<?,?>)carts.cleanup(user,body,"aba").getBody(); assertEquals(List.of(product),skipped.get("skippedProductIds")); assertEquals(3L,skipped.get("cartVersion"));
        verify(db,never()).update("DELETE FROM cart_items WHERE cart_id=? AND product_id=?",cart,product);
        state(3,List.of(item(2,1))); Map<?,?> removed=(Map<?,?>)carts.cleanup(user,body,"exact").getBody(); assertEquals(List.of(product),removed.get("removedProductIds")); assertEquals(4L,removed.get("cartVersion"));
        verify(db).update("DELETE FROM cart_items WHERE cart_id=? AND product_id=?",cart,product); verifyNoInteractions(products);
    }
    @Test void cleanupReplaysStoredOrderResultAndRejectsChangedOrderBody() {
        String order=UUID.randomUUID().toString(); JsonNode body=mapper.valueToTree(Map.of("orderId",order,"items",List.of(item(2,1))));
        String hash=Fingerprint.hash(user,"checkout-cleanup",carts.cleanupBody(body));
        Map<String,Object> stored=Map.of("request_hash",hash,"resulting_cart_version",2L,"removed_json","[\""+product+"\"]","skipped_json","[]");
        when(db.queryForMap("SELECT * FROM checkout_cleanups WHERE order_id=? FOR UPDATE",order)).thenReturn(stored);
        Map<?,?> result=(Map<?,?>)carts.cleanup(user,body,"different-key").getBody(); assertEquals(2L,result.get("cartVersion"));
        verify(carts,never()).cart(anyString(),anyBoolean());
        JsonNode changed=mapper.valueToTree(Map.of("orderId",order,"items",List.of(item(3,1))));
        assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->carts.cleanup(user,changed,"changed")).code);
    }
}
