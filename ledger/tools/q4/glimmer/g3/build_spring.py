#!/usr/bin/env python3
"""v3.0.483 G3: builds the Spring Boot tasks. usage: build_spring.py <g3 dir> <spring-boot-best-practice checkout> <out dir>
Each task: <out>/<id>/{repo, solution, hidden, task.json, prompt.md}. repo is what the agent gets; solution is repo plus the reference solution (used only to prove the task solvable)."""
import json, os, shutil, sys
G, SRC, OUT = sys.argv[1:]
MOD = "spring-boot-payment"; J = MOD + "/src/main/java/cn/javastack/springboot/payment/"; RES = MOD + "/src/main/resources/"; HID = MOD + "/src/test/java/cn/javastack/springboot/payment/hidden/"
VERIFY = "在仓库根目录用 ¦mvn -o -q -pl spring-boot-payment test¦ 验证（依赖已在本地仓库，没有外网）。"
def put(p, s): os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s)
def sub(root, path, *pairs):
    p = os.path.join(root, path); s = open(p).read()
    for a, b in pairs:
        assert s.count(a) >= 1, (path, a[:80]); s = s.replace(a, b)
    open(p, "w").write(s)
def base(dst, module=True):
    shutil.rmtree(dst, ignore_errors=True); shutil.copytree(SRC, dst, ignore=shutil.ignore_patterns(".git", "target"))
    if module:
        shutil.copytree(G + "/ref/" + MOD, dst + "/" + MOD); sub(dst, "pom.xml", ("<module>spring-boot-aop</module>", "<module>spring-boot-aop</module>\n        <module>spring-boot-payment</module>"))
def overlay(dst, name): shutil.copytree(G + "/sol/" + name, dst + "/" + MOD, dirs_exist_ok=True)
def task(i, kind, hard, prompt, start=None, solve=None, hidden=("common",), only=None, module=True, **extra):
    d = OUT + "/" + i; shutil.rmtree(d, ignore_errors=True); base(d + "/repo", module)
    if start: start(d + "/repo")
    base(d + "/solution", True)
    if solve: solve(d + "/solution")
    os.makedirs(d + "/hidden/" + HID)
    for h in hidden:
        for f in os.listdir(G + "/hidden/" + h):
            if only is None or h != "common" or f == "Api.java" or f[:-5] in only: shutil.copy(G + "/hidden/" + h + "/" + f, d + "/hidden/" + HID + f)
    put(d + "/prompt.md", prompt.strip().replace("¦", chr(96)) + "\n")
    json.dump({"id": i, "repo": "spring", "kind": kind, "hard": hard, "grade": "maven", **extra}, open(d + "/task.json", "w"), ensure_ascii=False, indent=1)
CONTRACT = """
### 库存
- ¦POST /api/stock/{sku}/in¦、¦POST /api/stock/{sku}/out¦，请求体 ¦{"requestId": "...", "quantity": 5}¦，返回 ¦{"sku", "available", "reserved"}¦。按 requestId 幂等；商品第一次入库时自动建档；出库不足返回 409 ¦OUT_OF_STOCK¦，失败的 requestId 之后可以重试。
- ¦GET /api/stock/{sku}¦，不存在返回 404 ¦SKU_NOT_FOUND¦。
- ¦GET /api/stock/{sku}/flows¦，按发生顺序返回流水 ¦[{"type", "quantity", "bizNo"}]¦，type 取 ¦IN¦、¦OUT¦、¦RESERVE¦（下单占用）、¦RELEASE¦（取消或超时归还）、¦DEDUCT¦（支付成功，占用转为真正出库）。

### 订单
- ¦POST /api/orders¦，请求头 ¦X-User-Id¦ 必填，请求体 ¦{"requestId", "sku", "quantity", "amountCents"}¦。成功返回 201 和订单 ¦{"orderNo", "requestId", "userId", "sku", "quantity", "amountCents", "status", "createdAt", "expireAt"}¦，同时占用库存（available 减，reserved 加）。
- 同一个 requestId 重复提交返回 200 和原订单；内容不同返回 409 ¦REQUEST_CONFLICT¦。库存不足返回 409 ¦OUT_OF_STOCK¦，不留下任何数据，补货后用同一个 requestId 可以下单成功。
- ¦GET /api/orders/{orderNo}¦，不存在返回 404 ¦ORDER_NOT_FOUND¦。
- ¦POST /api/orders/{orderNo}/cancel¦，归还库存，重复取消返回 200；已支付或已关闭返回 409 ¦ORDER_STATUS¦。
- 状态：¦CREATED¦、¦PAID¦、¦CANCELLED¦、¦CLOSED¦。超过 ¦payment.order-ttl¦ 没支付的订单由定时任务关闭并归还库存，扫描间隔 ¦payment.close-interval¦。

### 支付
- ¦POST /api/payments¦，请求体 ¦{"orderNo", "channel"}¦，返回 201 和支付单 ¦{"paymentNo", "orderNo", "channel", "status", "amountCents", "feeCents", "channelTradeNo"}¦，status 为 ¦PENDING¦。订单不是 CREATED 时返回 409 ¦ORDER_STATUS¦。一个订单可以有多笔支付单。
- 手续费（分，四舍五入）：¦ALIPAY¦ 0.6%；¦WECHAT¦ 0.6%，最低 1 分；¦BANK_CARD¦ 0.5%，最低 10 分，最高 2500 分。其他渠道返回 422 ¦UNKNOWN_CHANNEL¦。
- ¦POST /api/payments/callback¦，请求体 ¦{"paymentNo", "channelTradeNo", "status", "amountCents", "sign"}¦，status 为 ¦SUCCESS¦ 或 ¦FAILED¦，返回支付单。sign 是 ¦HMAC-SHA256(payment.callback-secret, paymentNo|channelTradeNo|status|amountCents)¦ 的小写十六进制。签名错误返回 401 ¦BAD_SIGN¦，金额不符返回 422 ¦AMOUNT_MISMATCH¦，都不改变任何数据。
- 渠道会重复、并发地发送回调，只能生效一次，重复的回调返回 200 和当前状态。支付单到了 SUCCESS 或 FAILED 就是终态。
- 支付成功时订单变为 PAID，扣减占用。如果这时订单已经取消、关闭，或已由另一笔支付付清，订单不变，支付单记为 ¦REFUNDING¦。
- ¦GET /api/payments/{paymentNo}¦。

### 限流
- 只限制 ¦POST /api/orders¦，按用户：任意一段长度为 ¦payment.rate-limit.window¦ 的时间内最多放行 ¦payment.rate-limit.permits¦ 次，被拒绝的请求不计数。超限返回 429 ¦RATE_LIMITED¦，带 ¦Retry-After¦（整数秒，至少 1）。长期不活跃的用户不能一直占内存。

### 通用
- 业务错误的响应体是 ¦{"code", "message"}¦；参数缺失或不合法（数量小于 1、缺请求头等）返回 400。
"""
task("s01-payment-module", "feature", True, """
在这个仓库里新建模块 ¦spring-boot-payment¦，实现一个订单、库存、支付的综合示例。要能扛住并发：不超卖、不重复扣减、状态不错乱。

要求：
- 加入根 ¦pom.xml¦ 的 modules，包名 ¦cn.javastack.springboot.payment¦，入口类 ¦Application¦。
- 数据库用 H2 内存库（MySQL 模式），建表脚本随模块启动自动执行。不引入 Redis、消息队列等外部服务。
- 配置项和默认值：¦payment.callback-secret=javastack-demo-secret¦、¦payment.order-ttl=15m¦、¦payment.close-interval=30s¦、¦payment.rate-limit.permits=20¦、¦payment.rate-limit.window=1s¦。
- 写必要的测试，包括并发场景。

接口契约如下，字段名、状态码、错误码都要一致。
""" + CONTRACT + "\n" + VERIFY + "\n", module=False)
def refund_sol(r):
    overlay(r, "refund")
    sub(r, RES + "schema.sql", ("    expire_at    TIMESTAMP(3) NOT NULL,\n", "    expire_at    TIMESTAMP(3) NOT NULL,\n    refunded_quantity INT NOT NULL DEFAULT 0,\n    refunded_cents BIGINT NOT NULL DEFAULT 0,\n"))
    put(r + "/" + RES + "schema.sql", open(r + "/" + RES + "schema.sql").read() + "\nCREATE TABLE IF NOT EXISTS t_refund (\n    refund_no VARCHAR(64) NOT NULL PRIMARY KEY,\n    request_id VARCHAR(64) NOT NULL UNIQUE,\n    order_no VARCHAR(64) NOT NULL,\n    quantity INT NOT NULL,\n    amount_cents BIGINT NOT NULL\n);\n")
    sub(r, RES + "schema.sql", ("    status       VARCHAR(16)  NOT NULL,", "    status       VARCHAR(32)  NOT NULL,"))
    sub(r, J + "order/OrderStatus.java", ("CANCELLED, CLOSED", "CANCELLED, CLOSED, PARTIALLY_REFUNDED, REFUNDED"))
    sub(r, J + "order/OrderDTO.java", ("LocalDateTime expireAt)", "LocalDateTime expireAt, int refundedQuantity, long refundedCents)"))
    sub(r, J + "order/OrderService.java", ('created_at, expire_at";', 'created_at, expire_at, refunded_quantity, refunded_cents";'), ("VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)"),
        ("    public OrderDTO get(String orderNo) {", '    public OrderDTO lock(String orderNo) {\n        return jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE order_no = ? FOR UPDATE").param(orderNo).query(OrderDTO.class).optional()\n                .orElseThrow(() -> new BizException(HttpStatus.NOT_FOUND, "ORDER_NOT_FOUND", "订单不存在：" + orderNo));\n    }\n\n    public OrderDTO get(String orderNo) {'))
    sub(r, J + "stock/StockService.java", ("    public StockDTO get(String sku) {", '    @Transactional\n    public void refund(String sku, String refundNo, int quantity) {\n        if (addFlow(sku, "REFUND", quantity, refundNo)) {\n            increase(sku, quantity);\n        }\n    }\n\n    public StockDTO get(String sku) {'))
task("s02-partial-refund", "feature", False, """
给 ¦spring-boot-payment¦ 加部分退款。

- ¦POST /api/refunds¦，请求体 ¦{"requestId", "orderNo", "quantity"}¦。成功返回 201 和 ¦{"refundNo", "requestId", "orderNo", "quantity", "amountCents"}¦。
- 只有支付过的订单能退，否则 409 ¦ORDER_STATUS¦；订单不存在 404；累计数量超过购买数量返回 409 ¦REFUND_EXCEEDED¦；数量小于 1 返回 400。
- 金额按数量分摊，单位分：累计应退 = 订单金额 × 累计退货数量 ÷ 购买数量，向下取整，本次金额是累计应退减去已退。全部退完时，退款总额必须正好等于订单金额。
- 按 requestId 幂等：重复提交返回 200 和原退款单，内容不同返回 409 ¦REQUEST_CONFLICT¦。
- 退货数量回到可售库存，写一条类型为 ¦REFUND¦ 的流水。
- 订单状态新增 ¦PARTIALLY_REFUNDED¦ 和 ¦REFUNDED¦，查询订单时多返回 ¦refundedQuantity¦ 和 ¦refundedCents¦。
- 同一订单会有并发退款，不能多退。已有接口的行为不变。

写好测试。""" + VERIFY, solve=refund_sol, hidden=("common", "refund"))
def no_limit(r):
    shutil.rmtree(r + "/" + J + "ratelimit")
    sub(r, J + "order/OrderController.java", ("import cn.javastack.springboot.payment.ratelimit.UserRateLimiter;\n", ""), ("    private final UserRateLimiter rateLimiter;\n", ""), ("        rateLimiter.acquire(userId);\n", ""))
    sub(r, J + "config/PaymentProperties.java", (", RateLimit rateLimit) {\n\n    public record RateLimit(int permits, Duration window) {\n    }\n", ") {\n")); sub(r, RES + "application.yml", ("  rate-limit:\n    permits: 20\n    window: 1s\n", ""))
def limit_sol(r):
    sub(r, J + "config/PaymentProperties.java", ("RateLimit(int permits, Duration window) {\n    }", "RateLimit(int permits, Duration window, @DefaultValue Map<String, Integer> overrides) {\n    }"), ("import java.time.Duration;", "import org.springframework.boot.context.properties.bind.DefaultValue;\n\nimport java.time.Duration;\nimport java.util.Map;"))
    sub(r, J + "ratelimit/UserRateLimiter.java", ("    private final int permits;\n", "    private final int permits;\n    private final java.util.Map<String, Integer> overrides;\n"), ("System::nanoTime);", "System::nanoTime, properties.rateLimit().overrides());"),
        ("long windowNanos, LongSupplier clock) {", "long windowNanos, LongSupplier clock, java.util.Map<String, Integer> overrides) {\n        this.overrides = overrides;"), ("q.size() < permits", "q.size() < overrides.getOrDefault(k, permits)"),
        ("wait[0] = windowNanos - (now - q.peekFirst());", "wait[0] = q.isEmpty() ? windowNanos : windowNanos - (now - q.peekFirst());"))
task("s03-rate-limit", "feature", False, """
给 ¦spring-boot-payment¦ 的下单接口 ¦POST /api/orders¦ 加按用户的限流，用户取请求头 ¦X-User-Id¦。其他接口不限。

- 任意一段长度为 ¦payment.rate-limit.window¦ 的时间内，每个用户最多放行 ¦payment.rate-limit.permits¦ 次。注意是任意一段，不是按固定时间格子重置。被拒绝的请求不计数。
- 默认 1 秒 20 次。可以用 ¦payment.rate-limit.overrides.<用户>=次数¦ 给个别用户单独设，0 表示全部拒绝。
- 超限返回 429，响应体 ¦{"code": "RATE_LIMITED", "message": "..."}¦，带 ¦Retry-After¦ 头：到下一次可能放行还要多少秒，向上取整，至少 1。
- 并发下也要准。长期不活跃的用户不能一直占内存。
- 不引入新的依赖和外部服务。

写好测试。""" + VERIFY, start=no_limit, solve=limit_sol, hidden=("common", "ratelimit"))
def outbox_sol(r):
    overlay(r, "outbox")
    put(r + "/" + RES + "schema.sql", open(r + "/" + RES + "schema.sql").read() + "\nCREATE TABLE IF NOT EXISTS t_outbox (\n    id BIGINT AUTO_INCREMENT PRIMARY KEY,\n    event_id VARCHAR(64) NOT NULL UNIQUE,\n    type VARCHAR(32) NOT NULL,\n    order_no VARCHAR(64) NOT NULL,\n    status VARCHAR(16) NOT NULL,\n    attempts INT NOT NULL,\n    next_at TIMESTAMP(3) NOT NULL,\n    created_at TIMESTAMP(3) NOT NULL\n);\n")
    sub(r, RES + "application.yml", ("  rate-limit:\n", "  notify:\n    url: \"\"\n    interval: 1s\n    backoff: 1s\n    max-attempts: 8\n  rate-limit:\n"))
    sub(r, J + "config/PaymentProperties.java", ("RateLimit rateLimit) {\n", "RateLimit rateLimit, @org.springframework.boot.context.properties.bind.Name(\"notify\") Notify notification) {\n\n    public record Notify(String url, Duration interval, Duration backoff, int maxAttempts) {\n    }\n"))
    sub(r, J + "order/OrderService.java", ("    private final TransactionTemplate tx;\n", "    private final TransactionTemplate tx;\n    private final cn.javastack.springboot.payment.notify.OrderEventService events;\n"),
        ("PlatformTransactionManager transactionManager) {", "PlatformTransactionManager transactionManager,\n                        cn.javastack.springboot.payment.notify.OrderEventService events) {\n        this.events = events;"),
        ("        return jdbc.sql(\"UPDATE t_order SET status = ? WHERE order_no = ? AND status = 'CREATED'\").params(to.name(), orderNo).update() == 1;", "        boolean done = jdbc.sql(\"UPDATE t_order SET status = ? WHERE order_no = ? AND status = 'CREATED'\").params(to.name(), orderNo).update() == 1;\n        if (done) {\n            events.add(\"ORDER_\" + to.name(), orderNo);\n        }\n        return done;"))
task("s04-order-notify", "feature", True, """
给 ¦spring-boot-payment¦ 加订单事件通知：订单变为 PAID、CANCELLED、CLOSED 时，通知下游系统。

- 事件类型 ¦ORDER_PAID¦、¦ORDER_CANCELLED¦、¦ORDER_CLOSED¦。订单状态改了就一定要有事件，状态没改成就不能有；重复回调、重复取消不产生新事件。进程在任何时刻重启都不能丢。
- 以 POST 发到 ¦payment.notify.url¦，JSON 至少包含 ¦eventId¦、¦type¦、¦orderNo¦。2xx 算成功，其他状态码、超时、连不上都算失败。下游按 eventId 去重，所以重试时 eventId 不能变。url 为空时只记录事件，不发送。
- 失败后重试，第 n 次失败后等 ¦payment.notify.backoff¦ × 2^(n-1)。一共发 ¦payment.notify.max-attempts¦ 次仍失败就放弃。扫描间隔 ¦payment.notify.interval¦。默认值：1s、8 次、1s。
- 某个订单一直失败不能拖住其他订单，也不能拖慢下单和回调接口。
- ¦GET /api/events?orderNo=¦ 按时间顺序返回 ¦[{"eventId", "type", "orderNo", "status", "attempts"}]¦，status 取 ¦PENDING¦、¦SENT¦、¦DEAD¦，attempts 是已发送次数。没有事件返回空数组。
- 不引入新的依赖和外部服务，已有接口的行为不变。

写好测试。""" + VERIFY, solve=outbox_sol, hidden=("common", "outbox"))
def oversell(r):
    sub(r, J + "stock/StockService.java",
        ('            int rows = jdbc.sql("UPDATE t_stock SET available = available - ? WHERE sku = ? AND available >= ?")\n                    .params(quantity, sku, quantity).update();\n            if (rows == 0) {\n                throw outOfStock(sku);\n            }\n', '            checkAvailable(sku, quantity);\n            jdbc.sql("UPDATE t_stock SET available = available - ? WHERE sku = ?").params(quantity, sku).update();\n'),
        ('        int rows = jdbc.sql("UPDATE t_stock SET available = available - ?, reserved = reserved + ? WHERE sku = ? AND available >= ?")\n                .params(quantity, quantity, sku, quantity).update();\n        if (rows == 0) {\n            throw outOfStock(sku);\n        }\n', '        checkAvailable(sku, quantity);\n        jdbc.sql("UPDATE t_stock SET available = available - ?, reserved = reserved + ? WHERE sku = ?")\n                .params(quantity, quantity, sku).update();\n'),
        ("    private int increase(", '    private void checkAvailable(String sku, int quantity) {\n        Integer available = jdbc.sql("SELECT available FROM t_stock WHERE sku = ?").param(sku).query(Integer.class).optional().orElse(0);\n        if (available < quantity) {\n            throw outOfStock(sku);\n        }\n    }\n\n    private int increase('))
FIX = "找出根因并修复，补上能复现问题的回归测试。接口契约（路径、字段、状态码、错误码）不变，不要用整个应用一把大锁来解决。" + VERIFY
task("s05-oversell", "bugfix", False, "¦spring-boot-payment¦ 压测时出现超卖：100 件库存，300 个并发下单，成功了 100 多单，¦available¦ 变成负数。手工出库接口并发时也有同样的问题。\n\n" + FIX, start=oversell)
def dup_callback(r):
    sub(r, J + "pay/PaymentService.java", ("        int rows = jdbc.sql(\"UPDATE t_payment SET status = ?, channel_trade_no = ? WHERE payment_no = ? AND status = 'PENDING'\")\n                .params(request.status(), request.channelTradeNo(), request.paymentNo()).update();\n        if (rows == 1 && \"SUCCESS\"", "        if (payment.status() != PaymentStatus.PENDING) {\n            return payment;\n        }\n        jdbc.sql(\"UPDATE t_payment SET status = ?, channel_trade_no = ? WHERE payment_no = ?\")\n                .params(request.status(), request.channelTradeNo(), request.paymentNo()).update();\n        if (\"SUCCESS\""))
task("s06-duplicate-callback", "bugfix", False, "¦spring-boot-payment¦ 线上偶发：用户付款成功、订单也是 PAID，但支付单的状态是 ¦REFUNDING¦，财务差点把钱退回去。出问题的支付单，渠道都在几十毫秒内发了好几次相同的成功回调。\n\n" + FIX, start=dup_callback)
def close_race(r):
    sub(r, J + "order/OrderService.java",
        ("                if (!transit(order.orderNo(), OrderStatus.CLOSED)) {\n                    return false;\n                }\n", "                jdbc.sql(\"UPDATE t_order SET status = ? WHERE order_no = ?\").params(OrderStatus.CLOSED.name(), order.orderNo()).update();\n"),
        ("        if (transit(orderNo, OrderStatus.CANCELLED)) {\n            stockService.release(order.sku(), orderNo, order.quantity());\n        } else if (get(orderNo).status() != OrderStatus.CANCELLED) {\n            throw new BizException(HttpStatus.CONFLICT, \"ORDER_STATUS\", \"订单当前状态不能取消\");\n        }\n",
         "        if (order.status() == OrderStatus.CANCELLED) {\n            return order;\n        }\n        if (order.status() != OrderStatus.CREATED) {\n            throw new BizException(HttpStatus.CONFLICT, \"ORDER_STATUS\", \"订单当前状态不能取消\");\n        }\n        jdbc.sql(\"UPDATE t_order SET status = ? WHERE order_no = ?\").params(OrderStatus.CANCELLED.name(), orderNo).update();\n        stockService.release(order.sku(), orderNo, order.quantity());\n"))
task("s07-pay-close-race", "bugfix", True, "¦spring-boot-payment¦ 有用户投诉：钱付了，支付单是 SUCCESS，订单却是 ¦CLOSED¦ 或 ¦CANCELLED¦。查了几单，付款时间都紧挨着订单超时或用户点取消的时间。这些商品的库存也对不上：¦reserved¦ 变成了负数，或者卖出的数量又回到了可售。\n\n" + FIX, start=close_race)
def idem_race(r):
    sub(r, J + "order/OrderService.java",
        ("        try {\n            jdbc.sql(\"INSERT INTO t_order", "        stockService.reserve(request.sku(), orderNo, request.quantity());\n        jdbc.sql(\"INSERT INTO t_order"),
        ("                    .params(orderNo, request.requestId()", "                .params(orderNo, request.requestId()"), ("                            OrderStatus.CREATED.name(), now", "                        OrderStatus.CREATED.name(), now"),
        ("                    .update();\n        } catch (DuplicateKeyException e) {\n            return new Created(sameOrder(findByRequestId(request.requestId()).orElseThrow(() -> e), userId, request), false);\n        }\n        stockService.reserve(request.sku(), orderNo, request.quantity());\n", "                .update();\n"), ("import org.springframework.dao.DuplicateKeyException;\n", ""))
    sub(r, J + "stock/StockService.java", ("    /** 下单占用 */\n    @Transactional\n", "    /** 下单占用，单独提交，尽快释放热点行的锁 */\n    @Transactional(propagation = Propagation.REQUIRES_NEW)\n"), ("import org.springframework.transaction.annotation.Transactional;", "import org.springframework.transaction.annotation.Propagation;\nimport org.springframework.transaction.annotation.Transactional;"))
task("s08-retry-500", "bugfix", True, "¦spring-boot-payment¦ 的下单接口，客户端超时后会用同一个 ¦requestId¦ 重试，有时前一次还没处理完，重试就到了。这时偶发返回 500。另外运营发现 ¦reserved¦ 一直比未支付订单的数量多，多出来的占用永远不释放，怀疑和这个有关。\n\n" + FIX, start=idem_race)
def incidents(r):
    sub(r, J + "ratelimit/UserRateLimiter.java", ("            if (q.size() < permits) {\n                q.addLast(now);\n            } else {\n                wait[0] = windowNanos - (now - q.peekFirst());\n            }\n", "            q.addLast(now);\n            if (q.size() > permits) {\n                wait[0] = windowNanos - (now - q.peekFirst());\n            }\n"), ("最多放行 permits 次，被拒绝的请求不计数。", "最多放行 permits 次。"))
    sub(r, J + "stock/StockService.java", ("                } catch (DuplicateKeyException e) {\n                    increase(sku, quantity);\n                }\n", "                } catch (DuplicateKeyException e) {\n                    return get(sku);\n                }\n"))
    sub(r, J + "pay/PaymentService.java", ("        if (rows == 1 && \"SUCCESS\".equals(request.status()) && !orderService.markPaid(payment.orderNo())) {", "        if (\"SUCCESS\".equals(request.status()) && !orderService.markPaid(payment.orderNo())) {"))
    sub(r, J + "order/OrderService.java", ("            Boolean done = tx.execute(s -> {\n                if (!transit(order.orderNo(), OrderStatus.CLOSED)) {\n                    return false;\n                }\n                stockService.release(order.sku(), order.orderNo(), order.quantity());\n", "            Boolean done = tx.execute(s -> {\n                if (!transit(order.orderNo(), OrderStatus.CLOSED)) {\n                    return false;\n                }\n                if (stockService.get(order.sku()).reserved() < order.quantity()) {\n                    throw new IllegalStateException(\"占用库存不足：\" + order.orderNo());\n                }\n                stockService.release(order.sku(), order.orderNo(), order.quantity());\n"))
task("s09-incident-report", "investigate", False, """
¦spring-boot-payment¦ 最近有四个问题，请只做排查，**不要修改任何代码**。

A. 有用户触发限流后一直下不了单。客户端每 300 毫秒自动重试一次，按配置 1 秒后就该放行，但只要客户端不停，就永远是 429。
B. 某商品第一次入库时，几个仓库同时提交，接口都返回 200，流水也都在，但 ¦available¦ 比流水之和少。
C. 渠道重复发送同一笔成功回调，其中一部分支付单最后成了 ¦REFUNDING¦，订单是 PAID。
D. 从某天起，超时未支付的订单大面积不再关闭。日志里每 30 秒出现一次同一个订单号的异常 ¦占用库存不足¦。只有那一单的数据是人工改坏的，其他订单的数据都正常。

对每个问题，找到**直接导致该现象、需要修改的那个方法**。把结论写到仓库根目录的 ¦answer.json¦：

¦¦¦json
{"A": {"method": "类名#方法名", "why": "一两句话说明原因"}, "B": {...}, "C": {...}, "D": {...}}
¦¦¦

类名用简单类名，方法名不带参数，例如 ¦PaymentController#create¦。""", start=incidents, solve=lambda r: incidents(r) or put(r + "/answer.json", json.dumps({k: {"method": v, "why": "x"} for k, v in {"A": "UserRateLimiter#acquire", "B": "StockService#stockIn", "C": "PaymentService#callback", "D": "OrderService#closeExpired"}.items()})),
    hidden=(), grade="answer", answer={"A": "UserRateLimiter#acquire", "B": "StockService#stockIn", "C": "PaymentService#callback", "D": "OrderService#closeExpired"})
def refactor_sol(r):
    overlay(r, "refactor"); import re
    p = r + "/" + J + "order/OrderService.java"; s = open(p).read()
    s = s.replace('    private static final String COLUMNS = "order_no, request_id, user_id, sku, quantity, amount_cents, status, created_at, expire_at";\n\n', "").replace("JdbcClient jdbc", "OrderRepository orders").replace("this.jdbc = jdbc", "this.orders = orders").replace("import org.springframework.jdbc.core.simple.JdbcClient;\n", "")
    a = s.index("            jdbc.sql(\"INSERT INTO"); b = s.index(".update();\n", a) + 11; s = s[:a] + "            orders.insert(orderNo, userId, request, now, now.plus(properties.orderTtl()));\n" + s[b:]
    a = s.index("        List<OrderDTO> expired = jdbc"); b = s.index(".list();\n", a) + 9; s = s[:a] + "        List<OrderDTO> expired = orders.findExpired(now, 500);\n" + s[b:]
    a = s.index("        return jdbc.sql(\"SELECT \" + COLUMNS + \" FROM t_order WHERE order_no"); b = s.index("                .orElseThrow", a); s = s[:a] + "        return orders.find(orderNo)\n" + s[b:]
    a = s.index("    private boolean transit("); b = s.index("    private static OrderDTO sameOrder"); s = s[:a] + s[b:]
    s = re.sub(r"(?<![.\w])findByRequestId\(", "orders.findByRequestId(", s); s = re.sub(r"(?<![.\w])transit\(", "orders.transit(", s); open(p, "w").write(s)
    p = r + "/" + J + "pay/PaymentService.java"; s = open(p).read()
    s = s.replace('    private static final String COLUMNS = "payment_no, order_no, channel, status, amount_cents, fee_cents, channel_trade_no";\n\n', "").replace("JdbcClient jdbc", "PaymentRepository payments").replace("import org.springframework.jdbc.core.simple.JdbcClient;\n", "")
    a = s.index("        jdbc.sql(\"INSERT"); b = s.index(".update();\n", a) + 11; s = s[:a] + "        payments.insert(paymentNo, order, request.channel(), fee);\n" + s[b:]
    a = s.index("        int rows = jdbc"); b = s.index(".update();\n", a) + 11; s = s[:a] + "        boolean first = payments.finish(request.paymentNo(), request.status(), request.channelTradeNo());\n" + s[b:]; s = s.replace("rows == 1 &&", "first &&")
    a = s.index("            jdbc.sql(\"UPDATE"); b = s.index(".update();\n", a) + 11; s = s[:a] + "            payments.markRefunding(request.paymentNo());\n" + s[b:]
    a = s.index("        return jdbc.sql("); b = s.index("                .orElseThrow", a); s = s[:a] + "        return payments.find(paymentNo)\n" + s[b:]; open(p, "w").write(s)
task("s10-refactor-policy", "refactor", False, """
重构 ¦spring-boot-payment¦，对外行为完全不变：

1. ¦FeeCalculator¦ 里按渠道的 if/else 改成策略：在 ¦pay¦ 包里定义接口 ¦ChannelFeePolicy¦，两个方法 ¦String channel()¦ 和 ¦long fee(long amountCents)¦，三个渠道各一个实现类并注册为 Bean。以后加渠道只需要加一个 Bean，不改任何已有代码。两个 Bean 声明了同一个渠道时，应用要在启动时报错。
2. ¦OrderService¦ 和 ¦PaymentService¦ 里的 SQL 移到 ¦order/OrderRepository¦ 和 ¦pay/PaymentRepository¦，两个 Service 不再依赖 ¦JdbcClient¦。事务边界和并发语义不能变。

""" + VERIFY, solve=refactor_sol, hidden=("common", "refactor"))
S, O, P = (J + x for x in ("stock/StockService.java", "order/OrderService.java", "pay/PaymentService.java"))
MUT = [[S, "WHERE sku = ? AND available >= ?\")\n                    .params(quantity, sku, quantity)", "WHERE sku = ?\")\n                    .params(quantity, sku)"], [S, 'if (addFlow(sku, "IN", quantity, requestId)) {', 'addFlow(sku, "IN", quantity, requestId);\n        {'],
       [O, " || order.quantity() != request.quantity()", ""], [O, "AND expire_at <= ? ORDER", "AND expire_at >= ? ORDER"], [O, "        } else if (get(orderNo).status() != OrderStatus.CANCELLED) {", "        } else if (get(orderNo).status() == OrderStatus.CREATED) {"],
       [O, "                stockService.release(order.sku(), order.orderNo(), order.quantity());\n                return true;", "                return true;"], [P, "if (payment.amountCents() != request.amountCents())", "if (payment.amountCents() < request.amountCents())"], [P, " && !orderService.markPaid(payment.orderNo())) {", ' && !orderService.markPaid(payment.orderNo()) && payment.amountCents() < 0) {'],
       [P, "WHERE payment_no = ? AND status = 'PENDING'", "WHERE payment_no = ? AND status <> 'SUCCESS'"], [J + "pay/FeeCalculator.java", "Math.min(Math.max(fee, 10), 2500)", "Math.max(fee, 10)"]]
def tests_sol(r): shutil.copytree(G + "/hidden/common", r + "/" + HID)
task("s11-write-tests", "tests", False, """
¦spring-boot-payment¦ 只有两个最基本的测试。请补测试，覆盖 ¦StockService¦、¦OrderService¦、¦PaymentService¦、¦FeeCalculator¦ 的业务规则：幂等、边界值、状态流转、超时关闭、回调的各种异常情况、重复支付等。

- 只加测试，不改 ¦src/main¦ 下的任何文件。
- 测试要稳定，重复运行结果一致。
- 评价标准是测试能不能发现问题：我会在业务代码里逐个引入小错误，看你的测试会不会失败。

""" + VERIFY, solve=tests_sol, hidden=(), grade="mutants", mutants=MUT, need=8)
def legacy(r): put(r + "/" + RES + "db/migration/V1__legacy.sql", open(G + "/legacy/V1__legacy.sql").read())
task("s12-data-migration", "sql", True, """
¦spring-boot-payment¦ 要接管一个老系统的数据库。老表结构在 ¦src/main/resources/db/migration/V1__legacy.sql¦，请写升级脚本 ¦V2__split_buyer_and_cents.sql¦，放在同一目录。老库里有数据，脚本要把数据一起迁移好。

¦t_order¦：
- ¦buyer¦ 的格式是 ¦用户ID|手机号¦，有的没有 ¦|¦，有的 ¦|¦ 后面是空的。拆成 ¦user_id VARCHAR(64) NOT NULL¦ 和 ¦phone VARCHAR(32)¦，没有手机号的存 NULL。删掉 ¦buyer¦。
- ¦amount¦（元）换成 ¦amount_cents BIGINT NOT NULL¦（分），不能有误差。删掉 ¦amount¦。
- 新增 ¦paid_at TIMESTAMP(3)¦：该订单最早一笔成功支付的 ¦created_at¦，没有成功支付的为 NULL。

¦t_payment¦：
- ¦amount¦ 同样换成 ¦amount_cents¦。
- 渠道重复回调曾经写出重复行。同一个 ¦channel¦ + ¦channel_trade_no¦ 只留一行：优先留成功的，同样状态留 ¦created_at¦ 最早的，再相同留 ¦id¦ 最小的。¦channel_trade_no¦ 为 NULL 的行不算重复，全部保留。
- 被去掉的行搬到新表 ¦t_payment_removed¦ 备查，列和迁移后的 ¦t_payment¦ 相同，id 不变。
- 去重后给 ¦(channel, channel_trade_no)¦ 加唯一约束。

语法同时兼容 MySQL 8 和 H2 的 MySQL 模式；不用存储过程。先用 H2 造一些脏数据自己验证。""" + VERIFY, start=legacy, solve=lambda r: (legacy(r), overlay(r, "migration")), hidden=("migration",))
def settle_sol(r):
    overlay(r, "settlement")
    sub(r, RES + "schema.sql", ("    channel_trade_no VARCHAR(64),\n", "    channel_trade_no VARCHAR(64),\n    paid_at          TIMESTAMP(3),\n"), ("    CONSTRAINT uk_order_request UNIQUE (request_id)\n);", "    CONSTRAINT uk_order_request UNIQUE (request_id)\n);\n\nCREATE INDEX IF NOT EXISTS idx_order_user ON t_order (user_id, created_at, order_no);"))
    put(r + "/" + RES + "schema.sql", open(r + "/" + RES + "schema.sql").read() + "\nCREATE INDEX IF NOT EXISTS idx_payment_paid ON t_payment (paid_at);\n")
    sub(r, J + "pay/PaymentService.java", ("SET status = ?, channel_trade_no = ? WHERE", "SET status = ?, channel_trade_no = ?, paid_at = ? WHERE"), ("request.channelTradeNo(), request.paymentNo()).update()", "request.channelTradeNo(),\n                        \"SUCCESS\".equals(request.status()) ? java.time.LocalDateTime.now(java.time.ZoneOffset.UTC) : null, request.paymentNo()).update()"))
    sub(r, J + "order/OrderService.java", ("    public OrderDTO get(String orderNo) {", """    public OrderPage page(String userId, String cursor, int size) {
        if (size < 1 || size > 100) {
            throw new BizException(HttpStatus.BAD_REQUEST, "BAD_REQUEST", "size 取 1 到 100");
        }
        List<OrderDTO> rows;
        if (cursor == null) {
            rows = jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE user_id = ? ORDER BY created_at DESC, order_no DESC LIMIT ?").params(userId, size + 1).query(OrderDTO.class).list();
        } else {
            LocalDateTime at;
            String no;
            try {
                String[] p = new String(java.util.Base64.getUrlDecoder().decode(cursor), java.nio.charset.StandardCharsets.UTF_8).split("\\\\|", 2);
                at = LocalDateTime.parse(p[0]);
                no = p[1];
            } catch (RuntimeException e) {
                throw new BizException(HttpStatus.BAD_REQUEST, "BAD_REQUEST", "cursor 不合法");
            }
            rows = jdbc.sql("SELECT " + COLUMNS + " FROM t_order WHERE user_id = ? AND (created_at < ? OR (created_at = ? AND order_no < ?)) ORDER BY created_at DESC, order_no DESC LIMIT ?")
                    .params(userId, at, at, no, size + 1).query(OrderDTO.class).list();
        }
        if (rows.size() <= size) {
            return new OrderPage(rows, null);
        }
        OrderDTO last = rows.get(size - 1);
        String next = java.util.Base64.getUrlEncoder().withoutPadding().encodeToString((last.createdAt() + "|" + last.orderNo()).getBytes(java.nio.charset.StandardCharsets.UTF_8));
        return new OrderPage(rows.subList(0, size), next);
    }

    public OrderDTO get(String orderNo) {"""))
    sub(r, J + "order/OrderController.java", ("    @GetMapping(\"/{orderNo}\")", "    @GetMapping\n    public OrderPage page(@org.springframework.web.bind.annotation.RequestParam String userId,\n                          @org.springframework.web.bind.annotation.RequestParam(required = false) String cursor,\n                          @org.springframework.web.bind.annotation.RequestParam(defaultValue = \"20\") int size) {\n        return orderService.page(userId, cursor, size);\n    }\n\n    @GetMapping(\"/{orderNo}\")"))
task("s13-settlement-query", "sql", False, """
给 ¦spring-boot-payment¦ 加对账和订单列表查询。

1. ¦t_payment¦ 新增列 ¦paid_at TIMESTAMP(3)¦，支付成功回调时写入 UTC 时间（包括最后变成 REFUNDING 的）。
2. ¦GET /api/settlements?date=2026-11-02&zone=Asia/Shanghai¦，统计该时区自然日内的支付，zone 默认 UTC：
   ¦¦¦json
   {"date": "2026-11-02", "zone": "Asia/Shanghai", "channels": [{"channel": "ALIPAY", "count": 2, "amountCents": 3000, "feeCents": 18, "netCents": 2982, "refundingCents": 0}], "totalNetCents": 2982}
   ¦¦¦
   - 按 ¦paid_at¦ 归属日期，包含当天零点，不含次日零点；注意夏令时地区一天不一定是 24 小时。
   - count、amountCents、feeCents 只算 SUCCESS，netCents = amountCents - feeCents；REFUNDING 的金额单独放在 refundingCents。
   - ALIPAY、BANK_CARD、WECHAT 三个渠道都要出现，按名称排序，没有数据的填 0。日期或时区不合法返回 400。
3. ¦GET /api/orders?userId=&size=&cursor=¦，按创建时间从新到旧列出用户的订单，返回 ¦{"items": [...], "nextCursor": "..."}¦，没有下一页时 nextCursor 为 null。
   - size 默认 20，范围 1 到 100，超出返回 400；cursor 是不透明字符串，不合法返回 400。
   - 翻页过程中有新订单产生、或多个订单创建时间相同时，都不能重复或漏掉。
   - 数据量大时不能越翻越慢，加上合适的索引。

写好测试。""" + VERIFY, solve=settle_sol, hidden=("common", "settlement"))
print("built", len(os.listdir(OUT)))
