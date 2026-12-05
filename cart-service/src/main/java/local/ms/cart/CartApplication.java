package local.ms.cart;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication(scanBasePackages={"local.ms.cart","local.ms.support"})
public class CartApplication {
    public static void main(String[] args) { SpringApplication.run(CartApplication.class,args); }
}
