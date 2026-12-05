package local.ms.support;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class ErrorsTest {
    @RestController
    static class Endpoint {
        @PostMapping("/probe") Map<String,Object> post(@RequestBody JsonNode body) { return Map.of("accepted",true); }
    }
    final MockMvc mvc=MockMvcBuilders.standaloneSetup(new Endpoint()).setControllerAdvice(new Errors()).build();

    @Test void unsupportedContentTypeIsClientError() throws Exception {
        mvc.perform(post("/probe").contentType(MediaType.TEXT_PLAIN).content("{}"))
            .andExpect(status().isUnsupportedMediaType()).andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }
    @Test void unsupportedMethodPreservesAllowHeader() throws Exception {
        mvc.perform(delete("/probe")).andExpect(status().isMethodNotAllowed())
            .andExpect(header().string("Allow","POST")).andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }
    @Test void unsupportedAcceptIsClientError() throws Exception {
        mvc.perform(post("/probe").contentType(MediaType.APPLICATION_JSON).accept(MediaType.TEXT_PLAIN).content("{}"))
            .andExpect(status().isNotAcceptable()).andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }
}
