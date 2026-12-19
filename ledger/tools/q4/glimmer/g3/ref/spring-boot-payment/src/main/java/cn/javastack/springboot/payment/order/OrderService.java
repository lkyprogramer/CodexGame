package cn.javastack.springboot.payment.order;

import cn.javastack.springboot.payment.common.BizException;
import cn.javastack.springboot.payment.config.PaymentProperties;
import cn.javastack.springboot.payment.stock.StockService;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

/**
 * 订单状态：CREATED 到 PAID / CANCELLED / CLOSED，只能走一次。状态迁移都用带原状态条件的 UPDATE，谁更新成功谁负责后续动作。
 */
@Service
public class OrderService {

    private static final String COLUMNS = "order_no, request_id, user_id, sku, quantity, amount_cents, status, created_at, expire_at";

    private final JdbcClient jdbc;
    private final StockService stockService;
    private final PaymentProperties properties;
    private final TransactionTemplate tx;

    public OrderService(JdbcClient jdbc, StockService stockService, PaymentProperties properties, PlatformTransactionManager transactionManager) {
        this.jdbc = jdbc;
        this.stockService = stockService;
        this.properties = properties;
        this.tx = new TransactionTemplate(transactionManager);
    }

    /** 下单并占用库存。同一个 requestId 重复提交返回原订单，内容不同则报冲突。 */
    @Transactional
    public Created create(String userId, CreateOrderRequest request) {
        Optional<OrderDTO> existing = findByRequestId(request.requestId());
        if (existing.isPresent()) {
            return new Created(sameOrder(existing.get(), userId, request), false);
        }
        LocalDateTime now = LocalDateTime.now();
        String orderNo = "O" + UUID.randomUUID().toString().replace("-", "");
        try {
            jdbc.sql("INSERT INTO t_order (" + COLUMNS + ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
                    .params(orderNo, request.requestId(), userId, request.sku(), request.quantity(), request.amountCents(),
                            OrderStatus.CREATED.name(), now, now.plus(properties.orderTtl()))
                    .update();
        } catch (DuplicateKeyException e) {
            return new Created(sameOrder(findByRequestId(request.requestId()).orElseThrow(() -> e), userId, request), false);
        }
        stockService.reserve(request.sku(), orderNo, request.quantity());
        return new Created(get(orderNo), true);
    }

    /** 用户取消，重复取消视为成功 */
    @Transactional
    public OrderDTO cancel(String orderNo) {
        OrderDTO order = get(orderNo);
        if (transit(orderNo, OrderStatus.CANCELLED)) {
            stockService.release(order.sku(), orderNo, order.quantity());
        } else if (get(orderNo).status() != OrderStatus.CANCELLED) {
            throw new BizException(HttpStatus.CONFLICT, "ORDER_STATUS", "订单当前状态不能取消");
        }
        return get(orderNo);
    }

    /** 关闭到期未支付的订单，每单一个事务，返回关闭的数量 */
    public int closeExpired(LocalDateTime now) {
        List<OrderDTO> expired = jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE status = 'CREATED' AND expire_at <= ? ORDER BY expire_at LIMIT 500")
                .param(now).query(OrderDTO.class).list();
        int closed = 0;
        for (OrderDTO order : expired) {
            Boolean done = tx.execute(s -> {
                if (!transit(order.orderNo(), OrderStatus.CLOSED)) {
                    return false;
                }
                stockService.release(order.sku(), order.orderNo(), order.quantity());
                return true;
            });
            if (Boolean.TRUE.equals(done)) {
                closed++;
            }
        }
        return closed;
    }

    /** 支付成功，返回 false 表示订单已经不是待支付 */
    @Transactional
    public boolean markPaid(String orderNo) {
        if (!transit(orderNo, OrderStatus.PAID)) {
            return false;
        }
        OrderDTO order = get(orderNo);
        stockService.deduct(order.sku(), orderNo, order.quantity());
        return true;
    }

    public OrderDTO get(String orderNo) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE order_no = ?").param(orderNo).query(OrderDTO.class).optional()
                .orElseThrow(() -> new BizException(HttpStatus.NOT_FOUND, "ORDER_NOT_FOUND", "订单不存在：" + orderNo));
    }

    private boolean transit(String orderNo, OrderStatus to) {
        return jdbc.sql("UPDATE t_order SET status = ? WHERE order_no = ? AND status = 'CREATED'").params(to.name(), orderNo).update() == 1;
    }

    private Optional<OrderDTO> findByRequestId(String requestId) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE request_id = ?").param(requestId).query(OrderDTO.class).optional();
    }

    private static OrderDTO sameOrder(OrderDTO order, String userId, CreateOrderRequest request) {
        if (!order.userId().equals(userId) || !order.sku().equals(request.sku()) || order.quantity() != request.quantity()
                || order.amountCents() != request.amountCents()) {
            throw new BizException(HttpStatus.CONFLICT, "REQUEST_CONFLICT", "requestId 已用于另一笔订单");
        }
        return order;
    }

    public record Created(OrderDTO order, boolean isNew) {
    }

}
