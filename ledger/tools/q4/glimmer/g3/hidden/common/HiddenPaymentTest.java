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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenpaymenttest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000"})
class HiddenPaymentTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void successfulCallbackPaysTheOrderAndDeductsStock() throws Exception {
        String sku = api.newSku(5);
        String order = api.newOrder(sku, 2, 10000);
        Api.Res p = api.pay(order, "ALIPAY");
        assertThat(p.status()).isEqualTo(201);
        assertThat(p.<String>at("$.status")).isEqualTo("PENDING");
        assertThat(p.num("$.amountCents")).isEqualTo(10000);
        assertThat(p.num("$.feeCents")).isEqualTo(60);
        String no = p.at("$.paymentNo");
        assertThat(api.callback(no, "T1", "SUCCESS", 10000).<String>at("$.status")).isEqualTo("SUCCESS");
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("PAID");
        assertThat(api.stock(sku).num("$.available")).isEqualTo(3);
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.cancel(order).status()).isEqualTo(409);
    }

    @Test
    void feesByChannel() throws Exception {
        String sku = api.newSku(100);
        Object[][] cases = {{"ALIPAY", 1L, 0L}, {"ALIPAY", 84L, 1L}, {"WECHAT", 1L, 1L}, {"WECHAT", 9999L, 60L}, {"BANK_CARD", 100L, 10L}, {"BANK_CARD", 1_000_000L, 2500L}, {"BANK_CARD", 100_000L, 500L}};
        for (Object[] c : cases) {
            assertThat(api.pay(api.newOrder(sku, 1, (Long) c[1]), (String) c[0]).num("$.feeCents")).as("%s %s", c[0], c[1]).isEqualTo(c[2]);
        }
        Api.Res r = api.pay(api.newOrder(sku, 1, 100), "CASH");
        assertThat(r.status()).isEqualTo(422);
        assertThat(r.<String>at("$.code")).isEqualTo("UNKNOWN_CHANNEL");
    }

    @Test
    void forgedOrWrongCallbacksChangeNothing() throws Exception {
        String sku = api.newSku(5);
        String order = api.newOrder(sku, 1, 100);
        String no = api.newPayment(order);
        assertThat(api.callback(no, "T", "SUCCESS", 100, "00").status()).isEqualTo(401);
        Api.Res r = api.callback(no, "T", "SUCCESS", 1);
        assertThat(r.status()).isEqualTo(422);
        assertThat(r.<String>at("$.code")).isEqualTo("AMOUNT_MISMATCH");
        assertThat(api.getPayment(no).<String>at("$.status")).isEqualTo("PENDING");
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("CREATED");
    }

    @Test
    void repeatedCallbacksTakeEffectOnce() throws Exception {
        for (int round = 0; round < 8; round++) {
            String sku = api.newSku(10);
            String order = api.newOrder(sku, 3, 100);
            String no = api.newPayment(order);
            List<Callable<Integer>> tasks = new ArrayList<>();
            for (int i = 0; i < 16; i++) {
                tasks.add(() -> api.callback(no, "T-" + no, "SUCCESS", 100).status());
            }
            assertThat(Api.together(tasks)).containsOnly(200);
            assertThat(api.getPayment(no).<String>at("$.status")).isEqualTo("SUCCESS");
            assertThat(api.stock(sku).num("$.available")).isEqualTo(7);
            assertThat(api.stock(sku).num("$.reserved")).isZero();
            assertThat(api.flows(sku, "DEDUCT")).isEqualTo(1);
        }
    }

    @Test
    void failedPaymentCanBePaidAgainAndAResultIsFinal() throws Exception {
        String sku = api.newSku(5);
        String order = api.newOrder(sku, 1, 100);
        String a = api.newPayment(order);
        assertThat(api.callback(a, "T1", "FAILED", 100).<String>at("$.status")).isEqualTo("FAILED");
        assertThat(api.callback(a, "T1", "SUCCESS", 100).<String>at("$.status")).isEqualTo("FAILED");
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("CREATED");
        String b = api.newPayment(order);
        api.callback(b, "T2", "SUCCESS", 100);
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("PAID");
    }

    @Test
    void secondSuccessfulPaymentIsRefunded() throws Exception {
        String sku = api.newSku(5);
        String order = api.newOrder(sku, 1, 100);
        String a = api.newPayment(order);
        String b = api.newPayment(order);
        api.callback(a, "T1", "SUCCESS", 100);
        assertThat(api.callback(b, "T2", "SUCCESS", 100).<String>at("$.status")).isEqualTo("REFUNDING");
        assertThat(api.getPayment(a).<String>at("$.status")).isEqualTo("SUCCESS");
        assertThat(api.flows(sku, "DEDUCT")).isEqualTo(1);
    }

    @Test
    void cancelRacingWithPaymentStaysConsistent() throws Exception {
        int n = 60;
        String sku = api.newSku(n);
        List<String> orders = new ArrayList<>();
        List<String> payments = new ArrayList<>();
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            String order = api.newOrder(sku, 1, 100);
            String payment = api.newPayment(order);
            orders.add(order);
            payments.add(payment);
            tasks.add(() -> api.cancel(order).status());
            tasks.add(() -> api.callback(payment, "T-" + payment, "SUCCESS", 100).status());
        }
        assertThat(Api.together(tasks)).containsOnly(200, 409);
        int paid = 0;
        for (int i = 0; i < n; i++) {
            String os = api.getOrder(orders.get(i)).at("$.status");
            String ps = api.getPayment(payments.get(i)).at("$.status");
            assertThat(os + "/" + ps).isIn("PAID/SUCCESS", "CANCELLED/REFUNDING");
            paid += os.equals("PAID") ? 1 : 0;
        }
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.stock(sku).num("$.available")).isEqualTo(n - paid);
        assertThat(api.flows(sku, "DEDUCT")).isEqualTo(paid);
        assertThat(api.flows(sku, "RELEASE")).isEqualTo(n - paid);
    }

}
