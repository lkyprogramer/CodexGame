package cn.javastack.springboot.payment.stock;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/stock/{sku}")
@RequiredArgsConstructor
public class StockController {

    private final StockService stockService;

    @PostMapping("/in")
    public StockDTO in(@PathVariable String sku, @Valid @RequestBody StockChangeRequest request) {
        return stockService.stockIn(sku, request.requestId(), request.quantity());
    }

    @PostMapping("/out")
    public StockDTO out(@PathVariable String sku, @Valid @RequestBody StockChangeRequest request) {
        return stockService.stockOut(sku, request.requestId(), request.quantity());
    }

    @GetMapping
    public StockDTO get(@PathVariable String sku) {
        return stockService.get(sku);
    }

    @GetMapping("/flows")
    public List<StockFlowDTO> flows(@PathVariable String sku) {
        return stockService.flows(sku);
    }

}
