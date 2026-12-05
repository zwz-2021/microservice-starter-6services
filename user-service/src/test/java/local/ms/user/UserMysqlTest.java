package local.ms.user;

import java.sql.DriverManager;
import java.util.TimeZone;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import static org.junit.jupiter.api.Assertions.*;

/** Real JDBC mapping without fixtures or database writes. */
@EnabledIfEnvironmentVariable(named="USER_IT_DB_URL",matches=".+")
class UserMysqlTest {
    @Test void userCreationTimePreservesUtcMicrosecondsAcrossJvmTimeZones() throws Exception {
        TimeZone previous=TimeZone.getDefault();
        try {
            for(String zone:new String[]{"UTC","Asia/Shanghai","America/Los_Angeles"}) {
                TimeZone.setDefault(TimeZone.getTimeZone(zone));
                try(var connection=DriverManager.getConnection(System.getenv("USER_IT_DB_URL"),System.getenv("USER_IT_DB_USER"),System.getenv("USER_IT_DB_PASSWORD"));
                    var statement=connection.createStatement();
                    var row=statement.executeQuery("SELECT '11111111-1111-4111-8111-111111111111' id, 'clock_test' username, 'ACTIVE' status, 'USER' roles, 0 version, CAST('2026-11-02 01:02:03.123456' AS DATETIME(6)) created_at")) {
                    assertTrue(row.next());
                    assertEquals("2026-11-02T01:02:03.123456Z",Users.dto(row).get("createdAt"),zone);
                }
            }
        } finally { TimeZone.setDefault(previous); }
    }
}
