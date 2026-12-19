package cn.javastack.springboot.payment.pay;

import jakarta.validation.constraints.NotBlank;

public record CallbackRequest(@NotBlank String paymentNo, @NotBlank String channelTradeNo, @NotBlank String status, long amountCents, @NotBlank String sign) {
}
