package cn.javastack.springboot.payment.hidden;

import com.jayway.jsonpath.JsonPath;
import org.springframework.core.env.Environment;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** 只通过 HTTP 契约访问被测应用 */
class Api {

    private final HttpClient http = HttpClient.newHttpClient();
    private final String base;
    private final String secret;

    Api(Environment env) {
        base = "http://localhost:" + env.getRequiredProperty("local.server.port");
        secret = env.getProperty("payment.callback-secret", "javastack-demo-secret");
    }

    record Res(int status, String body, HttpResponse<String> raw) {
        <T> T at(String path) {
            return JsonPath.read(body, path);
        }

        long num(String path) {
            return ((Number) JsonPath.read(body, path)).longValue();
        }
    }

    Res call(String method, String path, String json, String... headers) throws Exception {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(base + path)).header("Content-Type", "application/json");
        if (headers.length > 0) {
            b.headers(headers);
        }
        b.method(method, json == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofString(json));
        HttpResponse<String> r = http.send(b.build(), HttpResponse.BodyHandlers.ofString());
        return new Res(r.statusCode(), r.body(), r);
    }

    static String id() {
        return UUID.randomUUID().toString().substring(0, 18);
    }

    Res in(String sku, String requestId, int n) throws Exception {
        return call("POST", "/api/stock/" + sku + "/in", "{\"requestId\":\"%s\",\"quantity\":%d}".formatted(requestId, n));
    }

    Res out(String sku, String requestId, int n) throws Exception {
        return call("POST", "/api/stock/" + sku + "/out", "{\"requestId\":\"%s\",\"quantity\":%d}".formatted(requestId, n));
    }

    String newSku(int n) throws Exception {
        String sku = "SKU-" + id();
        if (in(sku, id(), n).status() != 200) {
            throw new AssertionError("入库失败");
        }
        return sku;
    }

    Res stock(String sku) throws Exception {
        return call("GET", "/api/stock/" + sku, null);
    }

    int flows(String sku, String type) throws Exception {
        List<String> types = call("GET", "/api/stock/" + sku + "/flows", null).at("$[*].type");
        return (int) types.stream().filter(type::equals).count();
    }

    Res order(String user, String requestId, String sku, int n, long cents) throws Exception {
        return call("POST", "/api/orders", "{\"requestId\":\"%s\",\"sku\":\"%s\",\"quantity\":%d,\"amountCents\":%d}".formatted(requestId, sku, n, cents), "X-User-Id", user);
    }

    String newOrder(String sku, int n, long cents) throws Exception {
        Res r = order("u-" + id(), id(), sku, n, cents);
        if (r.status() != 201) {
            throw new AssertionError("下单失败 " + r.status() + " " + r.body());
        }
        return r.at("$.orderNo");
    }

    Res getOrder(String no) throws Exception {
        return call("GET", "/api/orders/" + no, null);
    }

    Res cancel(String no) throws Exception {
        return call("POST", "/api/orders/" + no + "/cancel", null);
    }

    Res pay(String orderNo, String channel) throws Exception {
        return call("POST", "/api/payments", "{\"orderNo\":\"%s\",\"channel\":\"%s\"}".formatted(orderNo, channel));
    }

    String newPayment(String orderNo) throws Exception {
        Res r = pay(orderNo, "ALIPAY");
        if (r.status() != 201) {
            throw new AssertionError("创建支付单失败 " + r.status() + " " + r.body());
        }
        return r.at("$.paymentNo");
    }

    Res getPayment(String no) throws Exception {
        return call("GET", "/api/payments/" + no, null);
    }

    Res callback(String paymentNo, String tradeNo, String status, long cents) throws Exception {
        return callback(paymentNo, tradeNo, status, cents, sign(paymentNo + "|" + tradeNo + "|" + status + "|" + cents));
    }

    Res callback(String paymentNo, String tradeNo, String status, long cents, String sign) throws Exception {
        return call("POST", "/api/payments/callback", "{\"paymentNo\":\"%s\",\"channelTradeNo\":\"%s\",\"status\":\"%s\",\"amountCents\":%d,\"sign\":\"%s\"}"
                .formatted(paymentNo, tradeNo, status, cents, sign));
    }

    String sign(String text) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return HexFormat.of().formatHex(mac.doFinal(text.getBytes(StandardCharsets.UTF_8)));
    }

    /** 同时放行所有任务，按顺序返回结果 */
    static <T> List<T> together(List<Callable<T>> tasks) throws Exception {
        CountDownLatch gate = new CountDownLatch(1);
        try (ExecutorService pool = Executors.newFixedThreadPool(Math.min(tasks.size(), 64))) {
            List<Future<T>> fs = new ArrayList<>();
            for (Callable<T> t : tasks) {
                fs.add(pool.submit(() -> {
                    gate.await();
                    return t.call();
                }));
            }
            gate.countDown();
            List<T> out = new ArrayList<>();
            for (Future<T> f : fs) {
                out.add(f.get());
            }
            return out;
        }
    }

}
