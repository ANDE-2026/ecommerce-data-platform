# Lab 2 — Bằng chứng kiểm tra và đối soát kết quả

## 1. Danh sách deliverables đã cập nhật & hoàn thiện

- Cập nhật hướng dẫn & tài liệu Lab 2: [`HUONG_DAN_GIAO_LAB.md`](../HUONG_DAN_GIAO_LAB.md), [`labs/session_02.md`](./session_02.md)
- Seed data (6 file CSV): [`data/seed/`](../data/seed/)
- Script khởi tạo & nạp dữ liệu: [`scripts/bootstrap.sh`](../scripts/bootstrap.sh)
- Đồng bộ DDL schema `core` tương thích với seed data Lab 2: [`sql/student/01_create_oltp.sql`](../sql/student/01_create_oltp.sql)
- Giải 10 business questions & đối soát: [`sql/student/02_exercises_basic.sql`](../sql/student/02_exercises_basic.sql)
- Tài liệu bằng chứng chạy và đối soát: [`labs/lab2_verification_evidence.md`](./lab2_verification_evidence.md)

---

## 2. Bước 1: Bootstrap PostgreSQL & nạp seed data

### Lệnh chạy
```bash
bash scripts/bootstrap.sh
```

### Kết quả thực tế
```text
[1/4] Starting PostgreSQL...
 ✔ Container ecommerce-postgres Started
[2/4] Resetting CORE/MART...
[3/4] Creating OLTP from YOUR student SQL...
CREATE SCHEMA
CREATE TABLE (x6)
CREATE INDEX (x9)
[4/4] Loading seed data...
COPY 20
COPY 1000
COPY 500
COPY 5000
COPY 12717
COPY 4517
STUDENT CORE READY. If this fails, fix sql/student/01_create_oltp.sql first.
```

### Kiểm tra số dòng thực tế trong DB
```text
    table_name    | row_count
------------------+-----------
 core.categories  |        20
 core.customers   |      1000
 core.order_items |     12717
 core.orders      |      5000
 core.payments    |      4517
 core.products    |       500
(6 rows)
```

---

## 3. Bước 2–4: Kết quả thực thi 10 Business Questions (`sql/student/02_exercises_basic.sql`)

### Lệnh chạy
```bash
source .env
docker exec -i ecommerce-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 < sql/student/02_exercises_basic.sql
```

Exit code: `0` (không có lỗi blocking).

### TODO 1: Tổng số khách hàng `active` theo `city`
```text
       city       | active_customers
------------------+------------------
 Vinh             |              109
 Bac Ninh         |              107
 Ho Chi Minh City |              106
 Hai Phong        |               96
 Can Tho          |               94
 Quang Ninh       |               92
 Da Nang          |               91
 Hue              |               91
 Nha Trang        |               88
 Hanoi            |               82
(10 rows)
```
> Tổng: `956` khách hàng `active` (cộng `44` khách hàng `inactive` = `1,000` tổng số khách hàng; `0` khách hàng có `city` NULL/rỗng).

### TODO 2: Top 10 sản phẩm có `unit_price` cao nhất
```text
 product_id |    product_name     | category_name | unit_price | cost_price |    status
------------+---------------------+---------------+------------+------------+--------------
 PRD000073  | Product 073 With    | Kitchen       | 7990000.00 | 6514000.00 | active
 PRD000268  | Product 268 Stuff   | Accessories   | 7970000.00 | 4616000.00 | active
 PRD000412  | Product 412 Yeah    | Furniture     | 7960000.00 | 4604000.00 | active
 PRD000297  | Product 297 Cell    | Skincare      | 7950000.00 | 6644000.00 | active
 PRD000300  | Product 300 Term    | Sportswear    | 7920000.00 | 5797000.00 | active
 PRD000072  | Product 072 Thank   | Personal Care | 7900000.00 | 4444000.00 | discontinued
 PRD000338  | Product 338 Tonight | Accessories   | 7870000.00 | 5301000.00 | discontinued
 PRD000361  | Product 361 Think   | Accessories   | 7860000.00 | 4658000.00 | active
 PRD000173  | Product 173 Trade   | Skincare      | 7850000.00 | 5720000.00 | active
 PRD000241  | Product 241 Hear    | Lifestyle     | 7850000.00 | 5977000.00 | active
(10 rows)
```

### TODO 3: Số đơn theo ngày (`Asia/Ho_Chi_Minh`) và `status` (mẫu các ngày mới nhất)
```text
 order_day  |  status   | order_count
------------+-----------+-------------
 2026-06-29 | completed |          20
 2026-06-29 | confirmed |           2
 2026-06-29 | shipped   |           1
 2026-06-28 | cancelled |           1
 2026-06-28 | completed |          24
 2026-06-28 | pending   |           2
 2026-06-28 | shipped   |           3
 ...
```
> Phạm vi dữ liệu: từ `2026-01-01` đến `2026-06-29`, tổng `5,000` đơn (`completed`: 3,880; `shipped`: 461; `confirmed`: 266; `cancelled`: 246; `pending`: 147).

### TODO 4: Revenue / AOV của `completed` orders theo tháng
```text
 order_month | completed_orders |    revenue    |     aov
-------------+------------------+---------------+-------------
 2026-01-01  |              654 | 8231711000.00 | 12586714.07
 2026-02-01  |              590 | 7058655000.00 | 11963822.03
 2026-03-01  |              712 | 8998721500.00 | 12638653.79
 2026-04-01  |              623 | 7801828500.00 | 12522999.20
 2026-05-01  |              675 | 8230727000.00 | 12193669.63
 2026-06-01  |              626 | 7756301000.00 | 12390257.19
(6 rows)
```

### TODO 5: Revenue theo `category` (`completed` orders)
```text
 category_id | category_name | completed_orders | total_quantity |    revenue
-------------+---------------+------------------+----------------+---------------
 CAT012      | Skincare      |              824 |           1217 | 4776238500.00
 CAT009      | Kitchen       |              813 |           1163 | 4192039000.00
 CAT006      | Phones        |              675 |            967 | 3818082500.00
 CAT015      | Fitness       |              587 |            819 | 3648597000.00
 CAT014      | Personal Care |              604 |            818 | 3518033500.00
 CAT011      | Home Decor    |              680 |            978 | 3289578000.00
 CAT018      | Technology    |              667 |            962 | 3020981000.00
 CAT013      | Makeup        |              672 |            946 | 3013922500.00
 CAT016      | Outdoor       |              630 |            879 | 2873363500.00
 CAT017      | Sportswear    |              501 |            685 | 2816603500.00
 CAT007      | Computers     |              625 |            871 | 2810318000.00
 CAT008      | Accessories   |              558 |            771 | 2809430000.00
 CAT010      | Furniture     |              525 |            727 | 2726178000.00
 CAT019      | Business      |              485 |            660 | 2460435500.00
 CAT020      | Lifestyle     |              426 |            566 | 2304143500.00
(15 rows)
```
> Lưu ý: 5 danh mục cha (`CAT001`–`CAT005`) không gắn trực tiếp sản phẩm; tất cả 500 sản phẩm thuộc 15 danh mục con (`CAT006`–`CAT020`).

### TODO 6: Top 10 customers theo revenue (`completed` orders)
```text
 customer_id |    full_name    |       city       | customer_segment | completed_orders |   revenue    |     aov
-------------+-----------------+------------------+------------------+------------------+--------------+-------------
 CUS000736   | Gordon Rogers   | Nha Trang        | Standard         |               10 | 173654000.00 | 17365400.00
 CUS000475   | Carla Lee       | Hue              | Standard         |                8 | 164104000.00 | 20513000.00
 CUS000271   | Cindy Blair     | Nha Trang        | Standard         |                9 | 150793500.00 | 16754833.33
 CUS000568   | Reginald Austin | Can Tho          | Silver           |                8 | 150558500.00 | 18819812.50
 CUS000646   | Ashley Small    | Vinh             | Standard         |                9 | 150469500.00 | 16718833.33
 CUS000304   | Roberto Moon    | Ho Chi Minh City | Standard         |               10 | 150294000.00 | 15029400.00
 CUS000575   | Jessica Marquez | Nha Trang        | Gold             |               11 | 148920000.00 | 13538181.82
 CUS000094   | David Marquez   | Vinh             | Standard         |                8 | 148882000.00 | 18610250.00
 CUS000838   | Nicole Clark    | Hanoi            | Standard         |                7 | 143993000.00 | 20570428.57
 CUS000920   | Linda Ward      | Ho Chi Minh City | Gold             |                6 | 143088000.00 | 23848000.00
(10 rows)
```

### TODO 7: Top 10 products theo quantity (`completed` orders)
```text
 product_id |      product_name      | category_name | total_quantity | completed_orders |   revenue
------------+------------------------+---------------+----------------+------------------+--------------
 PRD000289  | Product 289 Bag        | Kitchen       |             55 |               38 | 199996500.00
 PRD000375  | Product 375 Commercial | Skincare      |             45 |               30 | 208005000.00
 PRD000185  | Product 185 Left       | Makeup        |             45 |               34 |  30996000.00
 PRD000309  | Product 309 Ability    | Home Decor    |             43 |               26 | 297192000.00
 PRD000360  | Product 360 Eight      | Computers     |             43 |               31 | 160792000.00
 PRD000251  | Product 251 True       | Skincare      |             43 |               30 |  30954000.00
 PRD000018  | Product 018 Few        | Technology    |             42 |               28 |  62465000.00
 PRD000428  | Product 428 Week       | Outdoor       |             41 |               29 | 219912000.00
 PRD000297  | Product 297 Cell       | Skincare      |             40 |               30 | 302895000.00
 PRD000226  | Product 226 Life       | Sportswear    |             40 |               30 | 194427000.00
(10 rows)
```

### TODO 8: Payment success rate
```text
 total_payments | success_payments | failed_payments | pending_payments | refunded_payments | success_rate_pct
----------------+------------------+-----------------+------------------+-------------------+------------------
           4517 |             4055 |             276 |              141 |                45 |            89.77
(1 row)
```
Chi tiết theo `payment_method`:
```text
 payment_method | total_payments | success_payments | success_rate_pct
----------------+----------------+------------------+------------------
 card           |           1127 |             1027 |            91.13
 bank_transfer  |           1127 |             1013 |            89.88
 cash           |           1114 |              999 |            89.68
 e_wallet       |           1149 |             1016 |            88.42
(4 rows)
```

### TODO 9: Revenue theo `channel` (`completed` orders)
```text
  channel   | completed_orders |    revenue     |     aov     | revenue_share_pct
------------+------------------+----------------+-------------+-------------------
 mobile_app |             1740 | 21663594500.00 | 12450341.67 |             45.06
 web        |             1740 | 21452921000.00 | 12329264.94 |             44.62
 social     |              400 |  4961428500.00 | 12403571.25 |             10.32
(3 rows)
```

---

## 4. Bước 5: Đối soát kết quả (TODO 10 & Cross-check)

### 4.1. Đối soát `SUM(order_total)` vs tổng `item_net_amount` (`quantity * unit_price - discount_amount`)
```text
 total_orders | sum_order_total | sum_item_net_amount | diff_amount | mismatched_orders
--------------+-----------------+---------------------+-------------+-------------------
         5000 |  61706432000.00 |      61706432000.00 |        0.00 |                 0
(1 row)
```

### 4.2. Đối soát chéo Completed Revenue giữa Orders và Order Items
```text
 completed_orders_revenue | completed_items_revenue | diff_amount
--------------------------+-------------------------+-------------
           48077944000.00 |          48077944000.00 |        0.00
(1 row)
```

### 4.3. Bảng tổng hợp đối soát chéo giữa các truy vấn

| Hạng mục đối soát | Giá trị đo được | Trạng thái |
|---|---|---|
| Tổng `active_customers` theo `city` (TODO 1) vs bảng `core.customers` (`status = 'active'`) | `956` = `956` | Khớp 100% |
| Tổng `completed_orders` theo tháng (TODO 4) vs theo kênh (TODO 9) vs bảng `core.orders` | `3,880` = `3,880` = `3,880` | Khớp 100% |
| Tổng `completed` revenue theo tháng (TODO 4) vs theo category (TODO 5) vs theo channel (TODO 9) | `48,077,944,000.00` VND | Khớp 100% |
| Tổng `SUM(order_total)` toàn bộ 5,000 đơn vs `SUM(quantity * unit_price - discount_amount)` (TODO 10) | `61,706,432,000.00` VND (`diff = 0.00`, `0` đơn lệch) | Khớp 100% |
| Tổng số giao dịch `payments` theo trạng thái vs theo `payment_method` (TODO 8) | `4,517` = `4,517` | Khớp 100% |
