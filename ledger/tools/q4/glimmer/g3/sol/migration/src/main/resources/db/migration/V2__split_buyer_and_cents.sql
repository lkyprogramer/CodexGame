ALTER TABLE t_order ADD COLUMN user_id VARCHAR(64);
ALTER TABLE t_order ADD COLUMN phone VARCHAR(32);
ALTER TABLE t_order ADD COLUMN amount_cents BIGINT;
ALTER TABLE t_order ADD COLUMN paid_at TIMESTAMP(3) NULL;
UPDATE t_order SET user_id = CASE WHEN LOCATE('|', buyer) = 0 THEN buyer ELSE SUBSTRING(buyer, 1, LOCATE('|', buyer) - 1) END,
    phone = CASE WHEN LOCATE('|', buyer) IN (0, CHAR_LENGTH(buyer)) THEN NULL ELSE SUBSTRING(buyer, LOCATE('|', buyer) + 1) END,
    amount_cents = amount * 100;
ALTER TABLE t_payment ADD COLUMN amount_cents BIGINT;
UPDATE t_payment SET amount_cents = amount * 100;

CREATE TABLE t_payment_removed (
    id BIGINT NOT NULL PRIMARY KEY, order_no VARCHAR(64) NOT NULL, channel VARCHAR(16) NOT NULL, channel_trade_no VARCHAR(64),
    status VARCHAR(16) NOT NULL, amount_cents BIGINT NOT NULL, created_at TIMESTAMP(3) NOT NULL
);
INSERT INTO t_payment_removed (id, order_no, channel, channel_trade_no, status, amount_cents, created_at)
SELECT id, order_no, channel, channel_trade_no, status, amount_cents, created_at FROM (
    SELECT p.*, ROW_NUMBER() OVER (PARTITION BY channel, channel_trade_no ORDER BY CASE WHEN status = 'SUCCESS' THEN 0 ELSE 1 END, created_at, id) AS rn
    FROM t_payment p WHERE channel_trade_no IS NOT NULL) x
WHERE rn > 1;
DELETE FROM t_payment WHERE id IN (SELECT id FROM t_payment_removed);
ALTER TABLE t_payment ADD CONSTRAINT uk_payment_trade UNIQUE (channel, channel_trade_no);

UPDATE t_order SET paid_at = (SELECT MIN(p.created_at) FROM t_payment p WHERE p.order_no = t_order.order_no AND p.status = 'SUCCESS');
ALTER TABLE t_order MODIFY COLUMN user_id VARCHAR(64) NOT NULL;
ALTER TABLE t_order MODIFY COLUMN amount_cents BIGINT NOT NULL;
ALTER TABLE t_payment MODIFY COLUMN amount_cents BIGINT NOT NULL;
ALTER TABLE t_order DROP COLUMN buyer;
ALTER TABLE t_order DROP COLUMN amount;
ALTER TABLE t_payment DROP COLUMN amount;
