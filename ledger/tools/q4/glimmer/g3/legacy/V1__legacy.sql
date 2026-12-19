CREATE TABLE t_order (
    order_no   VARCHAR(64)    NOT NULL PRIMARY KEY,
    buyer      VARCHAR(128)   NOT NULL,
    amount     DECIMAL(12, 2) NOT NULL,
    status     VARCHAR(16)    NOT NULL,
    created_at TIMESTAMP(3)   NOT NULL
);

CREATE TABLE t_payment (
    id               BIGINT         NOT NULL PRIMARY KEY,
    order_no         VARCHAR(64)    NOT NULL,
    channel          VARCHAR(16)    NOT NULL,
    channel_trade_no VARCHAR(64),
    status           VARCHAR(16)    NOT NULL,
    amount           DECIMAL(12, 2) NOT NULL,
    created_at       TIMESTAMP(3)   NOT NULL
);
