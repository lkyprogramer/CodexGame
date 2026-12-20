                INSERT INTO t_order (order_no, buyer, amount, status, created_at) VALUES
                ('O1', 'u1|13800000001', 19.99, 'PAID', '2026-11-01 10:00:00'),
                ('O2', 'u2', 0.29, 'PAID', '2026-11-01 11:00:00'),
                ('O3', 'u3|', 1234567.89, 'CREATED', '2026-11-01 12:00:00'),
                ('O4', 'u4|13800000004', 100.00, 'PAID', '2026-11-02 09:00:00'),
                ('O5', 'u5|13800000005', 1.10, 'CANCELLED', '2026-11-02 10:00:00');
                INSERT INTO t_payment (id, order_no, channel, channel_trade_no, status, amount, created_at) VALUES
                (1, 'O1', 'ALIPAY', 'A1', 'FAILED', 19.99, '2026-11-01 10:01:00'),
                (2, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 19.99, '2026-11-01 10:02:00'),
                (3, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 19.99, '2026-11-01 10:03:00'),
                (4, 'O2', 'WECHAT', 'A1', 'SUCCESS', 0.29, '2026-11-01 11:05:00'),
                (5, 'O3', 'ALIPAY', NULL, 'PENDING', 1234567.89, '2026-11-01 12:01:00'),
                (6, 'O3', 'ALIPAY', NULL, 'PENDING', 1234567.89, '2026-11-01 12:02:00'),
                (7, 'O4', 'ALIPAY', 'A4', 'FAILED', 100.00, '2026-11-02 09:01:00'),
                (8, 'O4', 'ALIPAY', 'A4', 'FAILED', 100.00, '2026-11-02 09:00:30'),
                (9, 'O4', 'ALIPAY', 'A5', 'SUCCESS', 100.00, '2026-11-02 09:04:00'),
                (10, 'O4', 'WECHAT', 'W9', 'SUCCESS', 100.00, '2026-11-02 09:03:00');
                