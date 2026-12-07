-- Lab 1: Script kiểm chứng cấu trúc schema core và kiểm thử từ chối bản ghi vi phạm constraint.
-- Tất cả dữ liệu thử nghiệm nằm trong transaction và ROLLBACK ở cuối để đảm bảo bảng trống.

-- =============================================================================
-- 1. Structural Verification (6 tables, 6 FKs, 2 Triggers)
-- =============================================================================

SELECT
    COUNT(*) AS core_table_count
FROM information_schema.tables
WHERE table_schema = 'core'
  AND table_type = 'BASE TABLE';

SELECT
    c.conname                                   AS fk_name,
    src_ns.nspname || '.' || src_tbl.relname    AS source_table,
    src_col.attname                             AS source_column,
    tgt_ns.nspname || '.' || tgt_tbl.relname    AS target_table,
    tgt_col.attname                             AS target_column
FROM pg_constraint c
JOIN pg_class src_tbl     ON src_tbl.oid = c.conrelid
JOIN pg_namespace src_ns  ON src_ns.oid = src_tbl.relnamespace
JOIN pg_attribute src_col ON src_col.attrelid = src_tbl.oid
                         AND src_col.attnum = c.conkey[1]
JOIN pg_class tgt_tbl     ON tgt_tbl.oid = c.confrelid
JOIN pg_namespace tgt_ns  ON tgt_ns.oid = tgt_tbl.relnamespace
JOIN pg_attribute tgt_col ON tgt_col.attrelid = tgt_tbl.oid
                         AND tgt_col.attnum = c.confkey[1]
WHERE c.contype = 'f'
  AND src_ns.nspname = 'core'
ORDER BY source_table, fk_name;

SELECT
    event_object_schema || '.' || event_object_table AS table_name,
    trigger_name,
    action_timing || ' ' || string_agg(event_manipulation, ', ' ORDER BY event_manipulation) AS trigger_event
FROM information_schema.triggers
WHERE event_object_schema = 'core'
GROUP BY event_object_schema, event_object_table, trigger_name, action_timing
ORDER BY table_name, trigger_name;

-- =============================================================================
-- 2. Constraint & Trigger Negative Tests inside Transactional Rollback
-- =============================================================================

BEGIN;

-- Baseline valid records (including root and child categories)
INSERT INTO core.categories (category_id, category_name, parent_category_id, description)
VALUES
    ('CAT001', 'Electronics', NULL, 'Devices and gadgets'),
    ('CAT002', 'Accessories', 'CAT001', 'Electronic accessories');

INSERT INTO core.customers (customer_id, full_name, email, phone, city)
VALUES ('CUS000001', 'Nguyen Van A', 'nguyenvana@example.com', '0901234567', 'Ho Chi Minh');

INSERT INTO core.products (product_id, sku, product_name, category_id, unit_price, cost_price)
VALUES ('PRD000001', 'SKU-0001', 'Wireless Mouse', 'CAT001', 350000.00, 200000.00);

INSERT INTO core.orders (
    order_id, customer_id, order_date, order_status, channel,
    gross_amount, discount_amount, net_amount
)
VALUES (
    'ORD000001', 'CUS000001', '2026-01-15 10:00:00+07', 'confirmed', 'web',
    700000.00, 50000.00, 650000.00
);

INSERT INTO core.order_items (
    order_item_id, order_id, product_id, quantity, unit_price,
    gross_amount, discount_amount, net_amount
)
VALUES (
    'ITM00000001', 'ORD000001', 'PRD000001', 2, 350000.00,
    700000.00, 50000.00, 650000.00
);

INSERT INTO core.payments (
    payment_id, order_id, payment_date, payment_method, payment_status,
    amount, transaction_ref
)
VALUES (
    'PAY000001', 'ORD000001', '2026-01-15 10:05:00+07', 'e_wallet', 'success',
    650000.00, 'TXN-000001'
);

-- 15 negative test cases
DO $$
BEGIN
    -- 1. Invalid email format (core.customers)
    BEGIN
        INSERT INTO core.customers (customer_id, full_name, email)
        VALUES ('CUS999901', 'Invalid Email', 'not-an-email');
        RAISE EXCEPTION 'FAIL [1_invalid_email_format]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [1_invalid_email_format]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 2. Duplicate email (core.customers)
    BEGIN
        INSERT INTO core.customers (customer_id, full_name, email)
        VALUES ('CUS999902', 'Duplicate Email', 'nguyenvana@example.com');
        RAISE EXCEPTION 'FAIL [2_duplicate_email]: invalid record was NOT rejected';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS [2_duplicate_email]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 3. Invalid customer status (core.customers)
    BEGIN
        INSERT INTO core.customers (customer_id, full_name, email, status)
        VALUES ('CUS999903', 'Bad Status', 'badstatus@example.com', 'suspended');
        RAISE EXCEPTION 'FAIL [3_invalid_customer_status]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [3_invalid_customer_status]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 4. Negative unit_price (core.products)
    BEGIN
        INSERT INTO core.products (product_id, sku, product_name, category_id, unit_price, cost_price)
        VALUES ('PRD999904', 'SKU-9904', 'Negative Price Item', 'CAT001', -1000.00, 500.00);
        RAISE EXCEPTION 'FAIL [4_negative_unit_price]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [4_negative_unit_price]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 5. Nonexistent category_id FK (core.products)
    BEGIN
        INSERT INTO core.products (product_id, sku, product_name, category_id, unit_price, cost_price)
        VALUES ('PRD999905', 'SKU-9905', 'Orphan Product', 'CAT999', 100000.00, 50000.00);
        RAISE EXCEPTION 'FAIL [5_nonexistent_category_fk]: invalid record was NOT rejected';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE 'PASS [5_nonexistent_category_fk]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 6. Invalid order_status (core.orders)
    BEGIN
        INSERT INTO core.orders (
            order_id, customer_id, order_date, order_status, channel,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ORD999906', 'CUS000001', '2026-01-15 11:00:00+07', 'returned', 'web',
            100000.00, 0.00, 100000.00
        );
        RAISE EXCEPTION 'FAIL [6_invalid_order_status]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [6_invalid_order_status]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 7. Invalid channel (core.orders)
    BEGIN
        INSERT INTO core.orders (
            order_id, customer_id, order_date, order_status, channel,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ORD999907', 'CUS000001', '2026-01-15 11:00:00+07', 'pending', 'marketplace',
            100000.00, 0.00, 100000.00
        );
        RAISE EXCEPTION 'FAIL [7_invalid_channel]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [7_invalid_channel]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 8. quantity = 0 (core.order_items)
    BEGIN
        INSERT INTO core.order_items (
            order_item_id, order_id, product_id, quantity, unit_price,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ITM99990008', 'ORD000001', 'PRD000001', 0, 350000.00,
            0.00, 0.00, 0.00
        );
        RAISE EXCEPTION 'FAIL [8_zero_quantity]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [8_zero_quantity]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 9. discount_amount > gross_amount (core.order_items)
    BEGIN
        INSERT INTO core.order_items (
            order_item_id, order_id, product_id, quantity, unit_price,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ITM99990009', 'ORD000001', 'PRD000001', 1, 350000.00,
            350000.00, 400000.00, -50000.00
        );
        RAISE EXCEPTION 'FAIL [9_discount_exceeds_gross]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [9_discount_exceeds_gross]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 10. net_amount != gross_amount - discount_amount (core.order_items)
    BEGIN
        INSERT INTO core.order_items (
            order_item_id, order_id, product_id, quantity, unit_price,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ITM99990010', 'ORD000001', 'PRD000001', 1, 350000.00,
            350000.00, 50000.00, 290000.00
        );
        RAISE EXCEPTION 'FAIL [10_net_amount_mismatch]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [10_net_amount_mismatch]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 11. payment_date < order_date (core.payments trigger)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999911', 'ORD000001', '2026-01-15 09:59:59+07', 'card', 'failed',
            650000.00, 'TXN-999911'
        );
        RAISE EXCEPTION 'FAIL [11_payment_before_order]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [11_payment_before_order]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 12. Invalid payment_method (core.payments)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999912', 'ORD000001', '2026-01-15 10:10:00+07', 'crypto', 'pending',
            650000.00, 'TXN-999912'
        );
        RAISE EXCEPTION 'FAIL [12_invalid_payment_method]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [12_invalid_payment_method]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 13. Nonexistent order_id FK (core.payments)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999913', 'ORD999999', '2026-01-15 10:10:00+07', 'cash', 'pending',
            650000.00, 'TXN-999913'
        );
        RAISE EXCEPTION 'FAIL [13_nonexistent_order_fk]: invalid record was NOT rejected';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE 'PASS [13_nonexistent_order_fk]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 14. Self-parent category (core.categories)
    BEGIN
        INSERT INTO core.categories (category_id, category_name, parent_category_id)
        VALUES ('CAT999', 'Self Parent Category', 'CAT999');
        RAISE EXCEPTION 'FAIL [14_category_self_parent]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [14_category_self_parent]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 15. Nonexistent parent_category_id FK (core.categories)
    BEGIN
        INSERT INTO core.categories (category_id, category_name, parent_category_id)
        VALUES ('CAT998', 'Orphan Child Category', 'CAT999');
        RAISE EXCEPTION 'FAIL [15_nonexistent_parent_category_fk]: invalid record was NOT rejected';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE 'PASS [15_nonexistent_parent_category_fk]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;
END
$$;

ROLLBACK;

-- =============================================================================
-- 3. Confirm 0 rows remain in all 6 core tables
-- =============================================================================

SELECT 'core.categories'  AS table_name, COUNT(*) AS row_count FROM core.categories
UNION ALL
SELECT 'core.customers'   AS table_name, COUNT(*) AS row_count FROM core.customers
UNION ALL
SELECT 'core.products'    AS table_name, COUNT(*) AS row_count FROM core.products
UNION ALL
SELECT 'core.orders'      AS table_name, COUNT(*) AS row_count FROM core.orders
UNION ALL
SELECT 'core.order_items' AS table_name, COUNT(*) AS row_count FROM core.order_items
UNION ALL
SELECT 'core.payments'    AS table_name, COUNT(*) AS row_count FROM core.payments
ORDER BY table_name;
