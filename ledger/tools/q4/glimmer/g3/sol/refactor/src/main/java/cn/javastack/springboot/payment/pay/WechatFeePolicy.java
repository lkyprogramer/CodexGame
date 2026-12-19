package cn.javastack.springboot.payment.pay;

import org.springframework.stereotype.Component;

@Component
public class WechatFeePolicy implements ChannelFeePolicy {

    @Override
    public String channel() {
        return "WECHAT";
    }

    @Override
    public long fee(long amountCents) {
        return Math.max(Math.floorDiv(amountCents * 60 + 5000, 10000), 1);
    }

}
