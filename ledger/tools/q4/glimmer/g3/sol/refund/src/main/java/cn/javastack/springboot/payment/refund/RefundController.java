package cn.javastack.springboot.payment.refund;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequiredArgsConstructor
public class RefundController {

    private final RefundService refundService;

    @PostMapping("/api/refunds")
    public ResponseEntity<RefundDTO> refund(@Valid @RequestBody RefundRequest request) {
        RefundService.Result r = refundService.refund(request);
        return ResponseEntity.status(r.isNew() ? 201 : 200).body(r.refund());
    }

}
