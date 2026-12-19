package cn.javastack.springboot.payment.pay;

import cn.javastack.springboot.payment.common.BizException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/**
 * 渠道手续费，单位分，四舍五入
 */
@Component
public class FeeCalculator {

    public long fee(String channel, long amountCents) {
        if ("ALIPAY".equals(channel)) {
            return Math.floorDiv(amountCents * 60 + 5000, 10000);
        } else if ("WECHAT".equals(channel)) {
            long fee = Math.floorDiv(amountCents * 60 + 5000, 10000);
            return Math.max(fee, 1);
        } else if ("BANK_CARD".equals(channel)) {
            long fee = Math.floorDiv(amountCents * 50 + 5000, 10000);
            return Math.min(Math.max(fee, 10), 2500);
        } else {
            throw new BizException(HttpStatus.UNPROCESSABLE_ENTITY, "UNKNOWN_CHANNEL", "不支持的支付渠道：" + channel);
        }
    }

}
