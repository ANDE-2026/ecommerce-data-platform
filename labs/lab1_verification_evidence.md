# Lab 1 — Bằng chứng kiểm tra và kết quả thực hiện

## 1. Danh sách deliverables đã hoàn thiện

- ERD DBML (tương thích `dbdiagram.io`): [`database/ecommerce_oltp.dbml`](../database/ecommerce_oltp.dbml)
- DDL tạo schema `core`, 6 bảng, PK/FK/UNIQUE/CHECK, trigger và index: [`sql/student/01_create_oltp.sql`](../sql/student/01_create_oltp.sql)
- Script kiểm chứng cấu trúc và từ chối dữ liệu vi phạm constraint (15 test case trong transaction rollback): [`sql/student/01_verify_oltp.sql`](../sql/student/01_verify_oltp.sql)
- Tài liệu bằng chứng kiểm tra: [`labs/lab1_verification_evidence.md`](./lab1_verification_evidence.md)

---

## 2. Khởi động PostgreSQL qua Docker Compose & Kiểm tra kết nối

### Lệnh chạy
```bash
docker compose up -d postgres
docker exec ecommerce-postgres pg_isready -U de_user -d ecommerce
```

### Kết quả thực tế
```text
[+] up 18/18
 ✔ Image postgres:16                            Pulled                     14.0s
 ✔ Network ecommerce-data-platform_default      Created                     0.1s
 ✔ Volume ecommerce-data-platform_postgres_data Created                     0.0s
 ✔ Container ecommerce-postgres                 Started                     0.8s
```
```text
/var/run/postgresql:5432 - accepting connections
```

---

## 3. Chạy DDL và kiểm tra tính idempotent (`sql/student/01_create_oltp.sql`)

### Lệnh chạy
```bash
docker exec -i ecommerce-postgres psql -U de_user -d ecommerce -v ON_ERROR_STOP=1 < sql/student/01_create_oltp.sql
```

Chạy 2 lần liên tiếp đều thoát với exit code `0` (lần 2 hiển thị `NOTICE: ... already exists, skipping` cho schema, bảng và index).

### 3.1. Kiểm tra đúng 6 bảng trong schema `core`
```text
 total_tables | table_schema | table_name  | table_type 
--------------+--------------+-------------+------------
            6 | core         | categories  | BASE TABLE
            6 | core         | customers   | BASE TABLE
            6 | core         | order_items | BASE TABLE
            6 | core         | orders      | BASE TABLE
            6 | core         | payments    | BASE TABLE
            6 | core         | products    | BASE TABLE
(6 rows)
```

### 3.2. Kiểm tra đúng 6 quan hệ Foreign Key
```text
    constraint_name     |   source_table   |   source_column    |  target_table   | target_column 
------------------------+------------------+--------------------+-----------------+---------------
 fk_categories_parent   | core.categories  | parent_category_id | core.categories | category_id
 fk_order_items_order   | core.order_items | order_id           | core.orders     | order_id
 fk_order_items_product | core.order_items | product_id         | core.products   | product_id
 fk_orders_customer     | core.orders      | customer_id        | core.customers  | customer_id
 fk_payments_order      | core.payments    | order_id           | core.orders     | order_id
 fk_products_category   | core.products    | category_id        | core.categories | category_id
(6 rows)
```

### 3.3. Danh sách PK, UNIQUE và CHECK constraints (30 constraints)
```text
 table_name  |        constraint_name         | constraint_type |                                                                                               constraint_definition                                                                                                
-------------+--------------------------------+-----------------+--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
 categories  | ck_categories_not_self_parent  | CHECK           | CHECK (((parent_category_id IS NULL) OR ((parent_category_id)::text <> (category_id)::text)))
 categories  | pk_categories                  | PRIMARY KEY     | PRIMARY KEY (category_id)
 categories  | uq_categories_name             | UNIQUE          | UNIQUE (category_name)
 customers   | ck_customers_email_format      | CHECK           | CHECK (((email)::text ~* '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'::text))
 customers   | ck_customers_status            | CHECK           | CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'inactive'::character varying])::text[])))
 customers   | pk_customers                   | PRIMARY KEY     | PRIMARY KEY (customer_id)
 customers   | uq_customers_email             | UNIQUE          | UNIQUE (email)
 order_items | ck_order_items_discount_amount | CHECK           | CHECK (((discount_amount >= (0)::numeric) AND (discount_amount <= gross_amount)))
 order_items | ck_order_items_gross_amount    | CHECK           | CHECK ((gross_amount = round(((quantity)::numeric * unit_price), 2)))
 order_items | ck_order_items_net_amount      | CHECK           | CHECK (((net_amount >= (0)::numeric) AND (net_amount = (gross_amount - discount_amount))))
 order_items | ck_order_items_quantity        | CHECK           | CHECK ((quantity > 0))
 order_items | ck_order_items_unit_price      | CHECK           | CHECK ((unit_price >= (0)::numeric))
 order_items | pk_order_items                 | PRIMARY KEY     | PRIMARY KEY (order_item_id)
 order_items | uq_order_items_order_product   | UNIQUE          | UNIQUE (order_id, product_id)
 orders      | ck_orders_channel              | CHECK           | CHECK (((channel)::text = ANY ((ARRAY['web'::character varying, 'mobile_app'::character varying, 'social'::character varying])::text[])))
 orders      | ck_orders_discount_amount      | CHECK           | CHECK (((discount_amount >= (0)::numeric) AND (discount_amount <= gross_amount)))
 orders      | ck_orders_gross_amount         | CHECK           | CHECK ((gross_amount >= (0)::numeric))
 orders      | ck_orders_net_amount           | CHECK           | CHECK (((net_amount >= (0)::numeric) AND (net_amount = (gross_amount - discount_amount))))
 orders      | ck_orders_status               | CHECK           | CHECK (((order_status)::text = ANY ((ARRAY['pending'::character varying, 'confirmed'::character varying, 'shipped'::character varying, 'completed'::character varying, 'cancelled'::character varying])::text[])))
 orders      | pk_orders                      | PRIMARY KEY     | PRIMARY KEY (order_id)
 payments    | ck_payments_amount             | CHECK           | CHECK ((amount >= (0)::numeric))
 payments    | ck_payments_method             | CHECK           | CHECK (((payment_method)::text = ANY ((ARRAY['cash'::character varying, 'bank_transfer'::character varying, 'card'::character varying, 'e_wallet'::character varying])::text[])))
 payments    | ck_payments_status             | CHECK           | CHECK (((payment_status)::text = ANY ((ARRAY['pending'::character varying, 'success'::character varying, 'failed'::character varying, 'refunded'::character varying])::text[])))
 payments    | pk_payments                    | PRIMARY KEY     | PRIMARY KEY (payment_id)
 payments    | uq_payments_transaction_ref    | UNIQUE          | UNIQUE (transaction_ref)
 products    | ck_products_cost_price         | CHECK           | CHECK ((cost_price >= (0)::numeric))
 products    | ck_products_status             | CHECK           | CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'inactive'::character varying, 'discontinued'::character varying])::text[])))
 products    | ck_products_unit_price         | CHECK           | CHECK ((unit_price >= (0)::numeric))
 products    | pk_products                    | PRIMARY KEY     | PRIMARY KEY (product_id)
 products    | uq_products_sku                | UNIQUE          | UNIQUE (sku)
(30 rows)
```

### 3.4. Danh sách Index trong schema `core` (31 indexes: 11 PK/UNIQUE + 20 custom index)
```text
  tablename  |             indexname             |                                                indexdef                                                 
-------------+-----------------------------------+---------------------------------------------------------------------------------------------------------
 categories  | idx_categories_parent_category_id | CREATE INDEX idx_categories_parent_category_id ON core.categories USING btree (parent_category_id)
 categories  | idx_categories_updated_at         | CREATE INDEX idx_categories_updated_at ON core.categories USING btree (updated_at)
 categories  | pk_categories                     | CREATE UNIQUE INDEX pk_categories ON core.categories USING btree (category_id)
 categories  | uq_categories_name                | CREATE UNIQUE INDEX uq_categories_name ON core.categories USING btree (category_name)
 customers   | idx_customers_segment        | CREATE INDEX idx_customers_segment ON core.customers USING btree (customer_segment)
 customers   | idx_customers_status         | CREATE INDEX idx_customers_status ON core.customers USING btree (status)
 customers   | idx_customers_updated_at     | CREATE INDEX idx_customers_updated_at ON core.customers USING btree (updated_at)
 customers   | pk_customers                 | CREATE UNIQUE INDEX pk_customers ON core.customers USING btree (customer_id)
 customers   | uq_customers_email           | CREATE UNIQUE INDEX uq_customers_email ON core.customers USING btree (email)
 order_items | idx_order_items_order_id     | CREATE INDEX idx_order_items_order_id ON core.order_items USING btree (order_id)
 order_items | idx_order_items_product_id   | CREATE INDEX idx_order_items_product_id ON core.order_items USING btree (product_id)
 order_items | idx_order_items_updated_at   | CREATE INDEX idx_order_items_updated_at ON core.order_items USING btree (updated_at)
 order_items | pk_order_items               | CREATE UNIQUE INDEX pk_order_items ON core.order_items USING btree (order_item_id)
 order_items | uq_order_items_order_product | CREATE UNIQUE INDEX uq_order_items_order_product ON core.order_items USING btree (order_id, product_id)
 orders      | idx_orders_channel           | CREATE INDEX idx_orders_channel ON core.orders USING btree (channel)
 orders      | idx_orders_customer_date     | CREATE INDEX idx_orders_customer_date ON core.orders USING btree (customer_id, order_date)
 orders      | idx_orders_customer_id       | CREATE INDEX idx_orders_customer_id ON core.orders USING btree (customer_id)
 orders      | idx_orders_order_date        | CREATE INDEX idx_orders_order_date ON core.orders USING btree (order_date)
 orders      | idx_orders_status_date       | CREATE INDEX idx_orders_status_date ON core.orders USING btree (order_status, order_date)
 orders      | idx_orders_updated_at        | CREATE INDEX idx_orders_updated_at ON core.orders USING btree (updated_at)
 orders      | pk_orders                    | CREATE UNIQUE INDEX pk_orders ON core.orders USING btree (order_id)
 payments    | idx_payments_order_id        | CREATE INDEX idx_payments_order_id ON core.payments USING btree (order_id)
 payments    | idx_payments_status_date     | CREATE INDEX idx_payments_status_date ON core.payments USING btree (payment_status, payment_date)
 payments    | idx_payments_updated_at      | CREATE INDEX idx_payments_updated_at ON core.payments USING btree (updated_at)
 payments    | pk_payments                  | CREATE UNIQUE INDEX pk_payments ON core.payments USING btree (payment_id)
 payments    | uq_payments_transaction_ref  | CREATE UNIQUE INDEX uq_payments_transaction_ref ON core.payments USING btree (transaction_ref)
 products    | idx_products_category_id     | CREATE INDEX idx_products_category_id ON core.products USING btree (category_id)
 products    | idx_products_status          | CREATE INDEX idx_products_status ON core.products USING btree (status)
 products    | idx_products_updated_at      | CREATE INDEX idx_products_updated_at ON core.products USING btree (updated_at)
 products    | pk_products                  | CREATE UNIQUE INDEX pk_products ON core.products USING btree (product_id)
 products    | uq_products_sku              | CREATE UNIQUE INDEX uq_products_sku ON core.products USING btree (sku)
(31 rows)
```

---

## 4. Kiểm chứng từ chối bản ghi vi phạm constraint (`sql/student/01_verify_oltp.sql`)

### 4.1. Chạy bộ 15 test case trong transaction rollback
```bash
docker exec -i ecommerce-postgres psql -U de_user -d ecommerce -v ON_ERROR_STOP=1 < sql/student/01_verify_oltp.sql
```

Kết quả thực tế:
```text
 core_table_count 
------------------
                6
(1 row)

        fk_name         |   source_table   |   source_column    |  target_table   | target_column 
------------------------+------------------+--------------------+-----------------+---------------
 fk_categories_parent   | core.categories  | parent_category_id | core.categories | category_id
 fk_order_items_order   | core.order_items | order_id           | core.orders     | order_id
 fk_order_items_product | core.order_items | product_id         | core.products   | product_id
 fk_orders_customer     | core.orders      | customer_id        | core.customers  | customer_id
 fk_payments_order      | core.payments    | order_id           | core.orders     | order_id
 fk_products_category   | core.products    | category_id        | core.categories | category_id
(6 rows)

  table_name   |           trigger_name           |     trigger_event     
---------------+----------------------------------+-----------------------
 core.orders   | trg_check_order_date_vs_payments | BEFORE UPDATE
 core.payments | trg_check_payment_date           | BEFORE INSERT, UPDATE
(2 rows)

BEGIN
INSERT 0 2
INSERT 0 1
INSERT 0 1
INSERT 0 1
INSERT 0 1
INSERT 0 1
NOTICE:  PASS [1_invalid_email_format]: rejected (23514) - new row for relation "customers" violates check constraint "ck_customers_email_format"
NOTICE:  PASS [2_duplicate_email]: rejected (23505) - duplicate key value violates unique constraint "uq_customers_email"
NOTICE:  PASS [3_invalid_customer_status]: rejected (23514) - new row for relation "customers" violates check constraint "ck_customers_status"
NOTICE:  PASS [4_negative_unit_price]: rejected (23514) - new row for relation "products" violates check constraint "ck_products_unit_price"
NOTICE:  PASS [5_nonexistent_category_fk]: rejected (23503) - insert or update on table "products" violates foreign key constraint "fk_products_category"
NOTICE:  PASS [6_invalid_order_status]: rejected (23514) - new row for relation "orders" violates check constraint "ck_orders_status"
NOTICE:  PASS [7_invalid_channel]: rejected (23514) - new row for relation "orders" violates check constraint "ck_orders_channel"
NOTICE:  PASS [8_zero_quantity]: rejected (23514) - new row for relation "order_items" violates check constraint "ck_order_items_quantity"
NOTICE:  PASS [9_discount_exceeds_gross]: rejected (23514) - new row for relation "order_items" violates check constraint "ck_order_items_discount_amount"
NOTICE:  PASS [10_net_amount_mismatch]: rejected (23514) - new row for relation "order_items" violates check constraint "ck_order_items_net_amount"
NOTICE:  PASS [11_payment_before_order]: rejected (23514) - payment_date (2026-01-15 02:59:59+00) cannot be earlier than order_date (2026-01-15 03:00:00+00) for order_id ORD000001
NOTICE:  PASS [12_invalid_payment_method]: rejected (23514) - new row for relation "payments" violates check constraint "ck_payments_method"
NOTICE:  PASS [13_nonexistent_order_fk]: rejected (23503) - insert or update on table "payments" violates foreign key constraint "fk_payments_order"
NOTICE:  PASS [14_category_self_parent]: rejected (23514) - new row for relation "categories" violates check constraint "ck_categories_not_self_parent"
NOTICE:  PASS [15_nonexistent_parent_category_fk]: rejected (23503) - insert or update on table "categories" violates foreign key constraint "fk_categories_parent"
DO
ROLLBACK
    table_name    | row_count 
------------------+-----------
 core.categories  |         0
 core.customers   |         0
 core.order_items |         0
 core.orders      |         0
 core.payments    |         0
 core.products    |         0
(6 rows)
```

### 4.2. Kiểm chứng trực tiếp một `INSERT` vi phạm constraint ngoài transaction
```bash
docker exec ecommerce-postgres psql -U de_user -d ecommerce -c "INSERT INTO core.customers (customer_id, full_name, email) VALUES ('CUS999999', 'Invalid User', 'invalid-email');"
```

Kết quả thực tế (exit code `1`):
```text
ERROR:  new row for relation "customers" violates check constraint "ck_customers_email_format"
DETAIL:  Failing row contains (CUS999999, Invalid User, invalid-email, null, standard, null, Vietnam, active, 2026-12-07 01:42:54.362856+00, oltp, 2026-12-07 01:42:54.362856+00, 2026-12-07 01:42:54.362856+00, 2026-12-07 01:42:54.362856+00).
```

---

## 5. Hướng dẫn xem ERD trên dbdiagram.io và kết nối DBeaver

### Xem ERD trên dbdiagram.io
1. Truy cập https://dbdiagram.io/d
2. Dán toàn bộ nội dung file `database/ecommerce_oltp.dbml` (hoặc dùng **Import -> Import from DBML**) để hiển thị sơ đồ 6 bảng và 6 quan hệ FK của schema `core`.

### Kết nối DBeaver với PostgreSQL (theo `.env.example`)
- **Host:** `localhost`
- **Port:** `5432`
- **Database:** `ecommerce`
- **Username:** `de_user`
- **Password:** `de_password`
- Mở file `sql/student/01_create_oltp.sql` hoặc `sql/student/01_verify_oltp.sql` trong SQL Editor của DBeaver để kiểm tra trực quan.
