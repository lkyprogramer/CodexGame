package cn.javastack.springboot.payment.stock;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;

public record StockChangeRequest(@NotBlank String requestId, @Min(1) int quantity) {
}
