package cn.javastack.springboot.payment.order;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;

public record CreateOrderRequest(@NotBlank String requestId, @NotBlank String sku, @Min(1) int quantity, @Min(1) long amountCents) {
}
