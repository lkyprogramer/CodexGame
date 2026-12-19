package cn.javastack.springboot.payment.notify;

import cn.javastack.springboot.payment.config.PaymentProperties;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

@Slf4j
@Service
@RequiredArgsConstructor
public class OrderEventService {

    private final JdbcClient jdbc;
    private final PaymentProperties properties;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    public void add(String type, String orderNo) {
        LocalDateTime now = LocalDateTime.now();
        jdbc.sql("INSERT INTO t_outbox (event_id, type, order_no, status, attempts, next_at, created_at) VALUES (?, ?, ?, 'PENDING', 0, ?, ?)")
                .params(UUID.randomUUID().toString(), type, orderNo, now, now).update();
    }

    public List<EventDTO> list(String orderNo) {
        return jdbc.sql("SELECT id, event_id, type, order_no, status, attempts FROM t_outbox WHERE order_no = ? ORDER BY id").param(orderNo).query(EventDTO.class).list();
    }

    @Scheduled(fixedDelayString = "${payment.notify.interval}")
    public void dispatch() {
        PaymentProperties.Notify n = properties.notification();
        if (!StringUtils.hasText(n.url())) {
            return;
        }
        for (EventDTO e : jdbc.sql("SELECT id, event_id, type, order_no, status, attempts FROM t_outbox WHERE status = 'PENDING' AND next_at <= ? ORDER BY id LIMIT 200")
                .param(LocalDateTime.now()).query(EventDTO.class).list()) {
            int attempts = e.attempts() + 1;
            String status = send(n.url(), e) ? "SENT" : attempts >= n.maxAttempts() ? "DEAD" : "PENDING";
            jdbc.sql("UPDATE t_outbox SET status = ?, attempts = ?, next_at = ? WHERE id = ?")
                    .params(status, attempts, LocalDateTime.now().plus(n.backoff().multipliedBy(1L << Math.min(attempts - 1, 20))), e.id()).update();
        }
    }

    private boolean send(String url, EventDTO e) {
        String json = "{\"eventId\":\"%s\",\"type\":\"%s\",\"orderNo\":\"%s\"}".formatted(e.eventId(), e.type(), e.orderNo());
        try {
            HttpRequest r = HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(2)).header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(json)).build();
            return http.send(r, HttpResponse.BodyHandlers.discarding()).statusCode() / 100 == 2;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return false;
        } catch (Exception ex) {
            log.warn("通知失败 {}", e.eventId(), ex);
            return false;
        }
    }

}
