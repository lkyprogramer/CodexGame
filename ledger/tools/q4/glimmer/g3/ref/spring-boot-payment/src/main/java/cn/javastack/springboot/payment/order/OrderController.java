package cn.javastack.springboot.payment.order;

import cn.javastack.springboot.payment.ratelimit.UserRateLimiter;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/orders")
@RequiredArgsConstructor
public class OrderController {

    private final OrderService orderService;
    private final UserRateLimiter rateLimiter;

    @PostMapping
    public ResponseEntity<OrderDTO> create(@RequestHeader("X-User-Id") String userId, @Valid @RequestBody CreateOrderRequest request) {
        rateLimiter.acquire(userId);
        OrderService.Created created = orderService.create(userId, request);
        return ResponseEntity.status(created.isNew() ? HttpStatus.CREATED : HttpStatus.OK).body(created.order());
    }

    @GetMapping("/{orderNo}")
    public OrderDTO get(@PathVariable String orderNo) {
        return orderService.get(orderNo);
    }

    @PostMapping("/{orderNo}/cancel")
    public OrderDTO cancel(@PathVariable String orderNo) {
        return orderService.cancel(orderNo);
    }

}
