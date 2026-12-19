package cn.javastack.springboot.payment.pay;

import org.springframework.stereotype.Component;

@Component
public class BankCardFeePolicy implements ChannelFeePolicy {

    @Override
    public String channel() {
        return "BANK_CARD";
    }

    @Override
    public long fee(long amountCents) {
        return Math.min(Math.max(Math.floorDiv(amountCents * 50 + 5000, 10000), 10), 2500);
    }

}
