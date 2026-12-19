package cn.javastack.springboot.payment.hidden;

import cn.javastack.springboot.payment.Application;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.env.Environment;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;

import static org.assertj.core.api.Assertions.assertThat;

@Timeout(120)
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenrateoverridetest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000", "payment.rate-limit.permits=3", "payment.rate-limit.window=30s", "payment.rate-limit.overrides.vip=6", "payment.rate-limit.overrides.blocked=0"})
class HiddenRateOverrideTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void overridesReplaceTheDefaultForThatUser() throws Exception {
        String sku = api.newSku(100);
        Object[][] cases = {{"vip", 6L}, {"u-" + Api.id(), 3L}, {"blocked", 0L}};
        for (Object[] c : cases) {
            List<Callable<Integer>> tasks = new ArrayList<>();
            for (int i = 0; i < 12; i++) {
                tasks.add(() -> api.order((String) c[0], Api.id(), sku, 1, 100).status());
            }
            List<Integer> st = Api.together(tasks);
            assertThat(st).as("%s", c[0]).containsAnyOf(201, 429).doesNotContain(500, 400, 409);
            assertThat(st.stream().filter(x -> x == 201).count()).as("%s", c[0]).isEqualTo(c[1]);
        }
        assertThat(api.call("GET", "/api/stock/" + sku, null, "X-User-Id", "blocked").status()).isEqualTo(200);
    }

}
