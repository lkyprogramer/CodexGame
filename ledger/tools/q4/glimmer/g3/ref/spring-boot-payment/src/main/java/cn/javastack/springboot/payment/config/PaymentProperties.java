package cn.javastack.springboot.payment.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.time.Duration;

@ConfigurationProperties("payment")
public record PaymentProperties(String callbackSecret, Duration orderTtl, Duration closeInterval, RateLimit rateLimit) {

    public record RateLimit(int permits, Duration window) {
    }

}
