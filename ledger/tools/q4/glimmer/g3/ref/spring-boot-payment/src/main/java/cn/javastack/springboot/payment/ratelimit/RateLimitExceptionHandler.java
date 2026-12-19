package cn.javastack.springboot.payment.ratelimit;

import cn.javastack.springboot.payment.common.ErrorDTO;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@Order(Ordered.HIGHEST_PRECEDENCE)
@RestControllerAdvice
public class RateLimitExceptionHandler {

    @ExceptionHandler(RateLimitedException.class)
    public ResponseEntity<ErrorDTO> rateLimited(RateLimitedException e) {
        return ResponseEntity.status(e.getStatus()).header(HttpHeaders.RETRY_AFTER, String.valueOf(e.getRetryAfterSeconds()))
                .body(new ErrorDTO(e.getCode(), e.getMessage()));
    }

}
