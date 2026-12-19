package cn.javastack.springboot.payment.refund;

public record RefundDTO(String refundNo, String requestId, String orderNo, int quantity, long amountCents) {
}
