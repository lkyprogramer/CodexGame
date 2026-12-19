package cn.javastack.springboot.payment.order;

import java.time.LocalDateTime;

public record OrderDTO(String orderNo, String requestId, String userId, String sku, int quantity, long amountCents, OrderStatus status,
                       LocalDateTime createdAt, LocalDateTime expireAt) {
}
