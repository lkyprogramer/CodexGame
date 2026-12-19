package cn.javastack.springboot.payment.pay;

import cn.javastack.springboot.payment.order.OrderDTO;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

import java.util.Optional;

@Repository
@RequiredArgsConstructor
public class PaymentRepository {

    private final JdbcClient jdbc;

    void insert(String paymentNo, OrderDTO order, String channel, long fee) {
        jdbc.sql("INSERT INTO t_payment (payment_no, order_no, channel, status, amount_cents, fee_cents) VALUES (?, ?, ?, 'PENDING', ?, ?)")
                .params(paymentNo, order.orderNo(), channel, order.amountCents(), fee).update();
    }

    boolean finish(String paymentNo, String status, String channelTradeNo) {
        return jdbc.sql("UPDATE t_payment SET status = ?, channel_trade_no = ? WHERE payment_no = ? AND status = 'PENDING'")
                .params(status, channelTradeNo, paymentNo).update() == 1;
    }

    void markRefunding(String paymentNo) {
        jdbc.sql("UPDATE t_payment SET status = 'REFUNDING' WHERE payment_no = ?").param(paymentNo).update();
    }

    Optional<PaymentDTO> find(String paymentNo) {
        return jdbc.sql("SELECT payment_no, order_no, channel, status, amount_cents, fee_cents, channel_trade_no FROM t_payment WHERE payment_no = ?")
                .param(paymentNo).query(PaymentDTO.class).optional();
    }

}
