package cn.javastack.springboot.payment.order;

import java.util.List;

public record OrderPage(List<OrderDTO> items, String nextCursor) {
}
