# Lab 3 Verification Evidence — SQL nâng cao cho KPI & Customer Analytics

## 1. Lệnh thực thi

```bash
docker compose up -d postgres
docker exec -i ecommerce-postgres psql -U de_user -d ecommerce -v ON_ERROR_STOP=1 < sql/student/03_exercises_advanced.sql
```

- Trạng thái: **Exit code 0** (không có lỗi blocking).

## 2. Tóm tắt kết quả & Đối soát (Reconciliation)

| TODO   | Nội dung                                                                        | Số dòng trả về | Đối soát                                                                             |
| ------ | ------------------------------------------------------------------------------- | -------------: | ------------------------------------------------------------------------------------ |
| TODO 1 | Refactor business report bằng CTE nhiều bước (Tháng × Category)                 |             90 | 6 tháng (`2026-01` → `2026-06`) × 15 categories = 90 dòng                            |
| TODO 2 | Running revenue theo ngày (`SUM OVER`, `7-day moving avg`)                      |            180 | 180 ngày có đơn `completed`                                                          |
| TODO 3 | `DENSE_RANK` sản phẩm theo doanh thu trong từng category                        |            500 | 500 sản phẩm có đơn `completed`                                                      |
| TODO 4 | Customer Analytics / RFM (`first_purchase`, `recency`, `frequency`, `monetary`) |            973 | Tổng số khách hàng có đơn `completed` = **973**                                      |
| TODO 5 | Cohort analysis (`cohort_month × activity_month`)                               |             21 | Tổng `cohort_size` = 479 + 219 + 158 + 60 + 42 + 15 = **973** (khớp 100% với TODO 4) |

## 3. Mẫu kết quả Cohort Retention (TODO 5 — toàn bộ 21 dòng)

```text
 cohort_month | activity_month | month_index | cohort_size | active_customers | retention_rate_pct
--------------+----------------+-------------+-------------+------------------+--------------------
 2026-01-01   | 2026-01-01     |           0 |         479 |              479 |             100.00
 2026-01-01   | 2026-02-01     |           1 |         479 |              220 |              45.93
 2026-01-01   | 2026-03-01     |           2 |         479 |              240 |              50.10
 2026-01-01   | 2026-04-01     |           3 |         479 |              216 |              45.09
 2026-01-01   | 2026-05-01     |           4 |         479 |              227 |              47.39
 2026-01-01   | 2026-06-01     |           5 |         479 |              228 |              47.60
 2026-02-01   | 2026-02-01     |           0 |         219 |              219 |             100.00
 2026-02-01   | 2026-03-01     |           1 |         219 |               99 |              45.21
 2026-02-01   | 2026-04-01     |           2 |         219 |              105 |              47.95
 2026-02-01   | 2026-05-01     |           3 |         219 |               90 |              41.10
 2026-02-01   | 2026-06-01     |           4 |         219 |              111 |              50.68
 2026-03-01   | 2026-03-01     |           0 |         158 |              158 |             100.00
 2026-03-01   | 2026-04-01     |           1 |         158 |               83 |              52.53
 2026-03-01   | 2026-05-01     |           2 |         158 |               82 |              51.90
 2026-03-01   | 2026-06-01     |           3 |         158 |               70 |              44.30
 2026-04-01   | 2026-04-01     |           0 |          60 |               60 |             100.00
 2026-04-01   | 2026-05-01     |           1 |          60 |               28 |              46.67
 2026-04-01   | 2026-06-01     |           2 |          60 |               26 |              43.33
 2026-05-01   | 2026-05-01     |           0 |          42 |               42 |             100.00
 2026-05-01   | 2026-06-01     |           1 |          42 |               16 |              38.10
 2026-06-01   | 2026-06-01     |           0 |          15 |               15 |             100.00
(21 rows)
```
