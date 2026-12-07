-- Lab 1: tự hoàn thiện DDL theo business requirements và data contract.
-- Viết CREATE SCHEMA core, CREATE TABLE cho 6 entity, PK/FK/CHECK/UNIQUE,
-- index, và các câu SELECT kiểm chứng. Không nạp seed data ở Lab 1.

CREATE SCHEMA IF NOT EXISTS core;

-- =============================================================================
-- 1. Tables in dependency order
-- =============================================================================

CREATE TABLE IF NOT EXISTS core.categories (
    category_id        VARCHAR(20)  NOT NULL,
    category_name      VARCHAR(100) NOT NULL,
    parent_category_id VARCHAR(20),
    description        TEXT,
    is_active          BOOLEAN      NOT NULL DEFAULT TRUE,
    source_system      VARCHAR(50)  NOT NULL DEFAULT 'oltp',
    ingested_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_categories PRIMARY KEY (category_id),
    CONSTRAINT uq_categories_name UNIQUE (category_name),
    CONSTRAINT fk_categories_parent FOREIGN KEY (parent_category_id)
        REFERENCES core.categories (category_id),
    CONSTRAINT ck_categories_not_self_parent CHECK (
        parent_category_id IS NULL OR parent_category_id <> category_id
    )
);

CREATE TABLE IF NOT EXISTS core.customers (
    customer_id      VARCHAR(20)  NOT NULL,
    full_name        VARCHAR(150) NOT NULL,
    email            VARCHAR(255) NOT NULL,
    phone            VARCHAR(30),
    customer_segment VARCHAR(50)  NOT NULL DEFAULT 'standard',
    city             VARCHAR(100),
    country          VARCHAR(100) NOT NULL DEFAULT 'Vietnam',
    status           VARCHAR(20)  NOT NULL DEFAULT 'active',
    registered_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    source_system    VARCHAR(50)  NOT NULL DEFAULT 'oltp',
    ingested_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_customers PRIMARY KEY (customer_id),
    CONSTRAINT uq_customers_email UNIQUE (email),
    CONSTRAINT ck_customers_email_format CHECK (
        email ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'
    ),
    CONSTRAINT ck_customers_status CHECK (status IN ('active', 'inactive'))
);

CREATE TABLE IF NOT EXISTS core.products (
    product_id    VARCHAR(20)    NOT NULL,
    sku           VARCHAR(50),
    product_name  VARCHAR(200)   NOT NULL,
    category_id   VARCHAR(20)    NOT NULL,
    unit_price    NUMERIC(14,2)  NOT NULL,
    cost_price    NUMERIC(14,2)  NOT NULL,
    status        VARCHAR(20)    NOT NULL DEFAULT 'active',
    source_system VARCHAR(50)    NOT NULL DEFAULT 'oltp',
    ingested_at   TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    created_at    TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ    NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_products PRIMARY KEY (product_id),
    CONSTRAINT uq_products_sku UNIQUE (sku),
    CONSTRAINT fk_products_category FOREIGN KEY (category_id)
        REFERENCES core.categories (category_id),
    CONSTRAINT ck_products_unit_price CHECK (unit_price >= 0),
    CONSTRAINT ck_products_cost_price CHECK (cost_price >= 0),
    CONSTRAINT ck_products_status CHECK (status IN ('active', 'inactive', 'discontinued'))
);

CREATE TABLE IF NOT EXISTS core.orders (
    order_id         VARCHAR(20)   NOT NULL,
    customer_id      VARCHAR(20)   NOT NULL,
    order_date       TIMESTAMPTZ   NOT NULL,
    order_status     VARCHAR(20)   NOT NULL DEFAULT 'pending',
    channel          VARCHAR(20)   NOT NULL,
    gross_amount     NUMERIC(14,2) NOT NULL DEFAULT 0,
    discount_amount  NUMERIC(14,2) NOT NULL DEFAULT 0,
    net_amount       NUMERIC(14,2) NOT NULL DEFAULT 0,
    currency         VARCHAR(10)   NOT NULL DEFAULT 'VND',
    shipping_address TEXT,
    source_system    VARCHAR(50)   NOT NULL DEFAULT 'oltp',
    ingested_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_orders PRIMARY KEY (order_id),
    CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id)
        REFERENCES core.customers (customer_id),
    CONSTRAINT ck_orders_status CHECK (
        order_status IN ('pending', 'confirmed', 'shipped', 'completed', 'cancelled')
    ),
    CONSTRAINT ck_orders_channel CHECK (channel IN ('web', 'mobile_app', 'social')),
    CONSTRAINT ck_orders_gross_amount CHECK (gross_amount >= 0),
    CONSTRAINT ck_orders_discount_amount CHECK (
        discount_amount >= 0 AND discount_amount <= gross_amount
    ),
    CONSTRAINT ck_orders_net_amount CHECK (
        net_amount >= 0 AND net_amount = gross_amount - discount_amount
    )
);

CREATE TABLE IF NOT EXISTS core.order_items (
    order_item_id   VARCHAR(20)   NOT NULL,
    order_id        VARCHAR(20)   NOT NULL,
    product_id      VARCHAR(20)   NOT NULL,
    quantity        INTEGER       NOT NULL,
    unit_price      NUMERIC(14,2) NOT NULL,
    gross_amount    NUMERIC(14,2) NOT NULL,
    discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
    net_amount      NUMERIC(14,2) NOT NULL,
    source_system   VARCHAR(50)   NOT NULL DEFAULT 'oltp',
    ingested_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_order_items PRIMARY KEY (order_item_id),
    CONSTRAINT fk_order_items_order FOREIGN KEY (order_id)
        REFERENCES core.orders (order_id),
    CONSTRAINT fk_order_items_product FOREIGN KEY (product_id)
        REFERENCES core.products (product_id),
    CONSTRAINT uq_order_items_order_product UNIQUE (order_id, product_id),
    CONSTRAINT ck_order_items_quantity CHECK (quantity > 0),
    CONSTRAINT ck_order_items_unit_price CHECK (unit_price >= 0),
    CONSTRAINT ck_order_items_gross_amount CHECK (
        gross_amount = ROUND(quantity * unit_price, 2)
    ),
    CONSTRAINT ck_order_items_discount_amount CHECK (
        discount_amount >= 0 AND discount_amount <= gross_amount
    ),
    CONSTRAINT ck_order_items_net_amount CHECK (
        net_amount >= 0 AND net_amount = gross_amount - discount_amount
    )
);

CREATE TABLE IF NOT EXISTS core.payments (
    payment_id      VARCHAR(20)   NOT NULL,
    order_id        VARCHAR(20)   NOT NULL,
    payment_date    TIMESTAMPTZ   NOT NULL,
    payment_method  VARCHAR(20)   NOT NULL,
    payment_status  VARCHAR(20)   NOT NULL DEFAULT 'pending',
    amount          NUMERIC(14,2) NOT NULL,
    currency        VARCHAR(10)   NOT NULL DEFAULT 'VND',
    transaction_ref VARCHAR(100),
    source_system   VARCHAR(50)   NOT NULL DEFAULT 'oltp',
    ingested_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_payments PRIMARY KEY (payment_id),
    CONSTRAINT fk_payments_order FOREIGN KEY (order_id)
        REFERENCES core.orders (order_id),
    CONSTRAINT uq_payments_transaction_ref UNIQUE (transaction_ref),
    CONSTRAINT ck_payments_method CHECK (
        payment_method IN ('cash', 'bank_transfer', 'card', 'e_wallet')
    ),
    CONSTRAINT ck_payments_status CHECK (
        payment_status IN ('pending', 'success', 'failed', 'refunded')
    ),
    CONSTRAINT ck_payments_amount CHECK (amount >= 0)
);

-- =============================================================================
-- 2. Cross-table business rule #7 triggers (payment_date >= order_date)
-- =============================================================================

CREATE OR REPLACE FUNCTION core.fn_check_payment_date()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_order_date TIMESTAMPTZ;
BEGIN
    SELECT order_date
      INTO v_order_date
      FROM core.orders
     WHERE order_id = NEW.order_id;

    IF v_order_date IS NOT NULL AND NEW.payment_date < v_order_date THEN
        RAISE EXCEPTION
            'payment_date (%) cannot be earlier than order_date (%) for order_id %',
            NEW.payment_date, v_order_date, NEW.order_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_check_payment_date ON core.payments;
CREATE TRIGGER trg_check_payment_date
    BEFORE INSERT OR UPDATE OF order_id, payment_date
    ON core.payments
    FOR EACH ROW
    EXECUTE FUNCTION core.fn_check_payment_date();

CREATE OR REPLACE FUNCTION core.fn_check_order_date_vs_payments()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM core.payments p
         WHERE p.order_id = NEW.order_id
           AND p.payment_date < NEW.order_date
    ) THEN
        RAISE EXCEPTION
            'order_date (%) cannot be later than existing payment_date for order_id %',
            NEW.order_date, NEW.order_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_check_order_date_vs_payments ON core.orders;
CREATE TRIGGER trg_check_order_date_vs_payments
    BEFORE UPDATE OF order_date
    ON core.orders
    FOR EACH ROW
    EXECUTE FUNCTION core.fn_check_order_date_vs_payments();

-- =============================================================================
-- 3. Indexes
-- =============================================================================

-- Foreign key indexes (6)
CREATE INDEX IF NOT EXISTS idx_categories_parent_category_id
    ON core.categories (parent_category_id);

CREATE INDEX IF NOT EXISTS idx_products_category_id
    ON core.products (category_id);

CREATE INDEX IF NOT EXISTS idx_orders_customer_id
    ON core.orders (customer_id);

CREATE INDEX IF NOT EXISTS idx_order_items_order_id
    ON core.order_items (order_id);

CREATE INDEX IF NOT EXISTS idx_order_items_product_id
    ON core.order_items (product_id);

CREATE INDEX IF NOT EXISTS idx_payments_order_id
    ON core.payments (order_id);

-- KPI & operational query indexes (8)
CREATE INDEX IF NOT EXISTS idx_customers_status
    ON core.customers (status);

CREATE INDEX IF NOT EXISTS idx_customers_segment
    ON core.customers (customer_segment);

CREATE INDEX IF NOT EXISTS idx_products_status
    ON core.products (status);

CREATE INDEX IF NOT EXISTS idx_orders_order_date
    ON core.orders (order_date);

CREATE INDEX IF NOT EXISTS idx_orders_status_date
    ON core.orders (order_status, order_date);

CREATE INDEX IF NOT EXISTS idx_orders_channel
    ON core.orders (channel);

CREATE INDEX IF NOT EXISTS idx_orders_customer_date
    ON core.orders (customer_id, order_date);

CREATE INDEX IF NOT EXISTS idx_payments_status_date
    ON core.payments (payment_status, payment_date);

-- Incremental ETL watermark indexes (6)
CREATE INDEX IF NOT EXISTS idx_categories_updated_at
    ON core.categories (updated_at);

CREATE INDEX IF NOT EXISTS idx_customers_updated_at
    ON core.customers (updated_at);

CREATE INDEX IF NOT EXISTS idx_products_updated_at
    ON core.products (updated_at);

CREATE INDEX IF NOT EXISTS idx_orders_updated_at
    ON core.orders (updated_at);

CREATE INDEX IF NOT EXISTS idx_order_items_updated_at
    ON core.order_items (updated_at);

CREATE INDEX IF NOT EXISTS idx_payments_updated_at
    ON core.payments (updated_at);

-- =============================================================================
-- 4. Read-only verification queries
-- =============================================================================

-- 4.1 Verify exact 6 tables in schema core
SELECT
    COUNT(*) OVER () AS total_tables,
    table_schema,
    table_name,
    table_type
FROM information_schema.tables
WHERE table_schema = 'core'
  AND table_type = 'BASE TABLE'
ORDER BY table_name;

-- 4.2 Verify all 6 foreign key relationships in schema core
SELECT
    c.conname                                   AS constraint_name,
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
ORDER BY source_table, constraint_name;

-- 4.3 List PK, UNIQUE, and CHECK constraints in schema core
SELECT
    tc.table_name,
    tc.constraint_name,
    tc.constraint_type,
    COALESCE(pg_get_constraintdef(pgc.oid), '') AS constraint_definition
FROM information_schema.table_constraints tc
JOIN pg_namespace n ON n.nspname = tc.constraint_schema
JOIN pg_class tbl   ON tbl.relname = tc.table_name AND tbl.relnamespace = n.oid
JOIN pg_constraint pgc ON pgc.conname = tc.constraint_name AND pgc.conrelid = tbl.oid
WHERE tc.table_schema = 'core'
  AND tc.constraint_type IN ('PRIMARY KEY', 'UNIQUE', 'CHECK')
ORDER BY tc.table_name, tc.constraint_type, tc.constraint_name;

-- 4.4 List all indexes in schema core
SELECT
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'core'
ORDER BY tablename, indexname;

-- 4.5 Verify 0 rows in all 6 tables (no seed data in Lab 1)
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
