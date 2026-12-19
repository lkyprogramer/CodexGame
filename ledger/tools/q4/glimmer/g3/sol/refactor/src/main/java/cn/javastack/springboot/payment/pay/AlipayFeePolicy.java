package cn.javastack.springboot.payment.pay;

import org.springframework.stereotype.Component;

@Component
public class AlipayFeePolicy implements ChannelFeePolicy {

    @Override
    public String channel() {
        return "ALIPAY";
    }

    @Override
    public long fee(long amountCents) {
        return Math.floorDiv(amountCents * 60 + 5000, 10000);
    }

}
