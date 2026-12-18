# Lab 4 Verification Evidence — Thiết kế Sales Data Mart

## 1. Thiết kế Business Process, Grain & Star Schema

- **Business Process**: Giao dịch bán hàng theo từng dòng sản phẩm trong đơn hàng E-commerce (`Order Line Sales`).
- **Grain**: `1 dòng trong mart.fact_sales = 1 order_item_id` (`core.order_items`).
  - Bảo toàn đầy đủ chi tiết sản phẩm, số lượng, giá bán, chiết khấu, giá vốn và lợi nhuận gộp.
  - Lưu degenerate dimension `order_id` để tính `Total Orders` và `AOV` qua `COUNT(DISTINCT order_id)`.
  - Lưu toàn bộ 5 trạng thái đơn hàng thông qua `dim_order_status` (kèm cờ `is_revenue_recognized = TRUE` cho `completed`).
  - Các đơn hàng chưa có bản ghi trong `core.payments` (483 đơn) được ánh xạ về thành viên `unknown` trong `dim_payment_method` để tránh mất dữ liệu khi join.
  - Ngày nghiệp vụ (`order_date_key`) chuẩn hóa theo múi giờ `Asia/Ho_Chi_Minh` (`+07:00`), nhất quán với Data Contract và Lab 3.

### Danh sách bảng trong schema `mart`

| Bảng                      | Loại                                       | Natural Key                           | Số dòng sau khi nạp |
| ------------------------- | ------------------------------------------ | ------------------------------------- | ------------------: |
| `mart.dim_date`           | Dimension                                  | `full_date` (`date_key` = `YYYYMMDD`) |                 365 |
| `mart.dim_customer`       | Dimension                                  | `customer_id`                         |               1,000 |
| `mart.dim_product`        | Dimension (denormalized category + parent) | `product_id`                          |                 500 |
| `mart.dim_payment_method` | Dimension (gồm `unknown`)                  | `payment_method_code`                 |                   5 |
| `mart.dim_order_status`   | Dimension                                  | `order_status_code`                   |                   5 |
| `mart.fact_sales`         | Fact                                       | `order_item_id`                       |              12,717 |

## 2. Lệnh thực thi & Kiểm chứng Idempotency

```bash
docker exec -i ecommerce-postgres psql -U de_user -d ecommerce -v ON_ERROR_STOP=1 < sql/student/04_data_mart.sql
```

- **Lần chạy 1 (khởi tạo + nạp dữ liệu)**: **Exit code 0** (tạo schema `mart`, 5 bảng dim, 1 bảng fact, 9 indexes, nạp dữ liệu, chạy 5 KPI và 5 query đối soát).
- **Lần chạy 2 (kiểm chứng idempotency)**: **Exit code 0**, không phát sinh duplicate (`ON CONFLICT ... DO UPDATE`), toàn bộ số dòng của 6 bảng giữ nguyên 100% (`365 / 1000 / 500 / 5 / 5 / 12717`) và toàn bộ đối soát đều `PASS`.

## 3. Tóm tắt kết quả KPI từ Data Mart (Completed Orders)

### KPI 1 — Tổng quan kinh doanh

| Chỉ số                   |                   Giá trị |
| ------------------------ | ------------------------: |
| Total Completed Orders   |                     3,880 |
| Active Customers         | 973 (khớp 100% với Lab 3) |
| Total Units Sold         |                    13,029 |
| Gross Revenue (VND)      |         51,097,720,000.00 |
| Total Discount (VND)     |          3,019,776,000.00 |
| Total Net Revenue (VND)  |         48,077,944,000.00 |
| Total COGS (VND)         |         36,113,501,000.00 |
| Total Gross Profit (VND) |         11,964,443,000.00 |
| Gross Margin (%)         |                    24.89% |
| AOV (VND)                |             12,391,222.68 |

### KPI 2 — Doanh thu & Lợi nhuận gộp theo Tháng

```text
 order_month | completed_orders | active_customers | total_units_sold |  net_revenue  | gross_profit  | gross_margin_pct |     aov
-------------+------------------+------------------+------------------+---------------+---------------+------------------+-------------
 2026-01-01  |              654 |              479 |             2240 | 8231711000.00 | 2072838000.00 |            25.18 | 12586714.07
 2026-02-01  |              590 |              439 |             1911 | 7058655000.00 | 1777022000.00 |            25.18 | 11963822.03
 2026-03-01  |              712 |              497 |             2406 | 8998721500.00 | 2241685500.00 |            24.91 | 12638653.79
 2026-04-01  |              623 |              464 |             2127 | 7801828500.00 | 1882730500.00 |            24.13 | 12522999.20
 2026-05-01  |              675 |              469 |             2263 | 8230727000.00 | 2072699000.00 |            25.18 | 12193669.63
 2026-06-01  |              626 |              466 |             2082 | 7756301000.00 | 1917468000.00 |            24.72 | 12390257.19
(6 rows)
```

### KPI 5 — Hiệu quả theo Phân khúc khách hàng

```text
 customer_segment | active_customers | completed_orders |  net_revenue   |     aov     | revenue_per_customer
------------------+------------------+------------------+----------------+-------------+----------------------
 Standard         |              549 |             2255 | 28241059000.00 | 12523751.22 |          51440908.93
 Silver           |              233 |              899 | 10975640000.00 | 12208720.80 |          47105751.07
 Gold             |              147 |              571 |  6854916500.00 | 12005107.71 |          46632085.03
 Platinum         |               44 |              155 |  2006328500.00 | 12944054.84 |          45598375.00
(4 rows)
```

## 4. Kết quả 5 Query Đối soát OLTP (`core`) ↔ Data Mart (`mart`)

| #   | Tên kiểm tra                    | Phạm vi đối soát                                                                             | Sai lệch (`diff`) | Trạng thái |
| --- | ------------------------------- | -------------------------------------------------------------------------------------------- | ----------------: | :--------: |
| 1   | `RECON_1_ROW_AND_ENTITY_COUNTS` | 12,717 items, 5,000 orders, 994 customers, 500 products                                      |                 0 |  **PASS**  |
| 2   | `RECON_2_TOTAL_FINANCIALS`      | Quantity, Gross, Discount, Net (`61,706,432,000.00`), COGS, Gross Profit                     |              0.00 |  **PASS**  |
| 3   | `RECON_3_COMPLETED_REVENUE`     | `core.orders.order_total` vs `mart.fact_sales.net_revenue` (3,880 đơn = `48,077,944,000.00`) |              0.00 |  **PASS**  |
| 4   | `RECON_4_BY_ORDER_STATUS`       | 5 trạng thái (`cancelled`, `completed`, `confirmed`, `pending`, `shipped`)                   |   0.00 (5/5 dòng) |  **PASS**  |
| 5   | `RECON_5_BY_MONTH_AND_PAYMENT`  | 6 tháng × 5 phương thức thanh toán (gồm `unknown`) = 30 tổ hợp                               | 0.00 (30/30 dòng) |  **PASS**  |

### Bằng chứng chi tiết RECON 1–4

```text
          check_name           | oltp_item_rows | mart_item_rows | diff_item_rows | oltp_orders | mart_orders | diff_orders | oltp_customers | mart_customers | oltp_products | mart_products | status
-------------------------------+----------------+----------------+----------------+-------------+-------------+-------------+----------------+----------------+---------------+---------------+--------
 RECON_1_ROW_AND_ENTITY_COUNTS |          12717 |          12717 |              0 |        5000 |        5000 |           0 |            994 |            994 |           500 |           500 | PASS

        check_name        | diff_qty | diff_gross_amount | diff_discount_amount | diff_net_revenue | diff_cogs_amount | diff_gross_profit | oltp_net_revenue | mart_net_revenue | status
--------------------------+----------+-------------------+----------------------+------------------+------------------+-------------------+------------------+------------------+--------
 RECON_2_TOTAL_FINANCIALS |        0 |              0.00 |                 0.00 |             0.00 |             0.00 |              0.00 |   61706432000.00 |   61706432000.00 | PASS

        check_name         | oltp_completed_orders | mart_completed_orders | diff_orders | oltp_order_total_sum | mart_net_revenue_sum | diff_revenue | status
---------------------------+-----------------------+-----------------------+-------------+----------------------+----------------------+--------------+--------
 RECON_3_COMPLETED_REVENUE |                  3880 |                  3880 |           0 |       48077944000.00 |       48077944000.00 |         0.00 | PASS

       check_name        | order_status | oltp_orders | mart_orders | oltp_items | mart_items |  oltp_revenue  |  mart_revenue  | diff_revenue | status
-------------------------+--------------+-------------+-------------+------------+------------+----------------+----------------+--------------+--------
 RECON_4_BY_ORDER_STATUS | cancelled    |         246 |         246 |        608 |        608 |  2986191500.00 |  2986191500.00 |         0.00 | PASS
 RECON_4_BY_ORDER_STATUS | completed    |        3880 |        3880 |       9933 |       9933 | 48077944000.00 | 48077944000.00 |         0.00 | PASS
 RECON_4_BY_ORDER_STATUS | confirmed    |         266 |         266 |        663 |        663 |  3129764500.00 |  3129764500.00 |         0.00 | PASS
 RECON_4_BY_ORDER_STATUS | pending      |         147 |         147 |        359 |        359 |  1835276500.00 |  1835276500.00 |         0.00 | PASS
 RECON_4_BY_ORDER_STATUS | shipped      |         461 |         461 |       1154 |       1154 |  5677255500.00 |  5677255500.00 |         0.00 | PASS
```
