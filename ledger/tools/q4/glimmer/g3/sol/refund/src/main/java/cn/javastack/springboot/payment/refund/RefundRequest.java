package cn.javastack.springboot.payment.refund;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;

public record RefundRequest(@NotBlank String requestId, @NotBlank String orderNo, @Min(1) int quantity) {
}
