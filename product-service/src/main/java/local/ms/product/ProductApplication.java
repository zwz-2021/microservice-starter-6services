package local.ms.product;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication(scanBasePackages={"local.ms.product","local.ms.support"})
public class ProductApplication {
    public static void main(String[] args) { SpringApplication.run(ProductApplication.class,args); }
}
