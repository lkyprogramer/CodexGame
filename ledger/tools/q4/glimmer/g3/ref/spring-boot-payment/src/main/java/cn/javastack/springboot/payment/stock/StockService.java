package cn.javastack.springboot.payment.stock;

import cn.javastack.springboot.payment.common.BizException;
import lombok.RequiredArgsConstructor;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * 库存：available 可售，reserved 已被未支付订单占用。每次变动都写一条流水，(type, biz_no) 唯一，保证幂等。
 */
@Service
@RequiredArgsConstructor
public class StockService {

    private final JdbcClient jdbc;

    /** 入库 */
    @Transactional
    public StockDTO stockIn(String sku, String requestId, int quantity) {
        if (addFlow(sku, "IN", quantity, requestId)) {
            if (increase(sku, quantity) == 0) {
                try {
                    jdbc.sql("INSERT INTO t_stock (sku, available, reserved) VALUES (?, ?, 0)").params(sku, quantity).update();
                } catch (DuplicateKeyException e) {
                    increase(sku, quantity);
                }
            }
        }
        return get(sku);
    }

    /** 手工出库 */
    @Transactional
    public StockDTO stockOut(String sku, String requestId, int quantity) {
        if (addFlow(sku, "OUT", quantity, requestId)) {
            int rows = jdbc.sql("UPDATE t_stock SET available = available - ? WHERE sku = ? AND available >= ?")
                    .params(quantity, sku, quantity).update();
            if (rows == 0) {
                throw outOfStock(sku);
            }
        }
        return get(sku);
    }

    /** 下单占用 */
    @Transactional
    public void reserve(String sku, String orderNo, int quantity) {
        int rows = jdbc.sql("UPDATE t_stock SET available = available - ?, reserved = reserved + ? WHERE sku = ? AND available >= ?")
                .params(quantity, quantity, sku, quantity).update();
        if (rows == 0) {
            throw outOfStock(sku);
        }
        addFlow(sku, "RESERVE", quantity, orderNo);
    }

    /** 取消或超时关闭，归还占用 */
    @Transactional
    public void release(String sku, String orderNo, int quantity) {
        if (addFlow(sku, "RELEASE", quantity, orderNo)) {
            jdbc.sql("UPDATE t_stock SET available = available + ?, reserved = reserved - ? WHERE sku = ?")
                    .params(quantity, quantity, sku).update();
        }
    }

    /** 支付成功，占用转为真正出库 */
    @Transactional
    public void deduct(String sku, String orderNo, int quantity) {
        if (addFlow(sku, "DEDUCT", quantity, orderNo)) {
            jdbc.sql("UPDATE t_stock SET reserved = reserved - ? WHERE sku = ?").params(quantity, sku).update();
        }
    }

    public StockDTO get(String sku) {
        return jdbc.sql("SELECT sku, available, reserved FROM t_stock WHERE sku = ?").param(sku).query(StockDTO.class).optional()
                .orElseThrow(() -> new BizException(HttpStatus.NOT_FOUND, "SKU_NOT_FOUND", "商品不存在：" + sku));
    }

    public List<StockFlowDTO> flows(String sku) {
        return jdbc.sql("SELECT type, quantity, biz_no FROM t_stock_flow WHERE sku = ? ORDER BY id").param(sku).query(StockFlowDTO.class).list();
    }

    private int increase(String sku, int quantity) {
        return jdbc.sql("UPDATE t_stock SET available = available + ? WHERE sku = ?").params(quantity, sku).update();
    }

    private boolean addFlow(String sku, String type, int quantity, String bizNo) {
        try {
            jdbc.sql("INSERT INTO t_stock_flow (sku, type, quantity, biz_no) VALUES (?, ?, ?, ?)").params(sku, type, quantity, bizNo).update();
            return true;
        } catch (DuplicateKeyException e) {
            return false;
        }
    }

    private static BizException outOfStock(String sku) {
        return new BizException(HttpStatus.CONFLICT, "OUT_OF_STOCK", "库存不足：" + sku);
    }

}
