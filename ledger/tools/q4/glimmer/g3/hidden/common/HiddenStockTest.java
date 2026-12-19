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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddenstocktest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000"})
class HiddenStockTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Test
    void inAndOutAreIdempotentAndRecorded() throws Exception {
        String sku = api.newSku(10);
        String rid = Api.id();
        assertThat(api.in(sku, rid, 5).num("$.available")).isEqualTo(15);
        assertThat(api.in(sku, rid, 5).num("$.available")).isEqualTo(15);
        String oid = Api.id();
        assertThat(api.out(sku, oid, 4).num("$.available")).isEqualTo(11);
        assertThat(api.out(sku, oid, 4).num("$.available")).isEqualTo(11);
        assertThat(api.flows(sku, "IN")).isEqualTo(2);
        assertThat(api.flows(sku, "OUT")).isEqualTo(1);
    }

    @Test
    void outCannotGoBelowZeroAndAFailedOutCanBeRetried() throws Exception {
        String sku = api.newSku(3);
        String rid = Api.id();
        Api.Res r = api.out(sku, rid, 4);
        assertThat(r.status()).isEqualTo(409);
        assertThat(r.<String>at("$.code")).isEqualTo("OUT_OF_STOCK");
        api.in(sku, Api.id(), 1);
        assertThat(api.out(sku, rid, 4).status()).isEqualTo(200);
        assertThat(api.stock(sku).num("$.available")).isZero();
    }

    @Test
    void badInputAndUnknownSku() throws Exception {
        assertThat(api.in("SKU-x", Api.id(), 0).status()).isEqualTo(400);
        assertThat(api.call("POST", "/api/stock/SKU-x/in", "{\"quantity\":1}").status()).isEqualTo(400);
        Api.Res r = api.stock("SKU-none-" + Api.id());
        assertThat(r.status()).isEqualTo(404);
        assertThat(r.<String>at("$.code")).isEqualTo("SKU_NOT_FOUND");
    }

    @Test
    void concurrentFirstStockInLosesNothing() throws Exception {
        for (int round = 0; round < 5; round++) {
            String sku = "SKU-" + Api.id();
            List<Callable<Integer>> tasks = new ArrayList<>();
            for (int i = 0; i < 30; i++) {
                tasks.add(() -> api.in(sku, Api.id(), 2).status());
            }
            assertThat(Api.together(tasks)).containsOnly(200);
            assertThat(api.stock(sku).num("$.available")).isEqualTo(60);
        }
    }

    @Test
    void concurrentOutNeverOversells() throws Exception {
        String sku = api.newSku(50);
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < 120; i++) {
            tasks.add(() -> api.out(sku, Api.id(), 1).status());
        }
        List<Integer> st = Api.together(tasks);
        assertThat(st).containsOnly(200, 409);
        assertThat(st.stream().filter(x -> x == 200).count()).isEqualTo(50);
        assertThat(api.stock(sku).num("$.available")).isZero();
        assertThat(api.flows(sku, "OUT")).isEqualTo(50);
    }

}
