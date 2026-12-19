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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenordertest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000"})
class HiddenOrderTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void createReservesStockAndIsIdempotent() throws Exception {
        String sku = api.newSku(10);
        String rid = Api.id();
        Api.Res a = api.order("u1", rid, sku, 3, 9900);
        assertThat(a.status()).isEqualTo(201);
        assertThat(a.<String>at("$.status")).isEqualTo("CREATED");
        assertThat(a.num("$.amountCents")).isEqualTo(9900);
        Api.Res b = api.order("u1", rid, sku, 3, 9900);
        assertThat(b.status()).isEqualTo(200);
        assertThat(b.<String>at("$.orderNo")).isEqualTo(a.<String>at("$.orderNo"));
        assertThat(api.stock(sku).num("$.available")).isEqualTo(7);
        assertThat(api.stock(sku).num("$.reserved")).isEqualTo(3);
        Api.Res c = api.order("u1", rid, sku, 2, 9900);
        assertThat(c.status()).isEqualTo(409);
        assertThat(c.<String>at("$.code")).isEqualTo("REQUEST_CONFLICT");
    }

    @Test
    void outOfStockLeavesNothingBehind() throws Exception {
        String sku = api.newSku(1);
        String rid = Api.id();
        Api.Res a = api.order("u2", rid, sku, 2, 100);
        assertThat(a.status()).isEqualTo(409);
        assertThat(a.<String>at("$.code")).isEqualTo("OUT_OF_STOCK");
        api.in(sku, Api.id(), 1);
        assertThat(api.order("u2", rid, sku, 2, 100).status()).isEqualTo(201);
        assertThat(api.flows(sku, "RESERVE")).isEqualTo(1);
    }

    @Test
    void cancelReleasesOnce() throws Exception {
        String sku = api.newSku(5);
        String no = api.newOrder(sku, 2, 100);
        assertThat(api.cancel(no).<String>at("$.status")).isEqualTo("CANCELLED");
        assertThat(api.cancel(no).status()).isEqualTo(200);
        assertThat(api.stock(sku).num("$.available")).isEqualTo(5);
        assertThat(api.stock(sku).num("$.reserved")).isZero();
        assertThat(api.flows(sku, "RELEASE")).isEqualTo(1);
        assertThat(api.pay(no, "ALIPAY").status()).isEqualTo(409);
    }

    @Test
    void badRequests() throws Exception {
        String sku = api.newSku(5);
        assertThat(api.order("u", Api.id(), sku, 0, 100).status()).isEqualTo(400);
        assertThat(api.call("POST", "/api/orders", "{\"requestId\":\"r\",\"sku\":\"" + sku + "\",\"quantity\":1,\"amountCents\":1}").status()).isEqualTo(400);
        assertThat(api.getOrder("O-none").status()).isEqualTo(404);
    }

    @Test
    void neverOversellsUnderLoad() throws Exception {
        String sku = api.newSku(100);
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < 300; i++) {
            tasks.add(() -> api.order("u-" + Api.id(), Api.id(), sku, 1, 100).status());
        }
        List<Integer> st = Api.together(tasks);
        assertThat(st).containsOnly(201, 409);
        assertThat(st.stream().filter(x -> x == 201).count()).isEqualTo(100);
        assertThat(api.stock(sku).num("$.available")).isZero();
        assertThat(api.stock(sku).num("$.reserved")).isEqualTo(100);
    }

    @Test
    void sameRequestSubmittedTogetherMakesOneOrder() throws Exception {
        for (int round = 0; round < 8; round++) {
            String sku = api.newSku(50);
            String rid = Api.id();
            String user = "u-" + Api.id();
            List<Callable<Api.Res>> tasks = new ArrayList<>();
            for (int i = 0; i < 16; i++) {
                tasks.add(() -> api.order(user, rid, sku, 1, 100));
            }
            List<Api.Res> rs = Api.together(tasks);
            assertThat(rs).extracting(Api.Res::status).containsOnly(200, 201);
            assertThat(rs.stream().filter(r -> r.status() == 201).count()).isEqualTo(1);
            assertThat(rs.stream().map(r -> r.<String>at("$.orderNo")).distinct().count()).isEqualTo(1);
            assertThat(api.stock(sku).num("$.reserved")).isEqualTo(1);
            assertThat(api.flows(sku, "RESERVE")).isEqualTo(1);
        }
    }

}
