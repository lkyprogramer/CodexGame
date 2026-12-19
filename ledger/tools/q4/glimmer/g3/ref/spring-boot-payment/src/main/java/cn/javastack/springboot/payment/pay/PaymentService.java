package cn.javastack.springboot.payment.pay;

import cn.javastack.springboot.payment.common.BizException;
import cn.javastack.springboot.payment.order.OrderDTO;
import cn.javastack.springboot.payment.order.OrderService;
import cn.javastack.springboot.payment.order.OrderStatus;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.UUID;

@Service
@RequiredArgsConstructor
public class PaymentService {

    private static final String COLUMNS = "payment_no, order_no, channel, status, amount_cents, fee_cents, channel_trade_no";

    private final JdbcClient jdbc;
    private final OrderService orderService;
    private final FeeCalculator feeCalculator;
    private final CallbackSigner signer;

    @Transactional
    public PaymentDTO create(CreatePaymentRequest request) {
        OrderDTO order = orderService.get(request.orderNo());
        if (order.status() != OrderStatus.CREATED) {
            throw new BizException(HttpStatus.CONFLICT, "ORDER_STATUS", "订单当前状态不能支付");
        }
        long fee = feeCalculator.fee(request.channel(), order.amountCents());
        String paymentNo = "P" + UUID.randomUUID().toString().replace("-", "");
        jdbc.sql("INSERT INTO t_payment (payment_no, order_no, channel, status, amount_cents, fee_cents) VALUES (?, ?, ?, 'PENDING', ?, ?)")
                .params(paymentNo, order.orderNo(), request.channel(), order.amountCents(), fee).update();
        return get(paymentNo);
    }

    /**
     * 渠道回调，渠道会重复发送。只有把 PENDING 改掉的那一次负责更新订单。
     * 订单已取消、已关闭或已由另一笔支付付清时，这笔钱要退，状态记为 REFUNDING。
     */
    @Transactional
    public PaymentDTO callback(CallbackRequest request) {
        if (!signer.verify(request)) {
            throw new BizException(HttpStatus.UNAUTHORIZED, "BAD_SIGN", "签名错误");
        }
        if (!"SUCCESS".equals(request.status()) && !"FAILED".equals(request.status())) {
            throw new BizException(HttpStatus.BAD_REQUEST, "BAD_REQUEST", "未知的支付结果：" + request.status());
        }
        PaymentDTO payment = get(request.paymentNo());
        if (payment.amountCents() != request.amountCents()) {
            throw new BizException(HttpStatus.UNPROCESSABLE_ENTITY, "AMOUNT_MISMATCH", "回调金额与支付单不一致");
        }
        int rows = jdbc.sql("UPDATE t_payment SET status = ?, channel_trade_no = ? WHERE payment_no = ? AND status = 'PENDING'")
                .params(request.status(), request.channelTradeNo(), request.paymentNo()).update();
        if (rows == 1 && "SUCCESS".equals(request.status()) && !orderService.markPaid(payment.orderNo())) {
            jdbc.sql("UPDATE t_payment SET status = 'REFUNDING' WHERE payment_no = ?").param(request.paymentNo()).update();
        }
        return get(request.paymentNo());
    }

    public PaymentDTO get(String paymentNo) {
        return jdbc.sql("SELECT " + COLUMNS + " FROM t_payment WHERE payment_no = ?").param(paymentNo).query(PaymentDTO.class).optional()
                .orElseThrow(() -> new BizException(HttpStatus.NOT_FOUND, "PAYMENT_NOT_FOUND", "支付单不存在：" + paymentNo));
    }

}
