package cn.javastack.springboot.payment.ratelimit;

import cn.javastack.springboot.payment.config.PaymentProperties;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.util.ArrayDeque;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.LongSupplier;

/**
 * 按用户的滑动窗口限流：任意一个 window 长度内最多放行 permits 次，被拒绝的请求不计数。
 */
@Component
public class UserRateLimiter {

    private final int permits;
    private final long windowNanos;
    private final LongSupplier clock;
    private final ConcurrentHashMap<String, ArrayDeque<Long>> accepted = new ConcurrentHashMap<>();

    @Autowired
    public UserRateLimiter(PaymentProperties properties) {
        this(properties.rateLimit().permits(), properties.rateLimit().window().toNanos(), System::nanoTime);
    }

    public UserRateLimiter(int permits, long windowNanos, LongSupplier clock) {
        this.permits = permits;
        this.windowNanos = windowNanos;
        this.clock = clock;
    }

    public void acquire(String userId) {
        long[] wait = {0};
        accepted.compute(userId, (k, times) -> {
            ArrayDeque<Long> q = times == null ? new ArrayDeque<>() : times;
            long now = clock.getAsLong();
            evict(q, now);
            if (q.size() < permits) {
                q.addLast(now);
            } else {
                wait[0] = windowNanos - (now - q.peekFirst());
            }
            return q;
        });
        if (wait[0] > 0) {
            throw new RateLimitedException(Math.max(1, Math.ceilDiv(wait[0], 1_000_000_000L)));
        }
    }

    /** 清掉已经没有记录的用户，避免内存一直增长 */
    @Scheduled(fixedDelay = 60_000)
    public void cleanUp() {
        long now = clock.getAsLong();
        for (String userId : accepted.keySet()) {
            accepted.computeIfPresent(userId, (k, q) -> {
                evict(q, now);
                return q.isEmpty() ? null : q;
            });
        }
    }

    public int trackedUsers() {
        return accepted.size();
    }

    private void evict(ArrayDeque<Long> q, long now) {
        while (!q.isEmpty() && now - q.peekFirst() >= windowNanos) {
            q.pollFirst();
        }
    }

}
