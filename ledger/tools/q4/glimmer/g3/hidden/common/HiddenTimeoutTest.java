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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddentimeouttest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000", "payment.order-ttl=1s", "payment.close-interval=200ms"})
class HiddenTimeoutTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void unpaidOrdersAreClosedAndLatePaymentsRefunded() throws Exception {
        String sku = api.newSku(5);
        String late = api.newOrder(sku, 2, 100);
        String latePay = api.newPayment(late);
        String paid = api.newOrder(sku, 1, 100);
        api.callback(api.newPayment(paid), "T", "SUCCESS", 100);
        long end = System.nanoTime() + 15_000_000_000L;
        while (!"CLOSED".equals(api.getOrder(late).<String>at("$.status")) && System.nanoTime() < end) {
            Thread.sleep(100);
        }
        assertThat(api.getOrder(late).<String>at("$.status")).isEqualTo("CLOSED");
        assertThat(api.getOrder(paid).<String>at("$.status")).isEqualTo("PAID");
        assertThat(api.stock(sku).num("$.available")).isEqualTo(4);
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.callback(latePay, "T2", "SUCCESS", 100).<String>at("$.status")).isEqualTo("REFUNDING");
        assertThat(api.getOrder(late).<String>at("$.status")).isEqualTo("CLOSED");
        assertThat(api.stock(sku).num("$.available")).isEqualTo(4);
        assertThat(api.flows(sku, "RELEASE")).isEqualTo(1);
    }

    @Test
    void paymentsRacingWithTheTimeoutStayConsistent() throws Exception {
        int n = 40;
        String sku = api.newSku(n);
        List<String> orders = new ArrayList<>();
        List<String> payments = new ArrayList<>();
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            String order = api.newOrder(sku, 1, 100);
            String payment = api.newPayment(order);
            orders.add(order);
            payments.add(payment);
            int delay = 700 + i * 20;
            tasks.add(() -> {
                Thread.sleep(delay);
                return api.callback(payment, "T-" + payment, "SUCCESS", 100).status();
            });
        }
        assertThat(Api.together(tasks)).containsOnly(200);
        Thread.sleep(2500);
        int paid = 0;
        for (int i = 0; i < n; i++) {
            String os = api.getOrder(orders.get(i)).at("$.status");
            String ps = api.getPayment(payments.get(i)).at("$.status");
            assertThat(os + "/" + ps).isIn("PAID/SUCCESS", "CLOSED/REFUNDING");
            paid += os.equals("PAID") ? 1 : 0;
        }
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.stock(sku).num("$.available")).isEqualTo(n - paid);
    }

}
