CREATE TABLE IF NOT EXISTS t_stock (
    sku       VARCHAR(64) NOT NULL PRIMARY KEY,
    available INT         NOT NULL,
    reserved  INT         NOT NULL
);

CREATE TABLE IF NOT EXISTS t_stock_flow (
    id         BIGINT AUTO_INCREMENT PRIMARY KEY,
    sku        VARCHAR(64)  NOT NULL,
    type       VARCHAR(16)  NOT NULL,
    quantity   INT          NOT NULL,
    biz_no     VARCHAR(64)  NOT NULL,
    created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT uk_flow UNIQUE (type, biz_no)
);

CREATE TABLE IF NOT EXISTS t_order (
    order_no     VARCHAR(64)  NOT NULL PRIMARY KEY,
    request_id   VARCHAR(64)  NOT NULL,
    user_id      VARCHAR(64)  NOT NULL,
    sku          VARCHAR(64)  NOT NULL,
    quantity     INT          NOT NULL,
    amount_cents BIGINT       NOT NULL,
    status       VARCHAR(16)  NOT NULL,
    created_at   TIMESTAMP(3) NOT NULL,
    expire_at    TIMESTAMP(3) NOT NULL,
    CONSTRAINT uk_order_request UNIQUE (request_id)
);

CREATE TABLE IF NOT EXISTS t_payment (
    payment_no       VARCHAR(64)  NOT NULL PRIMARY KEY,
    order_no         VARCHAR(64)  NOT NULL,
    channel          VARCHAR(16)  NOT NULL,
    status           VARCHAR(16)  NOT NULL,
    amount_cents     BIGINT       NOT NULL,
    fee_cents        BIGINT       NOT NULL,
    channel_trade_no VARCHAR(64),
    created_at       TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
);
