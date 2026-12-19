package cn.javastack.springboot.payment.order;

import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

@Repository
@RequiredArgsConstructor
public class OrderRepository {

    private static final String COLUMNS = "order_no, request_id, user_id, sku, quantity, amount_cents, status, created_at, expire_at";

    private final JdbcClient jdbc;

    void insert(String orderNo, String userId, CreateOrderRequest r, LocalDateTime now, LocalDateTime expireAt) {
        jdbc.sql("INSERT INTO t_order (" + COLUMNS + ") VALUES (?, ?, ?, ?, ?, ?, 'CREATED', ?, ?)")
                .params(orderNo, r.requestId(), userId, r.sku(), r.quantity(), r.amountCents(), now, expireAt).update();
    }

    List<OrderDTO> findExpired(LocalDateTime now, int limit) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE status = 'CREATED' AND expire_at <= ? ORDER BY expire_at LIMIT " + limit)
                .param(now).query(OrderDTO.class).list();
    }

    Optional<OrderDTO> find(String orderNo) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE order_no = ?").param(orderNo).query(OrderDTO.class).optional();
    }

    Optional<OrderDTO> findByRequestId(String requestId) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE request_id = ?").param(requestId).query(OrderDTO.class).optional();
    }

    boolean transit(String orderNo, OrderStatus to) {
        return jdbc.sql("UPDATE t_order SET status = ? WHERE order_no = ? AND status = 'CREATED'").params(to.name(), orderNo).update() == 1;
    }

}
