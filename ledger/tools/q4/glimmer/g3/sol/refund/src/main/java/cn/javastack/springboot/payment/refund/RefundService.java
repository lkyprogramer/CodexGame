package cn.javastack.springboot.payment.refund;

import cn.javastack.springboot.payment.common.BizException;
import cn.javastack.springboot.payment.order.OrderDTO;
import cn.javastack.springboot.payment.order.OrderService;
import cn.javastack.springboot.payment.order.OrderStatus;
import cn.javastack.springboot.payment.stock.StockService;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.Optional;
import java.util.UUID;

@Service
@RequiredArgsConstructor
public class RefundService {

    private final JdbcClient jdbc;
    private final OrderService orderService;
    private final StockService stockService;

    public record Result(RefundDTO refund, boolean isNew) {
    }

    @Transactional
    public Result refund(RefundRequest request) {
        OrderDTO order = orderService.lock(request.orderNo());
        Optional<RefundDTO> old = jdbc.sql("SELECT refund_no, request_id, order_no, quantity, amount_cents FROM t_refund WHERE request_id = ?")
                .param(request.requestId()).query(RefundDTO.class).optional();
        if (old.isPresent()) {
            if (!old.get().orderNo().equals(request.orderNo()) || old.get().quantity() != request.quantity()) {
                throw new BizException(HttpStatus.CONFLICT, "REQUEST_CONFLICT", "requestId 已用于另一笔退款");
            }
            return new Result(old.get(), false);
        }
        if (order.status() == OrderStatus.REFUNDED || order.status() == OrderStatus.PARTIALLY_REFUNDED || order.status() == OrderStatus.PAID) {
            if (request.quantity() > order.quantity() - order.refundedQuantity()) {
                throw new BizException(HttpStatus.CONFLICT, "REFUND_EXCEEDED", "退款数量超过可退数量");
            }
        } else {
            throw new BizException(HttpStatus.CONFLICT, "ORDER_STATUS", "订单未支付，不能退款");
        }
        int total = order.refundedQuantity() + request.quantity();
        long cents = Math.multiplyExact(order.amountCents(), (long) total) / order.quantity() - order.refundedCents();
        String refundNo = "R" + UUID.randomUUID().toString().replace("-", "");
        jdbc.sql("INSERT INTO t_refund (refund_no, request_id, order_no, quantity, amount_cents) VALUES (?, ?, ?, ?, ?)")
                .params(refundNo, request.requestId(), request.orderNo(), request.quantity(), cents).update();
        jdbc.sql("UPDATE t_order SET status = ?, refunded_quantity = ?, refunded_cents = refunded_cents + ? WHERE order_no = ?")
                .params((total == order.quantity() ? OrderStatus.REFUNDED : OrderStatus.PARTIALLY_REFUNDED).name(), total, cents, request.orderNo()).update();
        stockService.refund(order.sku(), refundNo, request.quantity());
        return new Result(new RefundDTO(refundNo, request.requestId(), request.orderNo(), request.quantity(), cents), true);
    }

}
