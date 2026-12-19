package cn.javastack.springboot.payment.pay;

import cn.javastack.springboot.payment.common.BizException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

@Component
public class FeeCalculator {

    private final Map<String, ChannelFeePolicy> policies;

    public FeeCalculator(List<ChannelFeePolicy> policies) {
        this.policies = policies.stream().collect(Collectors.toUnmodifiableMap(ChannelFeePolicy::channel, Function.identity()));
    }

    public long fee(String channel, long amountCents) {
        ChannelFeePolicy policy = policies.get(channel);
        if (policy == null) {
            throw new BizException(HttpStatus.UNPROCESSABLE_ENTITY, "UNKNOWN_CHANNEL", "不支持的支付渠道：" + channel);
        }
        return policy.fee(amountCents);
    }

}
