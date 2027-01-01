# Lab 8 Verification Evidence — Daily Pipeline End-to-End

## 1. Kiến trúc & module

`FILE/API -> RAW -> NORMALIZE -> VALIDATE -> REJECT/VALID -> UPSERT CORE -> DQ REPORT -> CHECKPOINT -> REFRESH MART`

| Module | Nội dung |
| --- | --- |
| `src/pipeline.py` | `run(input_dir, source, refresh, ...)` + CLI. Xử lý theo dependency order `customers -> products -> orders -> order_items -> payments`. `file`: tất cả từ file; `api`: tất cả từ API; `both`: customers/products từ file, orders/order_items/payments từ API. API lưu RAW JSON trước normalize, dùng `updated_after` từ watermark (`--full-refresh` để bỏ qua). API trả 0 dòng vẫn qua schema check (DataFrame rỗng có đủ cột). Checkpoint chỉ ghi sau khi mọi dataset thành công; verify không có duplicate PK. Secret chỉ lấy từ `.env` qua `SETTINGS`. |
| `src/refresh_mart.py` | Chạy lại PHẦN 2–3 của `sql/student/04_data_mart.sql` (DDL + load idempotent) trong 1 transaction; đo KPI trước/sau; đối soát CORE↔MART (RECON 1–3), fail nếu lệch. |
| `src/quality_report.py` | Thêm cột `source`, ghi thêm `reports/data_quality_report.csv` (alias mới nhất). Tương thích ngược Buổi 7. |
| `src/checkpoint.py` | Thêm `pipeline_name`, giữ `raw_artifact` cũ, lưu `source/valid_rows/rejected_rows`. |
| `scripts/run_daily.sh` | Kích hoạt `.venv`, mặc định chạy `--source both --refresh-mart`; có thể truyền tham số khác. |

## 2. Kết quả chạy thực tế

| Run | Lệnh | Kết quả |
| --- | --- | --- |
| 1 | `--source file --run-id session08_file_run1` | 2.819 dòng đều valid, 0 reject, 0 insert (đã có từ Buổi 6) |
| 2 | `--source both --full-refresh --refresh-mart --run-id session08_both_run1` | RAW API trong `data/raw/session08_both_run1/`, Mart refresh, RECON 1–3 PASS |
| 3 | như Run 2, `--run-id session08_both_run2` | **Rerun-safe**: `inserted=0`, KPI trước = sau, `duplicate_pks=0`, RECON PASS |
| 4 | `--source file --input-dir data/dirty/day_2026-07-02 --no-checkpoint` | 480 = 458 valid + 22 reject; reject CSV tại `data/reject/session08_dirty_check/` kèm `error_code`; không crash |
| 5 | `./scripts/run_daily.sh` | API với `updated_after` = watermark → 0 dòng mới, RAW snapshot vẫn lưu, Mart refresh, RECON PASS |

### KPI Data Mart trước / sau (Run 2, Completed Orders)

| KPI | Trước | Sau |
| --- | ---: | ---: |
| Completed orders | 3.880 | 4.241 |
| Active customers | 973 | 998 |
| Units sold | 13.029 | 14.180 |
| Net revenue | 48.077.944.000 | 52.445.273.000 |
| Gross profit | 11.964.443.000 | 13.107.597.000 |
| Gross margin % | 24,89 | 24,99 |
| AOV | 12.391.222,68 | 12.366.251,59 |

Mart cũ chỉ phản ánh dữ liệu seed; sau refresh đã bao gồm batch 2026-07-01. Đối soát: `RECON_1_ROW_AND_ENTITY_COUNTS`, `RECON_2_TOTAL_FINANCIALS`, `RECON_3_COMPLETED_REVENUE` đều **PASS**.

## 3. Cron (`scripts/cron_example.txt`)

`0 2 * * * <ROOT>/scripts/run_daily.sh >> <ROOT>/logs/cron.log 2>&1` = phút 0, giờ 2, mọi ngày/tháng/thứ → 02:00 hàng ngày. Cần đường dẫn tuyệt đối vì cron không có working directory/PATH của shell; `>> ... 2>&1` ghi cả stdout và stderr vào log. Chạy thủ công `run_daily.sh` trước để kiểm chứng rồi mới schedule.

## 4. Gợi ý demo 5–7 phút

1. Kiến trúc & sơ đồ luồng ở trên.
2. Lỗi thật: test `does_not_advance_checkpoint_on_failure` (API 401) và dirty batch 22 dòng bị quarantine; watermark không bị đẩy khi lỗi.
3. Recovery/rerun: Run 3 `inserted=0`, không duplicate PK.
4. KPI change: bảng trước/sau ở mục 2.

## 5. Checkpoint tối thiểu

| Yêu cầu | Trạng thái |
| --- | :---: |
| `logs/pipeline.log`, `reports/data_quality_report.csv`, `metadata/pipeline_state.json` | PASS |
| RAW API snapshot `data/raw/<run_id>/` | PASS |
| Reject files khi chạy dirty batch | PASS |
| Rerun không tạo duplicate PK | PASS |
| Mart refresh + KPI đối soát CORE | PASS |
| `tests/test_session_08.py` | PASS |
