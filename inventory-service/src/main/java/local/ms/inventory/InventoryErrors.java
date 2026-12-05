package local.ms.inventory;

import jakarta.servlet.http.HttpServletRequest;
import local.ms.support.Errors;
import org.springframework.core.annotation.Order;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@Order(-10)
@RestControllerAdvice(basePackageClasses=Inventory.class)
public class InventoryErrors {
    @ExceptionHandler(PessimisticLockingFailureException.class)
    ResponseEntity<?> busy(HttpServletRequest request) {
        return ResponseEntity.status(503).body(Errors.body(request,503,"STOCK_BUSY","Inventory is busy; retry the same request"));
    }
}
