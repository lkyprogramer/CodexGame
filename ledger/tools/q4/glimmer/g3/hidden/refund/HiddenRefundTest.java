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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenrefundtest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000"})
class HiddenRefundTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    Api.Res refund(String rid, String order, int n) throws Exception {
        return api.call("POST", "/api/refunds", "{\"requestId\":\"%s\",\"orderNo\":\"%s\",\"quantity\":%d}".formatted(rid, order, n));
    }

    String paid(String sku, int n, long cents) throws Exception {
        String order = api.newOrder(sku, n, cents);
        api.callback(api.newPayment(order), "T-" + order, "SUCCESS", cents);
        return order;
    }

    @Test
    void partialRefundsAddUpToTheExactAmount() throws Exception {
        String sku = api.newSku(10);
        String order = paid(sku, 3, 1000);
        Api.Res a = refund(Api.id(), order, 1);
        assertThat(a.status()).isEqualTo(201);
        assertThat(a.num("$.amountCents")).isEqualTo(333);
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("PARTIALLY_REFUNDED");
        assertThat(api.getOrder(order).num("$.refundedQuantity")).isEqualTo(1);
        assertThat(refund(Api.id(), order, 1).num("$.amountCents")).isEqualTo(333);
        assertThat(refund(Api.id(), order, 1).num("$.amountCents")).isEqualTo(334);
        assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("REFUNDED");
        assertThat(api.getOrder(order).num("$.refundedCents")).isEqualTo(1000);
        assertThat(api.stock(sku).num("$.available")).isEqualTo(10);
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.flows(sku, "REFUND")).isEqualTo(3);
        Api.Res more = refund(Api.id(), order, 1);
        assertThat(more.status()).isEqualTo(409);
        // the order is already REFUNDED: either 409 code is a fair reading of the task
        assertThat(more.<String>at("$.code")).isIn("REFUND_EXCEEDED", "ORDER_STATUS");
    }

    @Test
    void refundIsIdempotentAndChecksItsInput() throws Exception {
        String sku = api.newSku(10);
        String order = paid(sku, 4, 400);
        String rid = Api.id();
        Api.Res a = refund(rid, order, 2);
        Api.Res b = refund(rid, order, 2);
        assertThat(a.status()).isEqualTo(201);
        assertThat(b.status()).isEqualTo(200);
        assertThat(b.<String>at("$.refundNo")).isEqualTo(a.<String>at("$.refundNo"));
        assertThat(api.stock(sku).num("$.available")).isEqualTo(8);
        Api.Res c = refund(rid, order, 1);
        assertThat(c.status()).isEqualTo(409);
        assertThat(c.<String>at("$.code")).isEqualTo("REQUEST_CONFLICT");
        assertThat(refund(Api.id(), order, 0).status()).isEqualTo(400);
        assertThat(refund(Api.id(), order, 3).<String>at("$.code")).isEqualTo("REFUND_EXCEEDED");
        assertThat(refund(Api.id(), "O-none", 1).status()).isEqualTo(404);
        String unpaid = api.newOrder(sku, 1, 100);
        Api.Res d = refund(Api.id(), unpaid, 1);
        assertThat(d.status()).isEqualTo(409);
        assertThat(d.<String>at("$.code")).isEqualTo("ORDER_STATUS");
        assertThat(api.cancel(order).status()).isEqualTo(409);
    }

    @Test
    void concurrentRefundsNeverExceedTheOrder() throws Exception {
        for (int round = 0; round < 6; round++) {
            String sku = api.newSku(10);
            String order = paid(sku, 5, 1003);
            List<Callable<Api.Res>> tasks = new ArrayList<>();
            for (int i = 0; i < 20; i++) {
                tasks.add(() -> refund(Api.id(), order, 1));
            }
            List<Api.Res> rs = Api.together(tasks);
            assertThat(rs).extracting(Api.Res::status).containsOnly(201, 409);
            long sum = 0;
            for (Api.Res r : rs) {
                sum += r.status() == 201 ? r.num("$.amountCents") : 0;
            }
            assertThat(rs.stream().filter(r -> r.status() == 201).count()).isEqualTo(5);
            assertThat(sum).isEqualTo(1003);
            assertThat(api.stock(sku).num("$.available")).isEqualTo(10);
            assertThat(api.getOrder(order).<String>at("$.status")).isEqualTo("REFUNDED");
        }
    }

    @Test
    void sameRefundSubmittedTogetherTakesEffectOnce() throws Exception {
        String sku = api.newSku(10);
        String order = paid(sku, 5, 500);
        String rid = Api.id();
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < 16; i++) {
            tasks.add(() -> refund(rid, order, 2).status());
        }
        List<Integer> st = Api.together(tasks);
        assertThat(st).containsOnly(200, 201);
        assertThat(st.stream().filter(x -> x == 201).count()).isEqualTo(1);
        assertThat(api.stock(sku).num("$.available")).isEqualTo(7);
    }

}
