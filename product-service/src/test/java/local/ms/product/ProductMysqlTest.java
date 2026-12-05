package local.ms.product;

import java.sql.DriverManager;
import java.util.TimeZone;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import static org.junit.jupiter.api.Assertions.*;

/** Real JDBC mapping without fixtures or database writes. */
@EnabledIfEnvironmentVariable(named="PRODUCT_IT_DB_URL",matches=".+")
class ProductMysqlTest {
    @Test void catalogTimesPreserveUtcMicrosecondsAcrossJvmTimeZones() throws Exception {
        TimeZone previous=TimeZone.getDefault();
        try {
            for(String zone:new String[]{"UTC","Asia/Shanghai","America/Los_Angeles"}) {
                TimeZone.setDefault(TimeZone.getTimeZone(zone));
                try(var connection=DriverManager.getConnection(System.getenv("PRODUCT_IT_DB_URL"),System.getenv("PRODUCT_IT_DB_USER"),System.getenv("PRODUCT_IT_DB_PASSWORD"));
                    var statement=connection.createStatement();
                    var row=statement.executeQuery("SELECT '11111111-1111-4111-8111-111111111111' id, 'clock test' name, '' description, 'CNY' currency, 'ON_SALE' status, 1.00 unit_price, 0 version, CAST('2026-11-02 01:02:03.123456' AS DATETIME(6)) created_at, CAST('2026-11-02 02:03:04.654321' AS DATETIME(6)) updated_at")) {
                    assertTrue(row.next()); var product=Products.dto(row);
                    assertEquals("2026-11-02T01:02:03.123456Z",product.get("createdAt"),zone);
                    assertEquals("2026-11-02T02:03:04.654321Z",product.get("updatedAt"),zone);
                }
            }
        } finally { TimeZone.setDefault(previous); }
    }
}
