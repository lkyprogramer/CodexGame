package cn.javastack.springboot.payment.hidden;

import cn.javastack.springboot.payment.Application;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.env.Environment;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;

import static org.assertj.core.api.Assertions.assertThat;

@Timeout(120)
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "spring.datasource.url=jdbc:h2:mem:notify;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000",
        "payment.notify.interval=100ms", "payment.notify.backoff=100ms", "payment.notify.max-attempts=4"})
class HiddenNotifyTest {

    record Hit(String eventId, String type, String orderNo) {
    }

    static final List<Hit> HITS = Collections.synchronizedList(new ArrayList<>());
    static final Map<String, Integer> FAIL_FIRST = new ConcurrentHashMap<>();
    static HttpServer server;

    @DynamicPropertySource
    static void props(DynamicPropertyRegistry registry) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext("/notify", x -> {
            Api.Res r = new Api.Res(0, new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8), null);
            Hit h = new Hit(String.valueOf((Object) r.at("$.eventId")), r.at("$.type"), r.at("$.orderNo"));
            HITS.add(h);
            boolean fail = FAIL_FIRST.merge(h.orderNo(), -1, Integer::sum) >= 0;
            x.sendResponseHeaders(fail ? 500 : 200, -1);
            x.close();
        });
        server.start();
        registry.add("payment.notify.url", () -> "http://127.0.0.1:" + server.getAddress().getPort() + "/notify");
    }

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    List<Hit> hits(String order) {
        synchronized (HITS) {
            return HITS.stream().filter(h -> h.orderNo().equals(order)).toList();
        }
    }

    Api.Res events(String order) throws Exception {
        return api.call("GET", "/api/events?orderNo=" + order, null);
    }

    void waitFor(String order, String status) throws Exception {
        long end = System.nanoTime() + 20_000_000_000L;
        while (System.nanoTime() < end) {
            List<String> st = events(order).at("$[*].status");
            if (!st.isEmpty() && st.stream().allMatch(status::equals)) {
                return;
            }
            Thread.sleep(50);
        }
        throw new AssertionError("没有到达 " + status + "：" + events(order).body());
    }

    @Test
    void eachFinalStatusIsNotifiedOnce() throws Exception {
        String sku = api.newSku(10);
        String paid = api.newOrder(sku, 1, 100);
        String pay = api.newPayment(paid);
        api.callback(pay, "T", "SUCCESS", 100);
        api.callback(pay, "T", "SUCCESS", 100);
        String cancelled = api.newOrder(sku, 1, 100);
        api.cancel(cancelled);
        api.cancel(cancelled);
        waitFor(paid, "SENT");
        waitFor(cancelled, "SENT");
        Thread.sleep(500);
        assertThat(hits(paid)).extracting(Hit::type).containsExactly("ORDER_PAID");
        assertThat(hits(cancelled)).extracting(Hit::type).containsExactly("ORDER_CANCELLED");
        assertThat(events(paid).num("$[0].attempts")).isEqualTo(1);
    }

    @Test
    void failuresAreRetriedWithTheSameEventIdThenGivenUp() throws Exception {
        String sku = api.newSku(10);
        String a = api.newOrder(sku, 1, 100);
        FAIL_FIRST.put(a, 2);
        api.cancel(a);
        waitFor(a, "SENT");
        assertThat(hits(a)).hasSize(3);
        assertThat(hits(a)).extracting(Hit::eventId).containsOnly(hits(a).get(0).eventId());
        assertThat(events(a).num("$[0].attempts")).isEqualTo(3);
        String b = api.newOrder(sku, 1, 100);
        FAIL_FIRST.put(b, 1000);
        api.cancel(b);
        waitFor(b, "DEAD");
        Thread.sleep(800);
        assertThat(hits(b)).hasSize(4);
    }

    @Test
    void aFailingOrderDoesNotHoldBackOthersAndRejectedCallsMakeNoEvent() throws Exception {
        String sku = api.newSku(40);
        String bad = api.newOrder(sku, 1, 100);
        FAIL_FIRST.put(bad, 1000);
        api.cancel(bad);
        List<String> orders = new ArrayList<>();
        List<Callable<Integer>> tasks = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            String o = api.newOrder(sku, 1, 100);
            String p = api.newPayment(o);
            orders.add(o);
            tasks.add(() -> api.cancel(o).status());
            tasks.add(() -> api.callback(p, "T-" + p, "SUCCESS", 100).status());
        }
        Api.together(tasks);
        for (String o : orders) {
            waitFor(o, "SENT");
            String st = api.getOrder(o).at("$.status");
            assertThat(hits(o)).extracting(Hit::type).containsExactly("ORDER_" + st);
        }
        String open = api.newOrder(sku, 1, 100);
        Thread.sleep(300);
        assertThat(events(open).<List<Object>>at("$")).isEmpty();
    }

}
