package cn.javastack.springboot.payment.ratelimit;

import cn.javastack.springboot.payment.common.BizException;
import lombok.Getter;
import org.springframework.http.HttpStatus;

@Getter
public class RateLimitedException extends BizException {

    private final long retryAfterSeconds;

    public RateLimitedException(long retryAfterSeconds) {
        super(HttpStatus.TOO_MANY_REQUESTS, "RATE_LIMITED", "下单过于频繁，请稍后再试");
        this.retryAfterSeconds = retryAfterSeconds;
    }

}
