# Lab 5 Verification Evidence — Python cơ bản cho Data Pipeline

## 1. Phạm vi triển khai

Đã copy skeleton từ `starter/src/` sang `src/` và hoàn thiện các module cốt lõi của Buổi 5 (giữ nguyên `starter/src/` và không sửa file nguồn trong `data/incremental/`):

| Module | Nội dung hoàn thiện |
| --- | --- |
| `src/extract_files.py` | Đọc CSV (`dtype=str` để giữ nguyên số `0` đầu của `phone`) & JSON (`read_dataset`), đọc đủ 5 dataset (`load_incremental_batch`), tính profile (`rows`, `columns`, `missing`, `duplicate_rows`, `dtypes`), và xuất báo cáo `reports/day_2026-07-01_profile.json`. |
| `src/transform.py` | Hàm `normalize(df)` tạo bản sao mới (`df.copy(deep=True)`), chuẩn hóa tên cột, cắt khoảng trắng/collapse spaces, lowercase `email`, chuẩn hóa enum (`status`, `payment_status`, `payment_method`, `channel`, `source_system`, `customer_segment`), ép kiểu numeric (`float64` / `Int64`) và datetime về `Asia/Ho_Chi_Minh` (`+07:00`). |
| `src/config.py` | Đọc cấu hình từ `.env` qua `python-dotenv`, loại bỏ secret hard-code (`de_password`, `training-key`), bổ sung `validate_required()` và `safe_summary()` để mask secret khi ghi log. |
| `src/logger.py` | Cấu hình đồng thời `FileHandler` (ghi vào `logs/pipeline.log`) và `StreamHandler` (console) với định dạng `timestamp \| level \| name \| message`, tránh trùng handler. |

## 2. Kết quả chạy Profiling & Normalize trên `data/incremental/day_2026-07-01`

Lệnh thực thi:

```bash
.venv/bin/python -m src.extract_files
```

| Dataset | File nguồn | Rows | Columns | Missing (Raw / Norm) | Duplicates (Raw / Norm) | Các cột được ép kiểu sau `normalize()` |
| --- | --- | ---: | ---: | :---: | :---: | --- |
| `customers` | `customers_daily.csv` | 100 | 10 | 0 / 0 | 0 / 0 | `created_at`, `updated_at` (`datetime64[ns, Asia/Ho_Chi_Minh]`) |
| `products` | `products_daily.csv` | 50 | 9 | 0 / 0 | 0 / 0 | `unit_price`, `cost_price` (`float64`); `created_at`, `updated_at` (`+07:00`) |
| `orders` | `orders_daily.csv` | 600 | 10 | 0 / 0 | 0 / 0 | `order_total` (`float64`); `order_date`, `created_at`, `updated_at` (`+07:00`) |
| `order_items` | `order_items_daily.csv` | 1,533 | 9 | 0 / 0 | 0 / 0 | `quantity` (`Int64`); `unit_price`, `discount_amount` (`float64`); `created_at`, `updated_at` (`+07:00`) |
| `payments` | `payments_daily.json` | 536 | 9 | 0 / 0 | 0 / 0 | `amount` (`float64`); `payment_date`, `created_at`, `updated_at` (`+07:00`) |

- File báo cáo chi tiết: `reports/day_2026-07-01_profile.json`
- File log chạy thực tế: `logs/pipeline.log`

## 3. Mẫu log kiểm chứng (`logs/pipeline.log`)

```text
2026-12-21 14:06:35 | INFO     | pipeline | Starting Session 5 ingestion & profiling for data/incremental/day_2026-07-01
2026-12-21 14:06:35 | INFO     | pipeline | Loaded config: {"root": "...", "database_url": "postgresql+psycopg://de_user:***@localhost:5432/ecommerce", "api_url": "http://localhost:8000", "api_key": "***", ...}
2026-12-21 14:06:35 | INFO     | pipeline | Read customers_daily.csv: 100 rows, 10 columns
2026-12-21 14:06:35 | INFO     | pipeline | Read products_daily.csv: 50 rows, 9 columns
2026-12-21 14:06:35 | INFO     | pipeline | Read orders_daily.csv: 600 rows, 10 columns
2026-12-21 14:06:35 | INFO     | pipeline | Read order_items_daily.csv: 1533 rows, 9 columns
2026-12-21 14:06:35 | INFO     | pipeline | Read payments_daily.json: 536 rows, 9 columns
2026-12-21 14:06:35 | INFO     | pipeline | Dataset 'customers' profiled & normalized: rows=100, cols=10, missing_raw=0, missing_norm=0, dup_raw=0, dup_norm=0
2026-12-21 14:06:35 | INFO     | pipeline | Dataset 'products' profiled & normalized: rows=50, cols=9, missing_raw=0, missing_norm=0, dup_raw=0, dup_norm=0
2026-12-21 14:06:35 | INFO     | pipeline | Dataset 'orders' profiled & normalized: rows=600, cols=10, missing_raw=0, missing_norm=0, dup_raw=0, dup_norm=0
2026-12-21 14:06:35 | INFO     | pipeline | Dataset 'order_items' profiled & normalized: rows=1533, cols=9, missing_raw=0, missing_norm=0, dup_raw=0, dup_norm=0
2026-12-21 14:06:35 | INFO     | pipeline | Dataset 'payments' profiled & normalized: rows=536, cols=9, missing_raw=0, missing_norm=0, dup_raw=0, dup_norm=0
2026-12-21 14:06:35 | INFO     | pipeline | Saved profiling report to .../reports/day_2026-07-01_profile.json
```

## 4. Kiểm chứng Checkpoint & Automated Tests

Lệnh chạy kiểm thử:

```bash
.venv/bin/python -m pytest -v tests/test_session_05.py
```

| Checkpoint | Trạng thái | Bằng chứng |
| --- | :--------: | --- |
| Đọc được 5 dataset (`customers`, `products`, `orders`, `order_items`, `payments`) | **PASS** | `test_read_all_five_incremental_datasets` + `logs/pipeline.log` |
| Profile row counts đúng với batch sạch (`100 / 50 / 600 / 1533 / 536`, 0 missing, 0 dup) | **PASS** | `reports/day_2026-07-01_profile.json` |
| `normalize()` không sửa input DataFrame và không sửa file RAW/source | **PASS** | `test_normalize_transforms_fields_without_mutating_input`, `test_normalize_does_not_modify_source_files` (SHA-256 unchanged), `git diff data/incremental` rỗng |
| Config đọc `.env`, không hard-code secret | **PASS** | `test_config_reads_env_and_no_hardcoded_secrets` |
| Log có timestamp, level và message, ghi vào `logs/` | **PASS** | `test_logger_writes_timestamp_level_and_message` + `logs/pipeline.log` |
