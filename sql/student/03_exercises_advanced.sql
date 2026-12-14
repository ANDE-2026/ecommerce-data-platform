-- ============================================================
-- 03_exercises_advanced.sql
-- AI-Native Data Engineering - Session 03
-- SQL nâng cao cho KPI & Customer Analytics
-- ============================================================

SET search_path TO core, public;

-- ============================================================
-- TODO 1: Refactor business report bằng CTE nhiều bước
-- Báo cáo hiệu quả kinh doanh theo Tháng × Category (completed orders)
-- gồm: số đơn, số lượng bán, doanh thu thuần, lợi nhuận gộp,
-- biên lợi nhuận gộp (%) và tỷ trọng doanh thu trong tháng (%).
-- ============================================================
WITH completed_orders AS (
    SELECT
        o.order_id,
        o.customer_id,
        DATE_TRUNC('month', o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS order_month
    FROM core.orders o
    WHERE o.status = 'completed'
),
order_item_metrics AS (
    SELECT
        co.order_month,
        co.order_id,
        c.category_id,
        c.category_name,
        oi.quantity,
        (oi.quantity * oi.unit_price - oi.discount_amount) AS net_revenue,
        (oi.quantity * p.cost_price)                       AS total_cost
    FROM completed_orders co
    JOIN core.order_items oi
      ON oi.order_id = co.order_id
    JOIN core.products p
      ON p.product_id = oi.product_id
    JOIN core.categories c
      ON c.category_id = p.category_id
),
monthly_category_summary AS (
    SELECT
        order_month,
        category_id,
        category_name,
        COUNT(DISTINCT order_id) AS completed_orders,
        SUM(quantity)            AS total_quantity,
        SUM(net_revenue)         AS revenue,
        SUM(total_cost)          AS cogs,
        SUM(net_revenue - total_cost) AS gross_profit
    FROM order_item_metrics
    GROUP BY order_month, category_id, category_name
)
SELECT
    order_month,
    category_id,
    category_name,
    completed_orders,
    total_quantity,
    ROUND(revenue, 2)      AS revenue,
    ROUND(gross_profit, 2) AS gross_profit,
    ROUND(
        CASE WHEN revenue > 0 THEN gross_profit * 100.0 / revenue ELSE 0 END,
        2
    ) AS gross_margin_pct,
    ROUND(
        revenue * 100.0 / NULLIF(SUM(revenue) OVER (PARTITION BY order_month), 0),
        2
    ) AS monthly_revenue_share_pct
FROM monthly_category_summary
ORDER BY order_month ASC, revenue DESC, category_id ASC;

-- ============================================================
-- TODO 2: Running revenue theo ngày (completed orders)
-- Doanh thu theo ngày, doanh thu lũy kế (running_revenue),
-- số đơn lũy kế và trung bình trượt 7 ngày (7-day moving avg).
-- ============================================================
WITH daily_revenue AS (
    SELECT
        (order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS order_day,
        COUNT(*)                                           AS completed_orders,
        SUM(order_total)                                   AS daily_revenue
    FROM core.orders
    WHERE status = 'completed'
    GROUP BY (order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
)
SELECT
    order_day,
    completed_orders,
    ROUND(daily_revenue, 2) AS daily_revenue,
    ROUND(
        SUM(daily_revenue) OVER (
            ORDER BY order_day ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ),
        2
    ) AS running_revenue,
    SUM(completed_orders) OVER (
        ORDER BY order_day ASC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_orders,
    ROUND(
        AVG(daily_revenue) OVER (
            ORDER BY order_day ASC
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ),
        2
    ) AS moving_avg_7d_revenue
FROM daily_revenue
ORDER BY order_day ASC;

-- ============================================================
-- TODO 3: DENSE_RANK product trong từng category
-- Xếp hạng sản phẩm theo doanh thu thuần (completed orders)
-- trong từng category, kèm tỷ trọng doanh thu trong category.
-- ============================================================
WITH product_sales AS (
    SELECT
        c.category_id,
        c.category_name,
        p.product_id,
        p.product_name,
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
    GROUP BY c.category_id, c.category_name, p.product_id, p.product_name
),
ranked_products AS (
    SELECT
        category_id,
        category_name,
        product_id,
        product_name,
        completed_orders,
        total_quantity,
        ROUND(revenue, 2) AS revenue,
        DENSE_RANK() OVER (
            PARTITION BY category_id
            ORDER BY revenue DESC, total_quantity DESC
        ) AS revenue_rank_in_category,
        ROUND(
            revenue * 100.0 / NULLIF(SUM(revenue) OVER (PARTITION BY category_id), 0),
            2
        ) AS category_revenue_share_pct
    FROM product_sales
)
SELECT
    category_id,
    category_name,
    revenue_rank_in_category,
    product_id,
    product_name,
    completed_orders,
    total_quantity,
    revenue,
    category_revenue_share_pct
FROM ranked_products
ORDER BY category_id ASC, revenue_rank_in_category ASC, product_id ASC;

-- ============================================================
-- TODO 4: Customer analytics / RFM-like
-- first_purchase, recency (ngày tính từ mốc max order_date),
-- frequency, monetary, kèm RFM score (1-4) và phân khúc.
-- ============================================================
WITH reference_date AS (
    SELECT MAX((order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date) AS as_of_date
    FROM core.orders
    WHERE status = 'completed'
),
customer_rfm_base AS (
    SELECT
        c.customer_id,
        c.full_name,
        c.city,
        c.customer_segment,
        MIN((o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date) AS first_purchase_date,
        MAX((o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date) AS last_purchase_date,
        (
            (SELECT as_of_date FROM reference_date)
            - MAX((o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)
        ) AS recency_days,
        COUNT(o.order_id)               AS frequency,
        ROUND(SUM(o.order_total), 2)    AS monetary,
        ROUND(AVG(o.order_total), 2)    AS aov
    FROM core.orders o
    JOIN core.customers c
      ON c.customer_id = o.customer_id
    WHERE o.status = 'completed'
    GROUP BY c.customer_id, c.full_name, c.city, c.customer_segment
),
customer_rfm_scored AS (
    SELECT
        *,
        NTILE(4) OVER (ORDER BY recency_days DESC) AS r_score,
        NTILE(4) OVER (ORDER BY frequency ASC)     AS f_score,
        NTILE(4) OVER (ORDER BY monetary ASC)      AS m_score
    FROM customer_rfm_base
)
SELECT
    customer_id,
    full_name,
    city,
    customer_segment,
    first_purchase_date,
    last_purchase_date,
    recency_days,
    frequency,
    monetary,
    aov,
    r_score,
    f_score,
    m_score,
    (r_score + f_score + m_score) AS rfm_total_score,
    CASE
        WHEN r_score >= 3 AND f_score >= 3 AND m_score >= 3 THEN 'Champions'
        WHEN f_score >= 3 AND m_score >= 3                  THEN 'Loyal'
        WHEN r_score >= 3                                   THEN 'Recent / Potential'
        ELSE 'At Risk / Needs Attention'
    END AS rfm_segment
FROM customer_rfm_scored
ORDER BY monetary DESC, frequency DESC, recency_days ASC, customer_id ASC;

-- ============================================================
-- TODO 5: Cohort analysis (cohort_month × activity_month)
-- Tính cohort_size, số khách quay lại (active_customers),
-- month_index và tỷ lệ giữ chân (retention_rate_pct).
-- ============================================================
WITH customer_monthly_activity AS (
    SELECT DISTINCT
        customer_id,
        DATE_TRUNC('month', order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS activity_month
    FROM core.orders
    WHERE status = 'completed'
),
customer_cohorts AS (
    SELECT
        customer_id,
        MIN(activity_month) AS cohort_month
    FROM customer_monthly_activity
    GROUP BY customer_id
),
cohort_activity AS (
    SELECT
        cc.cohort_month,
        cma.activity_month,
        (
            (EXTRACT(YEAR FROM AGE(cma.activity_month, cc.cohort_month))::int * 12)
            + EXTRACT(MONTH FROM AGE(cma.activity_month, cc.cohort_month))::int
        ) AS month_index,
        COUNT(DISTINCT cma.customer_id) AS active_customers
    FROM customer_cohorts cc
    JOIN customer_monthly_activity cma
      ON cma.customer_id = cc.customer_id
    GROUP BY cc.cohort_month, cma.activity_month
),
cohort_sizes AS (
    SELECT
        cohort_month,
        COUNT(DISTINCT customer_id) AS cohort_size
    FROM customer_cohorts
    GROUP BY cohort_month
)
SELECT
    ca.cohort_month,
    ca.activity_month,
    ca.month_index,
    cs.cohort_size,
    ca.active_customers,
    ROUND(ca.active_customers * 100.0 / NULLIF(cs.cohort_size, 0), 2) AS retention_rate_pct
FROM cohort_activity ca
JOIN cohort_sizes cs
  ON cs.cohort_month = ca.cohort_month
ORDER BY ca.cohort_month ASC, ca.month_index ASC;
