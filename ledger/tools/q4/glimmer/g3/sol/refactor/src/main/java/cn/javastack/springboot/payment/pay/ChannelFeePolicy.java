package cn.javastack.springboot.payment.pay;

public interface ChannelFeePolicy {

    String channel();

    long fee(long amountCents);

}
