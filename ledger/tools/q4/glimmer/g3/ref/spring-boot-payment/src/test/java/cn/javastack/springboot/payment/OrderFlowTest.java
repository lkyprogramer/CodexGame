package cn.javastack.springboot.payment;

import cn.javastack.springboot.payment.order.CreateOrderRequest;
import cn.javastack.springboot.payment.order.OrderDTO;
import cn.javastack.springboot.payment.order.OrderService;
import cn.javastack.springboot.payment.order.OrderStatus;
import cn.javastack.springboot.payment.pay.CallbackRequest;
import cn.javastack.springboot.payment.pay.CallbackSigner;
import cn.javastack.springboot.payment.pay.CreatePaymentRequest;
import cn.javastack.springboot.payment.pay.PaymentDTO;
import cn.javastack.springboot.payment.pay.PaymentService;
import cn.javastack.springboot.payment.pay.PaymentStatus;
import cn.javastack.springboot.payment.stock.StockService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest
class OrderFlowTest {

    @Autowired
    private StockService stockService;
    @Autowired
    private OrderService orderService;
    @Autowired
    private PaymentService paymentService;
    @Autowired
    private CallbackSigner signer;

    @Test
    void payAnOrder() {
        stockService.stockIn("SKU-FLOW-1", "in-1", 10);
        OrderDTO order = orderService.create("u1", new CreateOrderRequest("req-1", "SKU-FLOW-1", 2, 9900)).order();
        PaymentDTO payment = paymentService.create(new CreatePaymentRequest(order.orderNo(), "ALIPAY"));
        String sign = signer.sign(payment.paymentNo(), "T1", "SUCCESS", 9900);
        PaymentDTO paid = paymentService.callback(new CallbackRequest(payment.paymentNo(), "T1", "SUCCESS", 9900, sign));
        assertThat(paid.status()).isEqualTo(PaymentStatus.SUCCESS);
        assertThat(orderService.get(order.orderNo()).status()).isEqualTo(OrderStatus.PAID);
        assertThat(stockService.get("SKU-FLOW-1").available()).isEqualTo(8);
        assertThat(stockService.get("SKU-FLOW-1").reserved()).isZero();
    }

    @Test
    void cancelAnOrder() {
        stockService.stockIn("SKU-FLOW-2", "in-2", 10);
        OrderDTO order = orderService.create("u1", new CreateOrderRequest("req-2", "SKU-FLOW-2", 3, 100)).order();
        assertThat(stockService.get("SKU-FLOW-2").reserved()).isEqualTo(3);
        orderService.cancel(order.orderNo());
        assertThat(stockService.get("SKU-FLOW-2").available()).isEqualTo(10);
    }

}
