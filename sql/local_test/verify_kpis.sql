-- Read-only KPI and integrity verification queries for local test data (core.* schema).
-- All TIMESTAMPTZ truncations use AT TIME ZONE 'Asia/Ho_Chi_Minh' (+07:00) so day/month buckets
-- remain consistent regardless of PostgreSQL session timezone.

-- =============================================================================
-- 1. Row counts across all 6 core tables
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

-- =============================================================================
-- 2. Arithmetic integrity check (expected: 0 mismatched orders)
-- =============================================================================
WITH item_totals AS (
    SELECT
        order_id,
        COALESCE(SUM(gross_amount), 0)::NUMERIC(14,2)    AS items_gross_amount,
        COALESCE(SUM(discount_amount), 0)::NUMERIC(14,2) AS items_discount_amount,
        COALESCE(SUM(net_amount), 0)::NUMERIC(14,2)      AS items_net_amount
    FROM core.order_items
    GROUP BY order_id
)
SELECT
    COUNT(*) FILTER (
        WHERE it.order_id IS NULL
           OR o.gross_amount    <> it.items_gross_amount
           OR o.discount_amount <> it.items_discount_amount
           OR o.net_amount      <> it.items_net_amount
    ) AS arithmetic_mismatch_count
FROM core.orders o
LEFT JOIN item_totals it ON it.order_id = o.order_id;

-- =============================================================================
-- 3. Temporal integrity check: payments with payment_date < order_date (expected: 0)
-- =============================================================================
SELECT
    COUNT(*) AS invalid_payment_date_count
FROM core.payments p
JOIN core.orders o ON o.order_id = p.order_id
WHERE p.payment_date < o.order_date;

-- =============================================================================
-- 4. Total Revenue (completed), Total Orders, AOV
-- =============================================================================
SELECT
    COUNT(*)                                                               AS total_orders_all,
    COUNT(*) FILTER (WHERE order_status = 'completed')                     AS completed_orders,
    COALESCE(SUM(net_amount) FILTER (WHERE order_status = 'completed'), 0) AS total_revenue_completed,
    ROUND(
        COALESCE(AVG(net_amount) FILTER (WHERE order_status = 'completed'), 0),
        2
    )                                                                      AS aov_completed
FROM core.orders;

SELECT
    order_status,
    COUNT(*)                          AS order_count,
    COALESCE(SUM(gross_amount), 0)    AS gross_amount,
    COALESCE(SUM(discount_amount), 0) AS discount_amount,
    COALESCE(SUM(net_amount), 0)      AS net_amount
FROM core.orders
GROUP BY order_status
ORDER BY order_count DESC, order_status;

-- =============================================================================
-- 5. Active Customers & New Customers by month
-- =============================================================================
WITH month_bounds AS (
    SELECT
        LEAST(
            (SELECT DATE_TRUNC('month', MIN(registered_at AT TIME ZONE 'Asia/Ho_Chi_Minh'))::DATE FROM core.customers),
            (SELECT DATE_TRUNC('month', MIN(order_date AT TIME ZONE 'Asia/Ho_Chi_Minh'))::DATE FROM core.orders)
        ) AS min_month,
        GREATEST(
            (SELECT DATE_TRUNC('month', MAX(registered_at AT TIME ZONE 'Asia/Ho_Chi_Minh'))::DATE FROM core.customers),
            (SELECT DATE_TRUNC('month', MAX(order_date AT TIME ZONE 'Asia/Ho_Chi_Minh'))::DATE FROM core.orders)
        ) AS max_month
),
months AS (
    SELECT GENERATE_SERIES(min_month, max_month, INTERVAL '1 month')::DATE AS month_start
    FROM month_bounds
),
registrations AS (
    SELECT
        DATE_TRUNC('month', registered_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS month_start,
        COUNT(*)                                                                  AS new_registered_customers
    FROM core.customers
    GROUP BY 1
),
monthly_orders AS (
    SELECT
        DATE_TRUNC('month', order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE  AS month_start,
        COUNT(DISTINCT customer_id)                                            AS active_customers_any_order,
        COUNT(DISTINCT customer_id) FILTER (WHERE order_status <> 'cancelled') AS active_customers_non_cancelled,
        COUNT(DISTINCT customer_id) FILTER (WHERE order_status = 'completed')  AS active_customers_completed
    FROM core.orders
    GROUP BY 1
),
first_completed AS (
    SELECT
        customer_id,
        DATE_TRUNC('month', MIN(order_date) AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS first_completed_month
    FROM core.orders
    WHERE order_status = 'completed'
    GROUP BY customer_id
),
new_buyers AS (
    SELECT
        first_completed_month AS month_start,
        COUNT(*)              AS new_completed_buyers
    FROM first_completed
    GROUP BY 1
)
SELECT
    TO_CHAR(m.month_start, 'YYYY-MM')              AS month,
    COALESCE(r.new_registered_customers, 0)        AS new_registered_customers,
    COALESCE(nb.new_completed_buyers, 0)           AS new_completed_buyers,
    COALESCE(mo.active_customers_any_order, 0)     AS active_customers_any_order,
    COALESCE(mo.active_customers_non_cancelled, 0) AS active_customers_non_cancelled,
    COALESCE(mo.active_customers_completed, 0)     AS active_customers_completed
FROM months m
LEFT JOIN registrations r   ON r.month_start = m.month_start
LEFT JOIN monthly_orders mo ON mo.month_start = m.month_start
LEFT JOIN new_buyers nb     ON nb.month_start = m.month_start
ORDER BY m.month_start;

-- =============================================================================
-- 6. Payment Success Rate (overall and by payment_method)
-- =============================================================================
SELECT
    COUNT(*)                                                                 AS total_payments,
    COUNT(*) FILTER (WHERE payment_status = 'success')                       AS success_payments,
    COUNT(*) FILTER (WHERE payment_status = 'failed')                        AS failed_payments,
    COUNT(*) FILTER (WHERE payment_status = 'pending')                       AS pending_payments,
    COUNT(*) FILTER (WHERE payment_status = 'refunded')                      AS refunded_payments,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE payment_status = 'success') / NULLIF(COUNT(*), 0),
        2
    )                                                                        AS success_rate_pct,
    COALESCE(SUM(amount) FILTER (WHERE payment_status = 'success'), 0)       AS total_success_amount
FROM core.payments;

SELECT
    payment_method,
    COUNT(*)                                                                 AS total_payments,
    COUNT(*) FILTER (WHERE payment_status = 'success')                       AS success_payments,
    COUNT(*) FILTER (WHERE payment_status = 'failed')                        AS failed_payments,
    COUNT(*) FILTER (WHERE payment_status = 'pending')                       AS pending_payments,
    COUNT(*) FILTER (WHERE payment_status = 'refunded')                      AS refunded_payments,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE payment_status = 'success') / NULLIF(COUNT(*), 0),
        2
    )                                                                        AS success_rate_pct,
    COALESCE(SUM(amount) FILTER (WHERE payment_status = 'success'), 0)       AS success_amount
FROM core.payments
GROUP BY payment_method
ORDER BY success_rate_pct DESC, payment_method;

-- =============================================================================
-- 7. Revenue by parent/child category, product, customer segment, and channel
-- =============================================================================
-- 7a. Revenue by parent and child category (completed orders)
SELECT
    pc.category_id                                AS parent_category_id,
    COALESCE(pc.category_name, cat.category_name) AS parent_category_name,
    cat.category_id,
    cat.category_name,
    COUNT(DISTINCT o.order_id)                    AS completed_orders,
    SUM(oi.quantity)                              AS units_sold,
    SUM(oi.gross_amount)                          AS gross_revenue,
    SUM(oi.discount_amount)                       AS discount_amount,
    SUM(oi.net_amount)                            AS net_revenue
FROM core.order_items oi
JOIN core.orders o        ON o.order_id = oi.order_id AND o.order_status = 'completed'
JOIN core.products p      ON p.product_id = oi.product_id
JOIN core.categories cat  ON cat.category_id = p.category_id
LEFT JOIN core.categories pc ON pc.category_id = cat.parent_category_id
GROUP BY pc.category_id, COALESCE(pc.category_name, cat.category_name), cat.category_id, cat.category_name
ORDER BY net_revenue DESC, cat.category_id;

-- 7b. Revenue by product (completed orders)
WITH completed_items AS (
    SELECT
        oi.product_id,
        oi.order_id,
        oi.quantity,
        oi.gross_amount,
        oi.discount_amount,
        oi.net_amount
    FROM core.order_items oi
    JOIN core.orders o ON o.order_id = oi.order_id
    WHERE o.order_status = 'completed'
)
SELECT
    p.product_id,
    p.sku,
    p.product_name,
    cat.category_name,
    COUNT(DISTINCT ci.order_id)          AS completed_orders,
    COALESCE(SUM(ci.quantity), 0)        AS units_sold,
    COALESCE(SUM(ci.gross_amount), 0)    AS gross_revenue,
    COALESCE(SUM(ci.discount_amount), 0) AS discount_amount,
    COALESCE(SUM(ci.net_amount), 0)      AS net_revenue
FROM core.products p
JOIN core.categories cat     ON cat.category_id = p.category_id
LEFT JOIN completed_items ci ON ci.product_id = p.product_id
GROUP BY p.product_id, p.sku, p.product_name, cat.category_name
ORDER BY net_revenue DESC, p.product_id;

-- 7c. Revenue by customer segment (completed orders)
SELECT
    c.customer_segment,
    COUNT(DISTINCT o.customer_id) AS distinct_customers,
    COUNT(o.order_id)             AS completed_orders,
    SUM(o.gross_amount)           AS gross_revenue,
    SUM(o.discount_amount)        AS discount_amount,
    SUM(o.net_amount)             AS net_revenue,
    ROUND(AVG(o.net_amount), 2)   AS aov_completed
FROM core.orders o
JOIN core.customers c ON c.customer_id = o.customer_id
WHERE o.order_status = 'completed'
GROUP BY c.customer_segment
ORDER BY net_revenue DESC, c.customer_segment;

-- 7d. Revenue by channel (completed orders)
SELECT
    o.channel,
    COUNT(o.order_id)           AS completed_orders,
    SUM(o.gross_amount)         AS gross_revenue,
    SUM(o.discount_amount)      AS discount_amount,
    SUM(o.net_amount)           AS net_revenue,
    ROUND(AVG(o.net_amount), 2) AS aov_completed,
    ROUND(
        100.0 * SUM(o.net_amount) / NULLIF(SUM(SUM(o.net_amount)) OVER (), 0),
        2
    )                           AS revenue_share_pct
FROM core.orders o
WHERE o.order_status = 'completed'
GROUP BY o.channel
ORDER BY net_revenue DESC, o.channel;

-- =============================================================================
-- 8. Top 10 customers and Top 10 products by net revenue (completed)
-- =============================================================================
-- 8a. Top 10 customers
SELECT
    c.customer_id,
    c.full_name,
    c.customer_segment,
    c.city,
    COUNT(o.order_id)           AS completed_orders,
    SUM(o.net_amount)           AS net_revenue,
    ROUND(AVG(o.net_amount), 2) AS avg_order_value
FROM core.orders o
JOIN core.customers c ON c.customer_id = o.customer_id
WHERE o.order_status = 'completed'
GROUP BY c.customer_id, c.full_name, c.customer_segment, c.city
ORDER BY net_revenue DESC, c.customer_id
LIMIT 10;

-- 8b. Top 10 products
SELECT
    p.product_id,
    p.sku,
    p.product_name,
    cat.category_name,
    COUNT(DISTINCT o.order_id) AS completed_orders,
    SUM(oi.quantity)           AS units_sold,
    SUM(oi.net_amount)         AS net_revenue
FROM core.order_items oi
JOIN core.orders o       ON o.order_id = oi.order_id AND o.order_status = 'completed'
JOIN core.products p     ON p.product_id = oi.product_id
JOIN core.categories cat ON cat.category_id = p.category_id
GROUP BY p.product_id, p.sku, p.product_name, cat.category_name
ORDER BY net_revenue DESC, p.product_id
LIMIT 10;

-- =============================================================================
-- 9. Daily and monthly running revenue (completed)
-- =============================================================================
-- 9a. Daily running revenue
WITH daily_revenue AS (
    SELECT
        (order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS order_day,
        COUNT(*)                                            AS completed_orders,
        SUM(net_amount)                                     AS daily_net_revenue
    FROM core.orders
    WHERE order_status = 'completed'
    GROUP BY 1
)
SELECT
    order_day,
    completed_orders,
    daily_net_revenue,
    SUM(daily_net_revenue) OVER (
        ORDER BY order_day
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_net_revenue
FROM daily_revenue
ORDER BY order_day;

-- 9b. Monthly running revenue
WITH monthly_revenue AS (
    SELECT
        DATE_TRUNC('month', order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS order_month,
        COUNT(*)                                                               AS completed_orders,
        SUM(net_amount)                                                        AS monthly_net_revenue
    FROM core.orders
    WHERE order_status = 'completed'
    GROUP BY 1
)
SELECT
    TO_CHAR(order_month, 'YYYY-MM') AS order_month,
    completed_orders,
    monthly_net_revenue,
    SUM(monthly_net_revenue) OVER (
        ORDER BY order_month
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_net_revenue
FROM monthly_revenue
ORDER BY order_month;

-- =============================================================================
-- 10. Monthly retention cohort by customer's first completed order month
-- =============================================================================
WITH customer_cohorts AS (
    SELECT
        customer_id,
        DATE_TRUNC('month', MIN(order_date) AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS cohort_month
    FROM core.orders
    WHERE order_status = 'completed'
    GROUP BY customer_id
),
cohort_sizes AS (
    SELECT
        cohort_month,
        COUNT(*) AS cohort_customers
    FROM customer_cohorts
    GROUP BY cohort_month
),
customer_monthly_activity AS (
    SELECT
        cc.cohort_month,
        DATE_TRUNC('month', o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::DATE AS activity_month,
        (
            (EXTRACT(YEAR FROM DATE_TRUNC('month', o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh'))::INT * 12
             + EXTRACT(MONTH FROM DATE_TRUNC('month', o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh'))::INT)
            -
            (EXTRACT(YEAR FROM cc.cohort_month)::INT * 12
             + EXTRACT(MONTH FROM cc.cohort_month)::INT)
        ) AS month_number,
        o.customer_id,
        o.net_amount
    FROM core.orders o
    JOIN customer_cohorts cc ON cc.customer_id = o.customer_id
    WHERE o.order_status = 'completed'
)
SELECT
    TO_CHAR(cma.cohort_month, 'YYYY-MM')                                               AS cohort_month,
    cs.cohort_customers,
    cma.month_number,
    TO_CHAR(cma.activity_month, 'YYYY-MM')                                             AS activity_month,
    COUNT(DISTINCT cma.customer_id)                                                    AS active_customers,
    ROUND(100.0 * COUNT(DISTINCT cma.customer_id) / NULLIF(cs.cohort_customers, 0), 2) AS retention_rate_pct,
    SUM(cma.net_amount)                                                                AS cohort_net_revenue
FROM customer_monthly_activity cma
JOIN cohort_sizes cs ON cs.cohort_month = cma.cohort_month
GROUP BY cma.cohort_month, cs.cohort_customers, cma.month_number, cma.activity_month
ORDER BY cma.cohort_month, cma.month_number;
