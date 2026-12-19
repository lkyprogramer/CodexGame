package cn.javastack.springboot.payment.pay;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/payments")
@RequiredArgsConstructor
public class PaymentController {

    private final PaymentService paymentService;

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public PaymentDTO create(@Valid @RequestBody CreatePaymentRequest request) {
        return paymentService.create(request);
    }

    @PostMapping("/callback")
    public PaymentDTO callback(@Valid @RequestBody CallbackRequest request) {
        return paymentService.callback(request);
    }

    @GetMapping("/{paymentNo}")
    public PaymentDTO get(@PathVariable String paymentNo) {
        return paymentService.get(paymentNo);
    }

}
