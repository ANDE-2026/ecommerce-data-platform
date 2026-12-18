-- ============================================================
-- 04_data_mart.sql
-- AI-Native Data Engineering - Session 04
-- Sales Data Mart (Star Schema) + Load + KPI + Reconciliation
-- ============================================================

-- ============================================================
-- PHẦN 1: XÁC ĐỊNH BUSINESS PROCESS & GRAIN (KIMBALL 4-STEP)
-- ============================================================
-- 1. Business Process:
--    E-commerce Sales Order Line Transactions (giao dịch bán hàng
--    theo từng dòng sản phẩm trong đơn hàng).
--
-- 2. Grain (Mức độ chi tiết nguyên tử):
--    1 dòng trong mart.fact_sales = 1 dòng sản phẩm trong đơn hàng
--    (core.order_items.order_item_id).
--    - Bảo toàn đầy đủ chi tiết sản phẩm, số lượng, chiết khấu, giá vốn.
--    - Hỗ trợ tính KPI ở cả mức item (revenue, COGS, gross profit theo
--      product/category) lẫn mức order (Total Orders, AOV qua degenerate
--      dimension order_id).
--    - Lưu toàn bộ các trạng thái đơn hàng (pending, confirmed, shipped,
--      completed, cancelled) qua dim_order_status (có cờ is_revenue_recognized)
--      để vừa phân tích funnel đơn hàng, vừa đối soát 100% với OLTP.
--    - Đơn hàng chưa có bản ghi thanh toán (core.payments) được ánh xạ
--      về thành viên 'unknown' trong dim_payment_method để không làm mất
--      dữ liệu khi join.
--    - Quy ước ngày nghiệp vụ: múi giờ 'Asia/Ho_Chi_Minh' (+07:00),
--      nhất quán với Data Contract và Lab 3.
--
-- 3. Dimensions (Star Schema trong schema mart):
--    - mart.dim_date           (date_key YYYYMMDD)
--    - mart.dim_customer       (customer_key, natural key customer_id)
--    - mart.dim_product        (product_key, denormalized category + parent_category)
--    - mart.dim_payment_method (payment_method_key, gồm cả 'unknown')
--    - mart.dim_order_status   (order_status_key, gồm cờ is_revenue_recognized)
--
-- 4. Fact:
--    - mart.fact_sales         (sales_key, grain key order_item_id,
--                               degenerate order_id, channel, shipping_city,
--                               payment_status, và các measures cộng gộp được:
--                               quantity, gross_amount, discount_amount,
--                               net_revenue, cogs_amount, gross_profit)
-- ============================================================

CREATE SCHEMA IF NOT EXISTS mart;

-- ============================================================
-- PHẦN 2: DDL - DIMENSIONS & FACT TABLE
-- ============================================================

-- 2.1. DIM_DATE
CREATE TABLE IF NOT EXISTS mart.dim_date (
    date_key            INTEGER PRIMARY KEY,         -- YYYYMMDD
    full_date           DATE NOT NULL UNIQUE,
    year                SMALLINT NOT NULL,
    quarter             SMALLINT NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    month               SMALLINT NOT NULL CHECK (month BETWEEN 1 AND 12),
    month_name          VARCHAR(20) NOT NULL,
    month_start_date    DATE NOT NULL,
    week_of_year        SMALLINT NOT NULL CHECK (week_of_year BETWEEN 1 AND 53),
    day_of_month        SMALLINT NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),
    day_of_week         SMALLINT NOT NULL CHECK (day_of_week BETWEEN 1 AND 7), -- 1=Mon..7=Sun
    day_name            VARCHAR(20) NOT NULL,
    is_weekend          BOOLEAN NOT NULL
);

-- 2.2. DIM_CUSTOMER
CREATE TABLE IF NOT EXISTS mart.dim_customer (
    customer_key        BIGSERIAL PRIMARY KEY,
    customer_id         VARCHAR(20) NOT NULL UNIQUE,
    full_name           VARCHAR(150) NOT NULL,
    email               VARCHAR(255) NOT NULL,
    phone               VARCHAR(30),
    city                VARCHAR(100),
    customer_segment    VARCHAR(50) NOT NULL,
    status              VARCHAR(20) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2.3. DIM_PRODUCT (Denormalized Category & Parent Category)
CREATE TABLE IF NOT EXISTS mart.dim_product (
    product_key          BIGSERIAL PRIMARY KEY,
    product_id           VARCHAR(20) NOT NULL UNIQUE,
    product_name         VARCHAR(200) NOT NULL,
    category_id          VARCHAR(20) NOT NULL,
    category_name        VARCHAR(120) NOT NULL,
    parent_category_id   VARCHAR(20),
    parent_category_name VARCHAR(120),
    unit_price           NUMERIC(14,2) NOT NULL CHECK (unit_price >= 0),
    cost_price           NUMERIC(14,2) NOT NULL CHECK (cost_price >= 0),
    status               VARCHAR(20) NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL,
    loaded_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2.4. DIM_PAYMENT_METHOD
CREATE TABLE IF NOT EXISTS mart.dim_payment_method (
    payment_method_key  SERIAL PRIMARY KEY,
    payment_method_code VARCHAR(30) NOT NULL UNIQUE,
    payment_method_name VARCHAR(60) NOT NULL,
    payment_group       VARCHAR(30) NOT NULL,
    is_digital          BOOLEAN NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2.5. DIM_ORDER_STATUS
CREATE TABLE IF NOT EXISTS mart.dim_order_status (
    order_status_key      SERIAL PRIMARY KEY,
    order_status_code     VARCHAR(20) NOT NULL UNIQUE,
    order_status_name     VARCHAR(40) NOT NULL,
    status_group          VARCHAR(20) NOT NULL,
    is_completed          BOOLEAN NOT NULL,
    is_cancelled          BOOLEAN NOT NULL,
    is_revenue_recognized BOOLEAN NOT NULL,
    loaded_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2.6. FACT_SALES
CREATE TABLE IF NOT EXISTS mart.fact_sales (
    sales_key           BIGSERIAL PRIMARY KEY,
    order_item_id       VARCHAR(20) NOT NULL UNIQUE, -- Natural grain key
    order_id            VARCHAR(20) NOT NULL,        -- Degenerate dimension
    order_date_key      INTEGER NOT NULL REFERENCES mart.dim_date(date_key),
    customer_key        BIGINT NOT NULL REFERENCES mart.dim_customer(customer_key),
    product_key         BIGINT NOT NULL REFERENCES mart.dim_product(product_key),
    payment_method_key  INTEGER NOT NULL REFERENCES mart.dim_payment_method(payment_method_key),
    order_status_key    INTEGER NOT NULL REFERENCES mart.dim_order_status(order_status_key),
    channel             VARCHAR(20) NOT NULL,
    shipping_city       VARCHAR(100),
    payment_status      VARCHAR(20) NOT NULL,
    quantity            INTEGER NOT NULL CHECK (quantity > 0),
    unit_price          NUMERIC(14,2) NOT NULL CHECK (unit_price >= 0),
    cost_price          NUMERIC(14,2) NOT NULL CHECK (cost_price >= 0),
    gross_amount        NUMERIC(14,2) NOT NULL CHECK (gross_amount >= 0),
    discount_amount     NUMERIC(14,2) NOT NULL CHECK (discount_amount >= 0),
    net_revenue         NUMERIC(14,2) NOT NULL CHECK (net_revenue >= 0),
    cogs_amount         NUMERIC(14,2) NOT NULL CHECK (cogs_amount >= 0),
    gross_profit        NUMERIC(14,2) NOT NULL,
    order_timestamp     TIMESTAMPTZ NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Indexes tối ưu truy vấn phân tích trên Star Schema
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_date
    ON mart.fact_sales(order_date_key);

CREATE INDEX IF NOT EXISTS idx_fact_sales_customer
    ON mart.fact_sales(customer_key);

CREATE INDEX IF NOT EXISTS idx_fact_sales_product
    ON mart.fact_sales(product_key);

CREATE INDEX IF NOT EXISTS idx_fact_sales_payment_method
    ON mart.fact_sales(payment_method_key);

CREATE INDEX IF NOT EXISTS idx_fact_sales_order_status
    ON mart.fact_sales(order_status_key);

CREATE INDEX IF NOT EXISTS idx_fact_sales_order_id
    ON mart.fact_sales(order_id);

CREATE INDEX IF NOT EXISTS idx_fact_sales_channel
    ON mart.fact_sales(channel);

CREATE INDEX IF NOT EXISTS idx_dim_product_category
    ON mart.dim_product(category_id);

CREATE INDEX IF NOT EXISTS idx_dim_customer_segment
    ON mart.dim_customer(customer_segment);

-- ============================================================
-- PHẦN 3: IDEMPOTENT LOAD SCRIPT (CORE OLTP -> MART)
-- ============================================================

-- 3.1. Load dim_date (bao phủ trọn năm theo khoảng ngày trong core.orders)
WITH date_bounds AS (
    SELECT
        COALESCE(
            DATE_TRUNC('year', MIN(order_date AT TIME ZONE 'Asia/Ho_Chi_Minh'))::date,
            DATE '2026-01-01'
        ) AS start_date,
        COALESCE(
            (DATE_TRUNC('year', MAX(order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')) + INTERVAL '1 year - 1 day')::date,
            DATE '2026-12-31'
        ) AS end_date
    FROM core.orders
),
calendar AS (
    SELECT gs::date AS full_date
    FROM date_bounds b,
         generate_series(b.start_date, b.end_date, INTERVAL '1 day') AS gs
)
INSERT INTO mart.dim_date (
    date_key,
    full_date,
    year,
    quarter,
    month,
    month_name,
    month_start_date,
    week_of_year,
    day_of_month,
    day_of_week,
    day_name,
    is_weekend
)
SELECT
    TO_CHAR(full_date, 'YYYYMMDD')::integer               AS date_key,
    full_date,
    EXTRACT(YEAR FROM full_date)::smallint                AS year,
    EXTRACT(QUARTER FROM full_date)::smallint             AS quarter,
    EXTRACT(MONTH FROM full_date)::smallint               AS month,
    TRIM(TO_CHAR(full_date, 'Month'))                     AS month_name,
    DATE_TRUNC('month', full_date)::date                  AS month_start_date,
    EXTRACT(WEEK FROM full_date)::smallint                AS week_of_year,
    EXTRACT(DAY FROM full_date)::smallint                 AS day_of_month,
    EXTRACT(ISODOW FROM full_date)::smallint              AS day_of_week,
    TRIM(TO_CHAR(full_date, 'Day'))                       AS day_name,
    EXTRACT(ISODOW FROM full_date) IN (6, 7)              AS is_weekend
FROM calendar
ON CONFLICT (date_key) DO UPDATE SET
    full_date        = EXCLUDED.full_date,
    year             = EXCLUDED.year,
    quarter          = EXCLUDED.quarter,
    month            = EXCLUDED.month,
    month_name       = EXCLUDED.month_name,
    month_start_date = EXCLUDED.month_start_date,
    week_of_year     = EXCLUDED.week_of_year,
    day_of_month     = EXCLUDED.day_of_month,
    day_of_week      = EXCLUDED.day_of_week,
    day_name         = EXCLUDED.day_name,
    is_weekend       = EXCLUDED.is_weekend;

-- 3.2. Load dim_customer
INSERT INTO mart.dim_customer (
    customer_id,
    full_name,
    email,
    phone,
    city,
    customer_segment,
    status,
    created_at,
    updated_at,
    loaded_at
)
SELECT
    c.customer_id,
    c.full_name,
    c.email,
    c.phone,
    c.city,
    c.customer_segment,
    c.status,
    c.created_at,
    c.updated_at,
    now()
FROM core.customers c
ON CONFLICT (customer_id) DO UPDATE SET
    full_name        = EXCLUDED.full_name,
    email            = EXCLUDED.email,
    phone            = EXCLUDED.phone,
    city             = EXCLUDED.city,
    customer_segment = EXCLUDED.customer_segment,
    status           = EXCLUDED.status,
    updated_at       = EXCLUDED.updated_at,
    loaded_at        = now();

-- 3.3. Load dim_product (denormalize categories + parent categories)
INSERT INTO mart.dim_product (
    product_id,
    product_name,
    category_id,
    category_name,
    parent_category_id,
    parent_category_name,
    unit_price,
    cost_price,
    status,
    created_at,
    updated_at,
    loaded_at
)
SELECT
    p.product_id,
    p.product_name,
    c.category_id,
    c.category_name,
    c.parent_category_id,
    COALESCE(pc.category_name, c.category_name) AS parent_category_name,
    p.unit_price,
    p.cost_price,
    p.status,
    p.created_at,
    p.updated_at,
    now()
FROM core.products p
JOIN core.categories c
  ON c.category_id = p.category_id
LEFT JOIN core.categories pc
  ON pc.category_id = c.parent_category_id
ON CONFLICT (product_id) DO UPDATE SET
    product_name         = EXCLUDED.product_name,
    category_id          = EXCLUDED.category_id,
    category_name        = EXCLUDED.category_name,
    parent_category_id   = EXCLUDED.parent_category_id,
    parent_category_name = EXCLUDED.parent_category_name,
    unit_price           = EXCLUDED.unit_price,
    cost_price           = EXCLUDED.cost_price,
    status               = EXCLUDED.status,
    updated_at           = EXCLUDED.updated_at,
    loaded_at            = now();

-- 3.4. Load dim_payment_method (bao gồm thành viên 'unknown' cho đơn chưa có payment)
INSERT INTO mart.dim_payment_method (
    payment_method_code,
    payment_method_name,
    payment_group,
    is_digital,
    loaded_at
)
VALUES
    ('cash',          'Cash on Delivery',   'offline', FALSE, now()),
    ('bank_transfer', 'Bank Transfer',      'digital', TRUE,  now()),
    ('card',          'Credit / Debit Card','digital', TRUE,  now()),
    ('e_wallet',      'E-Wallet',           'digital', TRUE,  now()),
    ('unknown',       'Unknown / Unpaid',   'unknown', FALSE, now())
ON CONFLICT (payment_method_code) DO UPDATE SET
    payment_method_name = EXCLUDED.payment_method_name,
    payment_group       = EXCLUDED.payment_group,
    is_digital          = EXCLUDED.is_digital,
    loaded_at           = now();

-- 3.5. Load dim_order_status
INSERT INTO mart.dim_order_status (
    order_status_code,
    order_status_name,
    status_group,
    is_completed,
    is_cancelled,
    is_revenue_recognized,
    loaded_at
)
VALUES
    ('pending',   'Pending',   'in_progress', FALSE, FALSE, FALSE, now()),
    ('confirmed', 'Confirmed', 'in_progress', FALSE, FALSE, FALSE, now()),
    ('shipped',   'Shipped',   'in_progress', FALSE, FALSE, FALSE, now()),
    ('completed', 'Completed', 'completed',   TRUE,  FALSE, TRUE,  now()),
    ('cancelled', 'Cancelled', 'cancelled',   FALSE, TRUE,  FALSE, now())
ON CONFLICT (order_status_code) DO UPDATE SET
    order_status_name     = EXCLUDED.order_status_name,
    status_group          = EXCLUDED.status_group,
    is_completed          = EXCLUDED.is_completed,
    is_cancelled          = EXCLUDED.is_cancelled,
    is_revenue_recognized = EXCLUDED.is_revenue_recognized,
    loaded_at             = now();

-- 3.6. Load fact_sales (1 dòng = 1 order_item; chọn tối đa 1 payment ưu tiên theo order_id)
WITH latest_payment_per_order AS (
    SELECT DISTINCT ON (order_id)
        order_id,
        payment_method,
        payment_status
    FROM core.payments
    ORDER BY
        order_id,
        CASE payment_status
            WHEN 'success'  THEN 1
            WHEN 'pending'  THEN 2
            WHEN 'refunded' THEN 3
            WHEN 'failed'   THEN 4
            ELSE 5
        END,
        payment_date DESC,
        updated_at DESC,
        payment_id DESC
)
INSERT INTO mart.fact_sales (
    order_item_id,
    order_id,
    order_date_key,
    customer_key,
    product_key,
    payment_method_key,
    order_status_key,
    channel,
    shipping_city,
    payment_status,
    quantity,
    unit_price,
    cost_price,
    gross_amount,
    discount_amount,
    net_revenue,
    cogs_amount,
    gross_profit,
    order_timestamp,
    loaded_at
)
SELECT
    oi.order_item_id,
    o.order_id,
    TO_CHAR((o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date, 'YYYYMMDD')::integer AS order_date_key,
    dc.customer_key,
    dp.product_key,
    dpm.payment_method_key,
    dos.order_status_key,
    o.channel,
    o.shipping_city,
    COALESCE(lp.payment_status, 'unpaid')                          AS payment_status,
    oi.quantity,
    oi.unit_price,
    p.cost_price,
    (oi.quantity * oi.unit_price)::numeric(14,2)                   AS gross_amount,
    oi.discount_amount,
    (oi.quantity * oi.unit_price - oi.discount_amount)::numeric(14,2) AS net_revenue,
    (oi.quantity * p.cost_price)::numeric(14,2)                    AS cogs_amount,
    ((oi.quantity * oi.unit_price - oi.discount_amount)
        - (oi.quantity * p.cost_price))::numeric(14,2)             AS gross_profit,
    o.order_date                                                   AS order_timestamp,
    now()
FROM core.order_items oi
JOIN core.orders o
  ON o.order_id = oi.order_id
JOIN core.products p
  ON p.product_id = oi.product_id
LEFT JOIN latest_payment_per_order lp
  ON lp.order_id = o.order_id
JOIN mart.dim_customer dc
  ON dc.customer_id = o.customer_id
JOIN mart.dim_product dp
  ON dp.product_id = oi.product_id
JOIN mart.dim_payment_method dpm
  ON dpm.payment_method_code = COALESCE(lp.payment_method, 'unknown')
JOIN mart.dim_order_status dos
  ON dos.order_status_code = o.status
ON CONFLICT (order_item_id) DO UPDATE SET
    order_id           = EXCLUDED.order_id,
    order_date_key     = EXCLUDED.order_date_key,
    customer_key       = EXCLUDED.customer_key,
    product_key        = EXCLUDED.product_key,
    payment_method_key = EXCLUDED.payment_method_key,
    order_status_key   = EXCLUDED.order_status_key,
    channel            = EXCLUDED.channel,
    shipping_city      = EXCLUDED.shipping_city,
    payment_status     = EXCLUDED.payment_status,
    quantity           = EXCLUDED.quantity,
    unit_price         = EXCLUDED.unit_price,
    cost_price         = EXCLUDED.cost_price,
    gross_amount       = EXCLUDED.gross_amount,
    discount_amount    = EXCLUDED.discount_amount,
    net_revenue        = EXCLUDED.net_revenue,
    cogs_amount        = EXCLUDED.cogs_amount,
    gross_profit       = EXCLUDED.gross_profit,
    order_timestamp    = EXCLUDED.order_timestamp,
    loaded_at          = now();

-- Kiểm tra số dòng các bảng trong mart
SELECT 'dim_date'           AS mart_table, COUNT(*) AS row_count FROM mart.dim_date
UNION ALL
SELECT 'dim_customer',       COUNT(*) FROM mart.dim_customer
UNION ALL
SELECT 'dim_product',        COUNT(*) FROM mart.dim_product
UNION ALL
SELECT 'dim_payment_method', COUNT(*) FROM mart.dim_payment_method
UNION ALL
SELECT 'dim_order_status',   COUNT(*) FROM mart.dim_order_status
UNION ALL
SELECT 'fact_sales',         COUNT(*) FROM mart.fact_sales;

-- ============================================================
-- PHẦN 4: TRUY VẤN KPI TỪ DATA MART (CHỈ DÙNG SCHEMA MART)
-- ============================================================

-- KPI 1: Tổng quan kinh doanh (Completed Orders)
SELECT
    COUNT(DISTINCT fs.order_id)                             AS total_completed_orders,
    COUNT(DISTINCT fs.customer_key)                         AS active_customers,
    SUM(fs.quantity)                                        AS total_units_sold,
    ROUND(SUM(fs.gross_amount), 2)                          AS gross_revenue,
    ROUND(SUM(fs.discount_amount), 2)                       AS total_discount,
    ROUND(SUM(fs.net_revenue), 2)                           AS total_net_revenue,
    ROUND(SUM(fs.cogs_amount), 2)                           AS total_cogs,
    ROUND(SUM(fs.gross_profit), 2)                          AS total_gross_profit,
    ROUND(SUM(fs.gross_profit) * 100.0 / NULLIF(SUM(fs.net_revenue), 0), 2) AS gross_margin_pct,
    ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.order_id), 0), 2)  AS aov
FROM mart.fact_sales fs
JOIN mart.dim_order_status dos
  ON dos.order_status_key = fs.order_status_key
WHERE dos.is_revenue_recognized = TRUE;

-- KPI 2: Doanh thu & Lợi nhuận gộp theo Tháng (Completed Orders)
SELECT
    dd.month_start_date                                     AS order_month,
    COUNT(DISTINCT fs.order_id)                             AS completed_orders,
    COUNT(DISTINCT fs.customer_key)                         AS active_customers,
    SUM(fs.quantity)                                        AS total_units_sold,
    ROUND(SUM(fs.net_revenue), 2)                           AS net_revenue,
    ROUND(SUM(fs.gross_profit), 2)                          AS gross_profit,
    ROUND(SUM(fs.gross_profit) * 100.0 / NULLIF(SUM(fs.net_revenue), 0), 2) AS gross_margin_pct,
    ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.order_id), 0), 2)  AS aov
FROM mart.fact_sales fs
JOIN mart.dim_date dd
  ON dd.date_key = fs.order_date_key
JOIN mart.dim_order_status dos
  ON dos.order_status_key = fs.order_status_key
WHERE dos.is_revenue_recognized = TRUE
GROUP BY dd.month_start_date
ORDER BY dd.month_start_date;

-- KPI 3: Doanh thu theo Parent Category & Category (Completed Orders)
SELECT
    dp.parent_category_name,
    dp.category_name,
    COUNT(DISTINCT fs.order_id)                             AS completed_orders,
    SUM(fs.quantity)                                        AS total_units_sold,
    ROUND(SUM(fs.net_revenue), 2)                           AS net_revenue,
    ROUND(SUM(fs.gross_profit), 2)                          AS gross_profit,
    ROUND(SUM(fs.gross_profit) * 100.0 / NULLIF(SUM(fs.net_revenue), 0), 2) AS gross_margin_pct
FROM mart.fact_sales fs
JOIN mart.dim_product dp
  ON dp.product_key = fs.product_key
JOIN mart.dim_order_status dos
  ON dos.order_status_key = fs.order_status_key
WHERE dos.is_revenue_recognized = TRUE
GROUP BY dp.parent_category_name, dp.category_name
ORDER BY net_revenue DESC;

-- KPI 4: Doanh thu theo Phương thức thanh toán & Kênh bán hàng (Completed Orders)
SELECT
    dpm.payment_method_name,
    fs.channel,
    COUNT(DISTINCT fs.order_id)                             AS completed_orders,
    ROUND(SUM(fs.net_revenue), 2)                           AS net_revenue,
    ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.order_id), 0), 2) AS aov
FROM mart.fact_sales fs
JOIN mart.dim_payment_method dpm
  ON dpm.payment_method_key = fs.payment_method_key
JOIN mart.dim_order_status dos
  ON dos.order_status_key = fs.order_status_key
WHERE dos.is_revenue_recognized = TRUE
GROUP BY dpm.payment_method_name, fs.channel
ORDER BY net_revenue DESC;

-- KPI 5: Hiệu quả theo Phân khúc khách hàng (Customer Segment - Completed Orders)
SELECT
    dc.customer_segment,
    COUNT(DISTINCT fs.customer_key)                         AS active_customers,
    COUNT(DISTINCT fs.order_id)                             AS completed_orders,
    ROUND(SUM(fs.net_revenue), 2)                           AS net_revenue,
    ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.order_id), 0), 2)     AS aov,
    ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.customer_key), 0), 2) AS revenue_per_customer
FROM mart.fact_sales fs
JOIN mart.dim_customer dc
  ON dc.customer_key = fs.customer_key
JOIN mart.dim_order_status dos
  ON dos.order_status_key = fs.order_status_key
WHERE dos.is_revenue_recognized = TRUE
GROUP BY dc.customer_segment
ORDER BY net_revenue DESC;

-- ============================================================
-- PHẦN 5: 5 QUERY ĐỐI SOÁT OLTP (CORE) <-> DATA MART (MART)
-- ============================================================

-- Đối soát 1: Tổng số dòng (grain) & số thực thể duy nhất (orders, customers, products)
WITH oltp AS (
    SELECT
        COUNT(*)                         AS item_rows,
        COUNT(DISTINCT oi.order_id)      AS distinct_orders,
        COUNT(DISTINCT o.customer_id)    AS distinct_customers,
        COUNT(DISTINCT oi.product_id)    AS distinct_products
    FROM core.order_items oi
    JOIN core.orders o ON o.order_id = oi.order_id
),
dm AS (
    SELECT
        COUNT(*)                         AS item_rows,
        COUNT(DISTINCT order_id)         AS distinct_orders,
        COUNT(DISTINCT customer_key)     AS distinct_customers,
        COUNT(DISTINCT product_key)      AS distinct_products
    FROM mart.fact_sales
)
SELECT
    'RECON_1_ROW_AND_ENTITY_COUNTS'              AS check_name,
    oltp.item_rows                               AS oltp_item_rows,
    dm.item_rows                                 AS mart_item_rows,
    (dm.item_rows - oltp.item_rows)              AS diff_item_rows,
    oltp.distinct_orders                         AS oltp_orders,
    dm.distinct_orders                           AS mart_orders,
    (dm.distinct_orders - oltp.distinct_orders)  AS diff_orders,
    oltp.distinct_customers                      AS oltp_customers,
    dm.distinct_customers                        AS mart_customers,
    oltp.distinct_products                       AS oltp_products,
    dm.distinct_products                         AS mart_products,
    CASE
        WHEN oltp.item_rows = dm.item_rows
         AND oltp.distinct_orders = dm.distinct_orders
         AND oltp.distinct_customers = dm.distinct_customers
         AND oltp.distinct_products = dm.distinct_products
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM oltp, dm;

-- Đối soát 2: Tổng các thước đo tài chính trên toàn bộ đơn hàng (quantity, gross, discount, net, cogs, profit)
WITH oltp AS (
    SELECT
        SUM(oi.quantity)                                                        AS total_qty,
        SUM(oi.quantity * oi.unit_price)::numeric(14,2)                         AS gross_amount,
        SUM(oi.discount_amount)::numeric(14,2)                                  AS discount_amount,
        SUM(oi.quantity * oi.unit_price - oi.discount_amount)::numeric(14,2)    AS net_revenue,
        SUM(oi.quantity * p.cost_price)::numeric(14,2)                          AS cogs_amount,
        SUM((oi.quantity * oi.unit_price - oi.discount_amount)
            - (oi.quantity * p.cost_price))::numeric(14,2)                      AS gross_profit
    FROM core.order_items oi
    JOIN core.products p ON p.product_id = oi.product_id
),
dm AS (
    SELECT
        SUM(quantity)                    AS total_qty,
        SUM(gross_amount)::numeric(14,2) AS gross_amount,
        SUM(discount_amount)::numeric(14,2) AS discount_amount,
        SUM(net_revenue)::numeric(14,2)  AS net_revenue,
        SUM(cogs_amount)::numeric(14,2)  AS cogs_amount,
        SUM(gross_profit)::numeric(14,2) AS gross_profit
    FROM mart.fact_sales
)
SELECT
    'RECON_2_TOTAL_FINANCIALS'                   AS check_name,
    (dm.total_qty - oltp.total_qty)              AS diff_qty,
    (dm.gross_amount - oltp.gross_amount)        AS diff_gross_amount,
    (dm.discount_amount - oltp.discount_amount)  AS diff_discount_amount,
    (dm.net_revenue - oltp.net_revenue)          AS diff_net_revenue,
    (dm.cogs_amount - oltp.cogs_amount)          AS diff_cogs_amount,
    (dm.gross_profit - oltp.gross_profit)        AS diff_gross_profit,
    oltp.net_revenue                             AS oltp_net_revenue,
    dm.net_revenue                               AS mart_net_revenue,
    CASE
        WHEN oltp.total_qty = dm.total_qty
         AND oltp.gross_amount = dm.gross_amount
         AND oltp.discount_amount = dm.discount_amount
         AND oltp.net_revenue = dm.net_revenue
         AND oltp.cogs_amount = dm.cogs_amount
         AND oltp.gross_profit = dm.gross_profit
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM oltp, dm;

-- Đối soát 3: Doanh thu Completed Orders giữa core.orders.order_total và mart.fact_sales.net_revenue
WITH oltp_completed AS (
    SELECT
        COUNT(*)                         AS completed_orders,
        SUM(order_total)::numeric(14,2)  AS completed_revenue
    FROM core.orders
    WHERE status = 'completed'
),
dm_completed AS (
    SELECT
        COUNT(DISTINCT fs.order_id)          AS completed_orders,
        SUM(fs.net_revenue)::numeric(14,2)   AS completed_revenue
    FROM mart.fact_sales fs
    JOIN mart.dim_order_status dos
      ON dos.order_status_key = fs.order_status_key
    WHERE dos.is_revenue_recognized = TRUE
)
SELECT
    'RECON_3_COMPLETED_REVENUE'                          AS check_name,
    oc.completed_orders                                  AS oltp_completed_orders,
    dc.completed_orders                                  AS mart_completed_orders,
    (dc.completed_orders - oc.completed_orders)          AS diff_orders,
    oc.completed_revenue                                 AS oltp_order_total_sum,
    dc.completed_revenue                                 AS mart_net_revenue_sum,
    (dc.completed_revenue - oc.completed_revenue)        AS diff_revenue,
    CASE
        WHEN oc.completed_orders = dc.completed_orders
         AND oc.completed_revenue = dc.completed_revenue
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM oltp_completed oc, dm_completed dc;

-- Đối soát 4: Đối soát chi tiết theo từng Order Status
WITH oltp_by_status AS (
    SELECT
        o.status                                                                AS order_status,
        COUNT(DISTINCT o.order_id)                                              AS order_count,
        COUNT(oi.order_item_id)                                                 AS item_count,
        SUM(oi.quantity * oi.unit_price - oi.discount_amount)::numeric(14,2)    AS net_revenue
    FROM core.orders o
    JOIN core.order_items oi ON oi.order_id = o.order_id
    GROUP BY o.status
),
dm_by_status AS (
    SELECT
        dos.order_status_code                                                   AS order_status,
        COUNT(DISTINCT fs.order_id)                                             AS order_count,
        COUNT(*)                                                                AS item_count,
        SUM(fs.net_revenue)::numeric(14,2)                                      AS net_revenue
    FROM mart.fact_sales fs
    JOIN mart.dim_order_status dos ON dos.order_status_key = fs.order_status_key
    GROUP BY dos.order_status_code
)
SELECT
    'RECON_4_BY_ORDER_STATUS'                                            AS check_name,
    COALESCE(o.order_status, m.order_status)                             AS order_status,
    COALESCE(o.order_count, 0)                                           AS oltp_orders,
    COALESCE(m.order_count, 0)                                           AS mart_orders,
    COALESCE(o.item_count, 0)                                            AS oltp_items,
    COALESCE(m.item_count, 0)                                            AS mart_items,
    COALESCE(o.net_revenue, 0)                                           AS oltp_revenue,
    COALESCE(m.net_revenue, 0)                                           AS mart_revenue,
    (COALESCE(m.net_revenue, 0) - COALESCE(o.net_revenue, 0))            AS diff_revenue,
    CASE
        WHEN COALESCE(o.order_count, 0) = COALESCE(m.order_count, 0)
         AND COALESCE(o.item_count, 0)  = COALESCE(m.item_count, 0)
         AND COALESCE(o.net_revenue, 0) = COALESCE(m.net_revenue, 0)
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM oltp_by_status o
FULL OUTER JOIN dm_by_status m
  ON o.order_status = m.order_status
ORDER BY order_status;

-- Đối soát 5: Đối soát chi tiết theo Tháng (Asia/Ho_Chi_Minh) & Phương thức thanh toán
WITH latest_payment AS (
    SELECT DISTINCT ON (order_id)
        order_id,
        payment_method
    FROM core.payments
    ORDER BY
        order_id,
        CASE payment_status
            WHEN 'success'  THEN 1
            WHEN 'pending'  THEN 2
            WHEN 'refunded' THEN 3
            WHEN 'failed'   THEN 4
            ELSE 5
        END,
        payment_date DESC,
        updated_at DESC,
        payment_id DESC
),
oltp_by_month_pm AS (
    SELECT
        DATE_TRUNC('month', o.order_date AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS order_month,
        COALESCE(lp.payment_method, 'unknown')                                  AS payment_method,
        COUNT(DISTINCT o.order_id)                                              AS order_count,
        COUNT(oi.order_item_id)                                                 AS item_count,
        SUM(oi.quantity * oi.unit_price - oi.discount_amount)::numeric(14,2)    AS net_revenue
    FROM core.orders o
    JOIN core.order_items oi ON oi.order_id = o.order_id
    LEFT JOIN latest_payment lp ON lp.order_id = o.order_id
    GROUP BY 1, 2
),
dm_by_month_pm AS (
    SELECT
        dd.month_start_date                 AS order_month,
        dpm.payment_method_code             AS payment_method,
        COUNT(DISTINCT fs.order_id)         AS order_count,
        COUNT(*)                            AS item_count,
        SUM(fs.net_revenue)::numeric(14,2)  AS net_revenue
    FROM mart.fact_sales fs
    JOIN mart.dim_date dd ON dd.date_key = fs.order_date_key
    JOIN mart.dim_payment_method dpm ON dpm.payment_method_key = fs.payment_method_key
    GROUP BY 1, 2
)
SELECT
    'RECON_5_BY_MONTH_AND_PAYMENT'                                       AS check_name,
    COALESCE(o.order_month, m.order_month)                               AS order_month,
    COALESCE(o.payment_method, m.payment_method)                         AS payment_method,
    COALESCE(o.order_count, 0)                                           AS oltp_orders,
    COALESCE(m.order_count, 0)                                           AS mart_orders,
    COALESCE(o.item_count, 0)                                            AS oltp_items,
    COALESCE(m.item_count, 0)                                            AS mart_items,
    COALESCE(o.net_revenue, 0)                                           AS oltp_revenue,
    COALESCE(m.net_revenue, 0)                                           AS mart_revenue,
    (COALESCE(m.net_revenue, 0) - COALESCE(o.net_revenue, 0))            AS diff_revenue,
    CASE
        WHEN COALESCE(o.order_count, 0) = COALESCE(m.order_count, 0)
         AND COALESCE(o.item_count, 0)  = COALESCE(m.item_count, 0)
         AND COALESCE(o.net_revenue, 0) = COALESCE(m.net_revenue, 0)
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM oltp_by_month_pm o
FULL OUTER JOIN dm_by_month_pm m
  ON o.order_month = m.order_month
 AND o.payment_method = m.payment_method
ORDER BY order_month, payment_method;
