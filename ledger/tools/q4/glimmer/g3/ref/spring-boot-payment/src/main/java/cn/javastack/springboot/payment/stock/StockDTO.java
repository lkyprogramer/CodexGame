package cn.javastack.springboot.payment.stock;

public record StockDTO(String sku, int available, int reserved) {
}
