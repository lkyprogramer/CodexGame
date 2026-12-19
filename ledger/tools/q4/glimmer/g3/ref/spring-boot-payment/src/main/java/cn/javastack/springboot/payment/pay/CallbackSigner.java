package cn.javastack.springboot.payment.pay;

import cn.javastack.springboot.payment.config.PaymentProperties;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Component;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.HexFormat;

/**
 * 回调签名：HMAC-SHA256(secret, paymentNo|channelTradeNo|status|amountCents)，小写十六进制
 */
@Component
@RequiredArgsConstructor
public class CallbackSigner {

    private final PaymentProperties properties;

    public boolean verify(CallbackRequest request) {
        String expected = sign(request.paymentNo(), request.channelTradeNo(), request.status(), request.amountCents());
        return MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8), request.sign().getBytes(StandardCharsets.UTF_8));
    }

    public String sign(String paymentNo, String channelTradeNo, String status, long amountCents) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(properties.callbackSecret().getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            String text = paymentNo + "|" + channelTradeNo + "|" + status + "|" + amountCents;
            return HexFormat.of().formatHex(mac.doFinal(text.getBytes(StandardCharsets.UTF_8)));
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

}
