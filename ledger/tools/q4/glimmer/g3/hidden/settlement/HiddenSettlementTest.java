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
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.datasource.url=jdbc:h2:mem:hiddensettlementtest;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000"})
class HiddenSettlementTest {

    @Autowired
    Environment env;
    Api api;

    @BeforeEach
    void setUp() {
        api = new Api(env);
    }

    @Autowired
    org.springframework.jdbc.core.simple.JdbcClient db;

    void pay(String no, String channel, String status, long cents, long fee, String paidAtUtc) {
        db.sql("INSERT INTO t_payment (payment_no, order_no, channel, status, amount_cents, fee_cents, channel_trade_no, paid_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
                .params(no, "O-" + no, channel, status, cents, fee, "T-" + no, paidAtUtc == null ? null : java.time.LocalDateTime.parse(paidAtUtc)).update();
    }

    @Test
    void dailySettlementUsesTheDayOfTheZone() throws Exception {
        db.sql("DELETE FROM t_payment").update();
        pay("1", "ALIPAY", "SUCCESS", 1000, 6, "2026-11-01T16:00:00");
        pay("2", "ALIPAY", "SUCCESS", 2000, 12, "2026-11-02T15:59:59.999");
        pay("3", "ALIPAY", "SUCCESS", 4000, 24, "2026-11-02T16:00:00");
        pay("4", "ALIPAY", "SUCCESS", 8000, 48, "2026-11-01T15:59:59.999");
        pay("5", "WECHAT", "REFUNDING", 500, 3, "2026-11-02T01:00:00");
        pay("6", "BANK_CARD", "SUCCESS", 3_000_000_000L, 2500, "2026-11-02T02:00:00");
        pay("7", "WECHAT", "PENDING", 700, 4, null);
        Api.Res r = api.call("GET", "/api/settlements?date=2026-11-02&zone=Asia/Shanghai", null);
        assertThat(r.status()).isEqualTo(200);
        assertThat(r.<List<String>>at("$.channels[*].channel")).containsExactly("ALIPAY", "BANK_CARD", "WECHAT");
        assertThat(r.num("$.channels[0].count")).isEqualTo(2);
        assertThat(r.num("$.channels[0].amountCents")).isEqualTo(3000);
        assertThat(r.num("$.channels[0].feeCents")).isEqualTo(18);
        assertThat(r.num("$.channels[0].netCents")).isEqualTo(2982);
        assertThat(r.num("$.channels[1].amountCents")).isEqualTo(3_000_000_000L);
        assertThat(r.num("$.channels[2].count")).isZero();
        assertThat(r.num("$.channels[2].refundingCents")).isEqualTo(500);
        assertThat(r.num("$.totalNetCents")).isEqualTo(2982 + 3_000_000_000L - 2500);
        assertThat(api.call("GET", "/api/settlements?date=2026-11-02", null).num("$.channels[0].amountCents")).isEqualTo(6000);
        assertThat(api.call("GET", "/api/settlements?date=2026-13-02&zone=UTC", null).status()).isEqualTo(400);
        assertThat(api.call("GET", "/api/settlements?date=2026-11-02&zone=Mars/Base", null).status()).isEqualTo(400);
    }

    @Test
    void dayLengthFollowsDaylightSaving() throws Exception {
        db.sql("DELETE FROM t_payment").update();
        pay("1", "ALIPAY", "SUCCESS", 1, 0, "2026-11-01T04:00:00");
        pay("2", "ALIPAY", "SUCCESS", 10, 0, "2026-11-02T04:59:59");
        pay("3", "ALIPAY", "SUCCESS", 100, 0, "2026-11-02T05:00:00");
        assertThat(api.call("GET", "/api/settlements?date=2026-11-01&zone=America/New_York", null).num("$.channels[0].amountCents")).isEqualTo(11);
    }

    @Test
    void callbackRecordsPaidAtInUtc() throws Exception {
        String order = api.newOrder(api.newSku(1), 1, 100);
        String no = api.newPayment(order);
        java.time.LocalDateTime a = java.time.LocalDateTime.now(java.time.ZoneOffset.UTC).minusSeconds(2);
        api.callback(no, "T", "SUCCESS", 100);
        java.time.LocalDateTime at = db.sql("SELECT paid_at FROM t_payment WHERE payment_no = ?").param(no).query(java.time.LocalDateTime.class).single();
        assertThat(at).isBetween(a, a.plusSeconds(10));
    }

    @Test
    void ordersArePagedStablyWhileNewOnesArrive() throws Exception {
        String sku = api.newSku(1000);
        String user = "u-" + Api.id();
        java.time.LocalDateTime t = java.time.LocalDateTime.of(2026, 11, 1, 0, 0);
        for (int i = 0; i < 25; i++) {
            insert(String.format("P%s-%02d", user, i), user, sku, t.plusSeconds(i / 5));
        }
        List<String> seen = new ArrayList<>();
        String cursor = "";
        int pages = 0;
        do {
            Api.Res r = api.call("GET", "/api/orders?userId=" + user + "&size=10" + cursor, null);
            assertThat(r.status()).isEqualTo(200);
            seen.addAll(r.<List<String>>at("$.items[*].orderNo"));
            Object next = r.at("$.nextCursor");
            cursor = next == null ? null : "&cursor=" + java.net.URLEncoder.encode(next.toString(), java.nio.charset.StandardCharsets.UTF_8);
            insert("Z" + user + pages, user, sku, t.plusDays(1 + pages));
            pages++;
        } while (cursor != null && pages < 10);
        assertThat(pages).isEqualTo(3);
        List<String> want = new ArrayList<>();
        for (int i = 24; i >= 0; i--) {
            want.add(String.format("P%s-%02d", user, i));
        }
        assertThat(seen).containsExactlyElementsOf(want);
        assertThat(api.call("GET", "/api/orders?userId=" + user + "&size=0", null).status()).isEqualTo(400);
        assertThat(api.call("GET", "/api/orders?userId=" + user + "&size=101", null).status()).isEqualTo(400);
        assertThat(api.call("GET", "/api/orders?userId=" + user + "&cursor=%25bad", null).status()).isEqualTo(400);
    }

    void insert(String no, String user, String sku, java.time.LocalDateTime at) {
        db.sql("INSERT INTO t_order (order_no, request_id, user_id, sku, quantity, amount_cents, status, created_at, expire_at) VALUES (?, ?, ?, ?, 1, 1, 'CLOSED', ?, ?)")
                .params(no, no, user, sku, at, at).update();
    }

}
