package cn.javastack.springboot.payment.hidden;

import cn.javastack.springboot.payment.Application;
import cn.javastack.springboot.payment.pay.ChannelFeePolicy;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.core.env.Environment;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@Import(HiddenFeePolicyTest.Extra.class)
@SpringBootTest(classes = Application.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "spring.datasource.url=jdbc:h2:mem:fee;MODE=MySQL;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=10000")
class HiddenFeePolicyTest {

    static ChannelFeePolicy policy(String channel, long fee) {
        return new ChannelFeePolicy() {
            @Override
            public String channel() {
                return channel;
            }

            @Override
            public long fee(long amountCents) {
                return fee;
            }
        };
    }

    @TestConfiguration
    static class Extra {
        @Bean
        ChannelFeePolicy unionPay() {
            return policy("UNION_PAY", 7);
        }
    }

    static class Duplicate {
        @Bean
        ChannelFeePolicy secondAlipay() {
            return policy("ALIPAY", 1);
        }
    }

    @Autowired
    Environment env;

    @Test
    void aNewChannelOnlyNeedsANewBean() throws Exception {
        Api api = new Api(env);
        assertThat(api.pay(api.newOrder(api.newSku(1), 1, 500), "UNION_PAY").num("$.feeCents")).isEqualTo(7);
    }

    @Test
    void twoPoliciesForOneChannelStopTheStartup() {
        assertThatThrownBy(() -> new SpringApplicationBuilder(Application.class, Duplicate.class)
                .run("--server.port=0", "--spring.datasource.url=jdbc:h2:mem:dup;MODE=MySQL;DB_CLOSE_DELAY=-1").close()).isInstanceOf(Exception.class);
    }

    @Test
    void servicesNoLongerTouchJdbc() throws Exception {
        Path root = Path.of("src/main/java/cn/javastack/springboot/payment");
        for (String f : new String[]{"order/OrderService.java", "pay/PaymentService.java"}) {
            assertThat(Files.readString(root.resolve(f))).as(f).doesNotContain("JdbcClient").doesNotContain("SELECT ").doesNotContain("UPDATE ");
        }
        assertThat(root.resolve("order/OrderRepository.java")).exists();
        assertThat(root.resolve("pay/PaymentRepository.java")).exists();
        try (Stream<Path> s = Files.walk(root.resolve("pay"))) {
            assertThat(s.filter(p -> p.toString().endsWith(".java")).filter(p -> {
                try {
                    return Files.readString(p).contains("implements ChannelFeePolicy");
                } catch (java.io.IOException e) {
                    throw new java.io.UncheckedIOException(e);
                }
            }).count()).isEqualTo(3);
        }
    }

}
