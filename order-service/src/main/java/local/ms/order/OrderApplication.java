package local.ms.order;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;
@EnableScheduling
@SpringBootApplication(scanBasePackages={"local.ms.order","local.ms.support"})
public class OrderApplication {
    public static void main(String[] args) { SpringApplication.run(OrderApplication.class,args); }
}
