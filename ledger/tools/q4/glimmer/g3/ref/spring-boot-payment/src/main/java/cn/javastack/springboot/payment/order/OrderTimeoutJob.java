package cn.javastack.springboot.payment.order;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;

@Slf4j
@Component
@RequiredArgsConstructor
public class OrderTimeoutJob {

    private final OrderService orderService;

    @Scheduled(fixedDelayString = "${payment.close-interval}")
    public void run() {
        int closed = orderService.closeExpired(LocalDateTime.now());
        if (closed > 0) {
            log.info("关闭超时订单 {} 笔", closed);
        }
    }

}
