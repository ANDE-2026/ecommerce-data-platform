-- Local test: verify remaining schema constraints and cross-table triggers against seeded core.* data.
-- Runs all negative tests inside a transaction and finishes with ROLLBACK so seeded data is untouched.

BEGIN;

DO $$
DECLARE
    v_cat_count               BIGINT;
    v_cus_count               BIGINT;
    v_prd_count               BIGINT;
    v_ord_count               BIGINT;
    v_itm_count               BIGINT;
    v_pay_count               BIGINT;

    v_category_id             VARCHAR(20);
    v_existing_category_name  VARCHAR(100);
    v_existing_sku            VARCHAR(50);
    v_oi_order_id             VARCHAR(20);
    v_oi_product_id           VARCHAR(20);
    v_pay_id                  VARCHAR(20);
    v_pay_order_id            VARCHAR(20);
    v_pay_date                TIMESTAMPTZ;
    v_pay_order_date          TIMESTAMPTZ;
    v_existing_txn_ref        VARCHAR(100);
BEGIN
    -- Precondition: assert all 6 core.* tables are populated
    SELECT COUNT(*) INTO v_cat_count FROM core.categories;
    SELECT COUNT(*) INTO v_cus_count FROM core.customers;
    SELECT COUNT(*) INTO v_prd_count FROM core.products;
    SELECT COUNT(*) INTO v_ord_count FROM core.orders;
    SELECT COUNT(*) INTO v_itm_count FROM core.order_items;
    SELECT COUNT(*) INTO v_pay_count FROM core.payments;

    IF v_cat_count = 0 OR v_cus_count = 0 OR v_prd_count = 0
       OR v_ord_count = 0 OR v_itm_count = 0 OR v_pay_count = 0 THEN
        RAISE EXCEPTION
            'Precondition failed: all core.* tables must be seeded before running this test (counts: categories=%, customers=%, products=%, orders=%, order_items=%, payments=%)',
            v_cat_count, v_cus_count, v_prd_count, v_ord_count, v_itm_count, v_pay_count;
    END IF;

    -- Sample existing seeded keys/values dynamically via SELECT ... LIMIT 1
    SELECT category_id, category_name
      INTO v_category_id, v_existing_category_name
      FROM core.categories
     ORDER BY category_id
     LIMIT 1;

    SELECT sku
      INTO v_existing_sku
      FROM core.products
     WHERE sku IS NOT NULL
     ORDER BY product_id
     LIMIT 1;

    SELECT order_id, product_id
      INTO v_oi_order_id, v_oi_product_id
      FROM core.order_items
     ORDER BY order_item_id
     LIMIT 1;

    SELECT p.payment_id, p.order_id, p.payment_date, o.order_date
      INTO v_pay_id, v_pay_order_id, v_pay_date, v_pay_order_date
      FROM core.payments p
      JOIN core.orders o ON o.order_id = p.order_id
     ORDER BY p.payment_id
     LIMIT 1;

    SELECT transaction_ref
      INTO v_existing_txn_ref
      FROM core.payments
     WHERE transaction_ref IS NOT NULL
     ORDER BY payment_id
     LIMIT 1;

    IF v_category_id IS NULL OR v_existing_category_name IS NULL OR v_existing_sku IS NULL
       OR v_oi_order_id IS NULL OR v_oi_product_id IS NULL
       OR v_pay_id IS NULL OR v_pay_order_id IS NULL OR v_pay_date IS NULL
       OR v_pay_order_date IS NULL OR v_existing_txn_ref IS NULL THEN
        RAISE EXCEPTION 'Precondition failed: required non-null seed samples not found in core.* tables';
    END IF;

    -- 1. Duplicate (order_id, product_id) in core.order_items (unique_violation)
    BEGIN
        INSERT INTO core.order_items (
            order_item_id, order_id, product_id, quantity, unit_price,
            gross_amount, discount_amount, net_amount
        )
        VALUES (
            'ITM99990001', v_oi_order_id, v_oi_product_id, 1, 100000.00,
            100000.00, 0.00, 100000.00
        );
        RAISE EXCEPTION 'FAIL [1_duplicate_order_item_product]: invalid record was NOT rejected';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS [1_duplicate_order_item_product]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 2. Duplicate sku in core.products (unique_violation)
    BEGIN
        INSERT INTO core.products (
            product_id, sku, product_name, category_id, unit_price, cost_price, status
        )
        VALUES (
            'PRD999902', v_existing_sku, 'Duplicate SKU Product', v_category_id, 100000.00, 50000.00, 'active'
        );
        RAISE EXCEPTION 'FAIL [2_duplicate_product_sku]: invalid record was NOT rejected';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS [2_duplicate_product_sku]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 3. Duplicate transaction_ref in core.payments (unique_violation)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999903', v_pay_order_id, v_pay_order_date + INTERVAL '5 minutes', 'card', 'pending',
            100000.00, v_existing_txn_ref
        );
        RAISE EXCEPTION 'FAIL [3_duplicate_transaction_ref]: invalid record was NOT rejected';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS [3_duplicate_transaction_ref]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 4. Duplicate category_name in core.categories (unique_violation)
    BEGIN
        INSERT INTO core.categories (
            category_id, category_name, parent_category_id
        )
        VALUES (
            'CAT999', v_existing_category_name, NULL
        );
        RAISE EXCEPTION 'FAIL [4_duplicate_category_name]: invalid record was NOT rejected';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS [4_duplicate_category_name]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 5. Negative cost_price in core.products (check_violation)
    BEGIN
        INSERT INTO core.products (
            product_id, sku, product_name, category_id, unit_price, cost_price, status
        )
        VALUES (
            'PRD999905', 'SKU-TEST-9905', 'Negative Cost Product', v_category_id, 100000.00, -1000.00, 'active'
        );
        RAISE EXCEPTION 'FAIL [5_negative_cost_price]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [5_negative_cost_price]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 6. Invalid product.status in core.products (check_violation)
    BEGIN
        INSERT INTO core.products (
            product_id, sku, product_name, category_id, unit_price, cost_price, status
        )
        VALUES (
            'PRD999906', 'SKU-TEST-9906', 'Invalid Status Product', v_category_id, 100000.00, 50000.00, 'archived'
        );
        RAISE EXCEPTION 'FAIL [6_invalid_product_status]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [6_invalid_product_status]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 7. Invalid payment_status in core.payments (check_violation)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999907', v_pay_order_id, v_pay_order_date + INTERVAL '5 minutes', 'card', 'chargeback',
            100000.00, 'TXN-TEST-9907'
        );
        RAISE EXCEPTION 'FAIL [7_invalid_payment_status]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [7_invalid_payment_status]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 8. Negative payment.amount in core.payments (check_violation)
    BEGIN
        INSERT INTO core.payments (
            payment_id, order_id, payment_date, payment_method, payment_status,
            amount, transaction_ref
        )
        VALUES (
            'PAY999908', v_pay_order_id, v_pay_order_date + INTERVAL '5 minutes', 'cash', 'pending',
            -5000.00, 'TXN-TEST-9908'
        );
        RAISE EXCEPTION 'FAIL [8_negative_payment_amount]: invalid record was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [8_negative_payment_amount]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 9. UPDATE core.orders.order_date later than existing payment_date -> trg_check_order_date_vs_payments (check_violation)
    BEGIN
        UPDATE core.orders
           SET order_date = v_pay_date + INTERVAL '1 hour'
         WHERE order_id = v_pay_order_id;
        RAISE EXCEPTION 'FAIL [9_update_order_date_after_payment]: invalid update was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [9_update_order_date_after_payment]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;

    -- 10. UPDATE core.payments.payment_date earlier than order_date -> trg_check_payment_date (check_violation)
    BEGIN
        UPDATE core.payments
           SET payment_date = v_pay_order_date - INTERVAL '1 minute'
         WHERE payment_id = v_pay_id;
        RAISE EXCEPTION 'FAIL [10_update_payment_date_before_order]: invalid update was NOT rejected';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS [10_update_payment_date_before_order]: rejected (%) - %', SQLSTATE, SQLERRM;
    END;
END
$$;

ROLLBACK;

-- Confirm seeded row counts remain untouched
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
