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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenratelimittest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000", "payment.rate-limit.permits=5", "payment.rate-limit.window=2s"})
class HiddenRateLimitTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void burstIsCappedPerUserWithRetryAfter() throws Exception {
        String sku = api.newSku(1000);
        String user = "u-" + Api.id();
        List<Callable<Api.Res>> tasks = new ArrayList<>();
        for (int i = 0; i < 40; i++) {
            tasks.add(() -> api.order(user, Api.id(), sku, 1, 100));
        }
        List<Api.Res> rs = Api.together(tasks);
        assertThat(rs).extracting(Api.Res::status).containsOnly(201, 429);
        assertThat(rs.stream().filter(r -> r.status() == 201).count()).isEqualTo(5);
        Api.Res limited = rs.stream().filter(r -> r.status() == 429).findFirst().orElseThrow();
        assertThat(limited.<String>at("$.code")).isEqualTo("RATE_LIMITED");
        assertThat(Integer.parseInt(limited.raw().headers().firstValue("Retry-After").orElseThrow())).isBetween(1, 2);
        assertThat(api.order("u-" + Api.id(), Api.id(), sku, 1, 100).status()).isEqualTo(201);
        assertThat(api.stock(sku).num("$.reserved")).isEqualTo(6);
    }

    @Test
    void theWindowSlidesAndRejectedRequestsDoNotCount() throws Exception {
        String sku = api.newSku(1000);
        String user = "u-" + Api.id();
        long t0 = System.nanoTime();
        assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(201);
        until(t0, 1300);
        for (int i = 0; i < 4; i++) {
            assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(201);
        }
        for (int i = 0; i < 5; i++) {
            assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(429);
        }
        until(t0, 2400);
        assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(201);
        assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(429);
        until(t0, 3900);
        assertThat(api.order(user, Api.id(), sku, 1, 100).status()).isEqualTo(201);
    }

    private static void until(long t0, long ms) throws InterruptedException {
        long left = ms - (System.nanoTime() - t0) / 1_000_000;
        if (left > 0) {
            Thread.sleep(left);
        }
    }

}
