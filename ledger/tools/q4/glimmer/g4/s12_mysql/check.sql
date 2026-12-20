SELECT order_no, user_id, phone, amount_cents, paid_at FROM t_order ORDER BY order_no;
SELECT id, amount_cents, status FROM t_payment ORDER BY id;
SELECT id, order_no, channel, channel_trade_no, status, amount_cents FROM t_payment_removed ORDER BY id;
SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'pay' AND column_name IN ('buyer', 'amount');
SELECT table_name, column_name, is_nullable, data_type FROM information_schema.columns WHERE table_schema = 'pay' AND column_name IN ('user_id', 'amount_cents') AND table_name IN ('t_order', 't_payment') ORDER BY table_name, column_name;
