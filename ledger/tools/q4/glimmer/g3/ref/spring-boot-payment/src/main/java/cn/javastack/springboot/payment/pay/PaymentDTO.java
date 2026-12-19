package cn.javastack.springboot.payment.pay;

public record PaymentDTO(String paymentNo, String orderNo, String channel, PaymentStatus status, long amountCents, long feeCents, String channelTradeNo) {
}
