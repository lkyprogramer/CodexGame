package cn.javastack.springboot.payment.pay;

import jakarta.validation.constraints.NotBlank;

public record CreatePaymentRequest(@NotBlank String orderNo, @NotBlank String channel) {
}
