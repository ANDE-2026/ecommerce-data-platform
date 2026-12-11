-- ============================================================
-- 02_exercises_basic.sql
-- AI-Native Data Engineering - Session 02
-- SQL thực chiến cho Business Analytics (10 Business Questions)
-- ============================================================

SET search_path TO core, public;

-- ============================================================
-- STEP 0: Kiểm tra số dòng seed data đã nạp vào 6 bảng core
-- ============================================================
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

-- ============================================================
-- TODO 1: Tổng số khách hàng active theo city
-- ============================================================
SELECT
    COALESCE(NULLIF(TRIM(city), ''), 'Unknown') AS city,
    COUNT(*)                                    AS active_customers
FROM core.customers
WHERE status = 'active'
GROUP BY COALESCE(NULLIF(TRIM(city), ''), 'Unknown')
ORDER BY active_customers DESC, city ASC;

-- ============================================================
-- TODO 2: Top 10 sản phẩm có unit_price cao nhất
-- ============================================================
SELECT
    p.product_id,
    p.product_name,
    c.category_name,
    p.unit_price,
    p.cost_price,
    p.status
FROM core.products p
JOIN core.categories c
  ON c.category_id = p.category_id
ORDER BY p.unit_price DESC, p.product_id ASC
LIMIT 10;

-- ============================================================
-- TODO 3: Số đơn theo ngày và status
-- ============================================================
SELECT
    (order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS order_day,
    status,
    COUNT(*)                                           AS order_count
FROM core.orders
GROUP BY (order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date, status
ORDER BY order_day DESC, status ASC;

-- ============================================================
-- TODO 4: Revenue/AOV của completed orders theo tháng
-- ============================================================
SELECT
    DATE_TRUNC('month', order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS order_month,
    COUNT(*)                                                              AS completed_orders,
    SUM(order_total)                                                      AS revenue,
    ROUND(AVG(order_total), 2)                                            AS aov
FROM core.orders
WHERE status = 'completed'
GROUP BY DATE_TRUNC('month', order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
ORDER BY order_month ASC;

-- ============================================================
-- TODO 5: Revenue theo category (completed orders)
-- ============================================================
SELECT
    c.category_id,
    c.category_name,
    COUNT(DISTINCT o.order_id)                            AS completed_orders,
    SUM(oi.quantity)                                      AS total_quantity,
    SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS revenue
FROM core.orders o
JOIN core.order_items oi
  ON oi.order_id = o.order_id
JOIN core.products p
  ON p.product_id = oi.product_id
JOIN core.categories c
  ON c.category_id = p.category_id
WHERE o.status = 'completed'
GROUP BY c.category_id, c.category_name
ORDER BY revenue DESC, c.category_id ASC;

-- ============================================================
-- TODO 6: Top 10 customers theo revenue (completed orders)
-- ============================================================
SELECT
    c.customer_id,
    c.full_name,
    c.city,
    c.customer_segment,
    COUNT(o.order_id)              AS completed_orders,
    SUM(o.order_total)             AS revenue,
    ROUND(AVG(o.order_total), 2)   AS aov
FROM core.orders o
JOIN core.customers c
  ON c.customer_id = o.customer_id
WHERE o.status = 'completed'
GROUP BY c.customer_id, c.full_name, c.city, c.customer_segment
ORDER BY revenue DESC, c.customer_id ASC
LIMIT 10;

-- ============================================================
-- TODO 7: Top 10 products theo quantity (completed orders)
-- ============================================================
SELECT
    p.product_id,
    p.product_name,
    c.category_name,
    SUM(oi.quantity)                                      AS total_quantity,
    COUNT(DISTINCT o.order_id)                            AS completed_orders,
    SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS revenue
FROM core.orders o
JOIN core.order_items oi
  ON oi.order_id = o.order_id
JOIN core.products p
  ON p.product_id = oi.product_id
JOIN core.categories c
  ON c.category_id = p.category_id
WHERE o.status = 'completed'
GROUP BY p.product_id, p.product_name, c.category_name
ORDER BY total_quantity DESC, revenue DESC, p.product_id ASC
LIMIT 10;

-- ============================================================
-- TODO 8: Payment success rate (tổng thể & theo phương thức thanh toán)
-- ============================================================
-- 8A. Tổng thể
SELECT
    COUNT(*)                                                               AS total_payments,
    COUNT(*) FILTER (WHERE payment_status = 'success')                     AS success_payments,
    COUNT(*) FILTER (WHERE payment_status = 'failed')                      AS failed_payments,
    COUNT(*) FILTER (WHERE payment_status = 'pending')                     AS pending_payments,
    COUNT(*) FILTER (WHERE payment_status = 'refunded')                    AS refunded_payments,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE payment_status = 'success')
        / NULLIF(COUNT(*), 0),
        2
    )                                                                      AS success_rate_pct
FROM core.payments;

-- 8B. Chi tiết theo payment_method
SELECT
    payment_method,
    COUNT(*)                                                               AS total_payments,
    COUNT(*) FILTER (WHERE payment_status = 'success')                     AS success_payments,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE payment_status = 'success')
        / NULLIF(COUNT(*), 0),
        2
    )                                                                      AS success_rate_pct
FROM core.payments
GROUP BY payment_method
ORDER BY success_rate_pct DESC, payment_method ASC;

-- ============================================================
-- TODO 9: Revenue theo channel (completed orders)
-- ============================================================
SELECT
    channel,
    COUNT(*)                                                                 AS completed_orders,
    SUM(order_total)                                                         AS revenue,
    ROUND(AVG(order_total), 2)                                               AS aov,
    ROUND(100.0 * SUM(order_total) / SUM(SUM(order_total)) OVER (), 2)       AS revenue_share_pct
FROM core.orders
WHERE status = 'completed'
GROUP BY channel
ORDER BY revenue DESC, channel ASC;

-- ============================================================
-- TODO 10: Đối soát SUM(order_total) với tổng item net amount
-- ============================================================
-- 10A. Đối soát tổng thể toàn bộ đơn hàng (tránh fan-out bằng CTE)
WITH item_totals AS (
    SELECT
        order_id,
        SUM(quantity * unit_price - discount_amount) AS item_net_amount
    FROM core.order_items
    GROUP BY order_id
)
SELECT
    COUNT(*)                                                                  AS total_orders,
    SUM(o.order_total)                                                        AS sum_order_total,
    SUM(COALESCE(it.item_net_amount, 0))                                      AS sum_item_net_amount,
    SUM(o.order_total - COALESCE(it.item_net_amount, 0))                      AS diff_amount,
    COUNT(*) FILTER (WHERE o.order_total <> COALESCE(it.item_net_amount, 0))  AS mismatched_orders
FROM core.orders o
LEFT JOIN item_totals it
  ON it.order_id = o.order_id;

-- 10B. Đối soát chéo revenue của completed orders giữa các góc nhìn (Orders vs Category vs Channel)
WITH completed_orders_rev AS (
    SELECT SUM(order_total) AS revenue
    FROM core.orders
    WHERE status = 'completed'
),
completed_items_rev AS (
    SELECT SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS revenue
    FROM core.orders o
    JOIN core.order_items oi ON oi.order_id = o.order_id
    WHERE o.status = 'completed'
)
SELECT
    o.revenue                 AS completed_orders_revenue,
    i.revenue                 AS completed_items_revenue,
    (o.revenue - i.revenue)   AS diff_amount
FROM completed_orders_rev o
CROSS JOIN completed_items_rev i;
