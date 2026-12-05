package local.ms.user;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
@SpringBootApplication(scanBasePackages={"local.ms.user","local.ms.support"})
public class UserApplication {
    public static void main(String[] args) { SpringApplication.run(UserApplication.class,args); }
}
