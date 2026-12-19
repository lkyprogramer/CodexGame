package cn.javastack.springboot.payment.hidden;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.FileSystemResource;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** 在带脏数据的旧库上执行 V2，再检查结果。两个脚本按原文执行。 */
class HiddenMigrationTest {

    DriverManagerDataSource ds;
    JdbcClient db;

    @BeforeEach
    void setUp() throws Exception {
        ds = new DriverManagerDataSource("jdbc:h2:mem:" + UUID.randomUUID() + ";MODE=MySQL;DB_CLOSE_DELAY=-1", "sa", "");
        db = JdbcClient.create(ds);
        run("V1__legacy.sql");
        String data = """
                INSERT INTO t_order (order_no, buyer, amount, status, created_at) VALUES
                ('O1', 'u1|13800000001', 19.99, 'PAID', '2026-11-01 10:00:00'),
                ('O2', 'u2', 0.29, 'PAID', '2026-11-01 11:00:00'),
                ('O3', 'u3|', 1234567.89, 'CREATED', '2026-11-01 12:00:00'),
                ('O4', 'u4|13800000004', 100.00, 'PAID', '2026-11-02 09:00:00'),
                ('O5', 'u5|13800000005', 1.10, 'CANCELLED', '2026-11-02 10:00:00');
                INSERT INTO t_payment (id, order_no, channel, channel_trade_no, status, amount, created_at) VALUES
                (1, 'O1', 'ALIPAY', 'A1', 'FAILED', 19.99, '2026-11-01 10:01:00'),
                (2, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 19.99, '2026-11-01 10:02:00'),
                (3, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 19.99, '2026-11-01 10:03:00'),
                (4, 'O2', 'WECHAT', 'A1', 'SUCCESS', 0.29, '2026-11-01 11:05:00'),
                (5, 'O3', 'ALIPAY', NULL, 'PENDING', 1234567.89, '2026-11-01 12:01:00'),
                (6, 'O3', 'ALIPAY', NULL, 'PENDING', 1234567.89, '2026-11-01 12:02:00'),
                (7, 'O4', 'ALIPAY', 'A4', 'FAILED', 100.00, '2026-11-02 09:01:00'),
                (8, 'O4', 'ALIPAY', 'A4', 'FAILED', 100.00, '2026-11-02 09:00:30'),
                (9, 'O4', 'ALIPAY', 'A5', 'SUCCESS', 100.00, '2026-11-02 09:04:00'),
                (10, 'O4', 'WECHAT', 'W9', 'SUCCESS', 100.00, '2026-11-02 09:03:00');
                """;
        new ResourceDatabasePopulator(new ByteArrayResource(data.getBytes(java.nio.charset.StandardCharsets.UTF_8))).execute(ds);
        run("V2__split_buyer_and_cents.sql");
    }

    void run(String name) {
        Path p = Path.of("src/main/resources/db/migration", name);
        assertThat(Files.exists(p)).as(name).isTrue();
        ResourceDatabasePopulator r = new ResourceDatabasePopulator(new FileSystemResource(p));
        r.setSqlScriptEncoding("UTF-8");
        r.execute(ds);
    }

    <T> T one(String sql, Class<T> type) {
        return db.sql(sql).query(type).optional().orElse(null);
    }

    @Test
    void buyerIsSplit() {
        assertThat(db.sql("SELECT user_id FROM t_order ORDER BY order_no").query(String.class).list()).containsExactly("u1", "u2", "u3", "u4", "u5");
        assertThat(one("SELECT phone FROM t_order WHERE order_no = 'O1'", String.class)).isEqualTo("13800000001");
        assertThat(one("SELECT COUNT(*) FROM t_order WHERE order_no IN ('O2', 'O3') AND phone IS NULL", Integer.class)).isEqualTo(2);
        assertThatThrownBy(() -> db.sql("SELECT buyer FROM t_order").query(String.class).list()).isInstanceOf(Exception.class);
        assertThatThrownBy(() -> db.sql("INSERT INTO t_order (order_no, user_id, amount_cents, status, created_at) VALUES ('X', NULL, 1, 'CREATED', NOW())").update()).isInstanceOf(Exception.class);
    }

    @Test
    void amountsAreExactCents() {
        assertThat(db.sql("SELECT amount_cents FROM t_order ORDER BY order_no").query(Long.class).list()).containsExactly(1999L, 29L, 123456789L, 10000L, 110L);
        assertThat(one("SELECT amount_cents FROM t_payment WHERE id = 4", Long.class)).isEqualTo(29L);
        assertThatThrownBy(() -> db.sql("SELECT amount FROM t_payment").query(String.class).list()).isInstanceOf(Exception.class);
        assertThatThrownBy(() -> db.sql("SELECT amount FROM t_order").query(String.class).list()).isInstanceOf(Exception.class);
    }

    @Test
    void duplicatePaymentsAreMergedAndKeptOut() {
        List<Long> ids = db.sql("SELECT id FROM t_payment ORDER BY id").query(Long.class).list();
        assertThat(ids).containsExactly(2L, 4L, 5L, 6L, 8L, 9L, 10L);
        assertThat(db.sql("SELECT id FROM t_payment_removed ORDER BY id").query(Long.class).list()).containsExactly(1L, 3L, 7L);
        assertThatThrownBy(() -> db.sql("INSERT INTO t_payment (id, order_no, channel, channel_trade_no, status, amount_cents, created_at) VALUES (99, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 1, NOW())").update())
                .isInstanceOf(org.springframework.dao.DuplicateKeyException.class);
    }

    @Test
    void paidAtComesFromTheFirstSuccess() {
        assertThat(one("SELECT FORMATDATETIME(paid_at, 'yyyy-MM-dd HH:mm:ss') FROM t_order WHERE order_no = 'O1'", String.class)).isEqualTo("2026-11-01 10:02:00");
        assertThat(one("SELECT FORMATDATETIME(paid_at, 'yyyy-MM-dd HH:mm:ss') FROM t_order WHERE order_no = 'O4'", String.class)).isEqualTo("2026-11-02 09:03:00");
        assertThat(one("SELECT COUNT(*) FROM t_order WHERE order_no IN ('O3', 'O5') AND paid_at IS NULL", Integer.class)).isEqualTo(2);
    }

}
