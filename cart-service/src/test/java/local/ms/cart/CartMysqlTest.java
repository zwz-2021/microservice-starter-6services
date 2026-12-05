package local.ms.cart;

import java.sql.DriverManager;
import java.util.TimeZone;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import static org.junit.jupiter.api.Assertions.*;

/** Real JDBC mapping without fixtures or database writes. */
@EnabledIfEnvironmentVariable(named="CART_IT_DB_URL",matches=".+")
class CartMysqlTest {
    @Test void cartTimePreservesUtcMicrosecondsAcrossJvmTimeZones() throws Exception {
        TimeZone previous=TimeZone.getDefault();
        try {
            for(String zone:new String[]{"UTC","Asia/Shanghai","America/Los_Angeles"}) {
                TimeZone.setDefault(TimeZone.getTimeZone(zone));
                try(var connection=DriverManager.getConnection(System.getenv("CART_IT_DB_URL"),System.getenv("CART_IT_DB_USER"),System.getenv("CART_IT_DB_PASSWORD"));
                    var statement=connection.createStatement();
                    var row=statement.executeQuery("SELECT CAST('2026-11-02 01:02:03.123456' AS DATETIME(6)) updated_at")) {
                    assertTrue(row.next());
                    assertEquals("2026-11-02T01:02:03.123456Z",Carts.timestamp(row,"updated_at"),zone);
                }
            }
        } finally { TimeZone.setDefault(previous); }
    }
}
