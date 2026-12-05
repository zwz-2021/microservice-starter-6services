package local.ms.inventory;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication(scanBasePackages={"local.ms.inventory","local.ms.support"})
public class InventoryApplication {
    public static void main(String[] args) { SpringApplication.run(InventoryApplication.class,args); }
}
