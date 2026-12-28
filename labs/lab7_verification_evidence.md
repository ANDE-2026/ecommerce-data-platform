# Lab 7 Verification Evidence — Data Cleaning & Data Quality

## 1. Phạm vi triển khai

Đã hoàn thiện các module kiểm tra chất lượng dữ liệu, quarantine bản ghi lỗi và tạo báo cáo DQ theo đúng yêu cầu của `labs/session_07.md`:

| Module / Artifact | Nội dung triển khai |
| --- | --- |
| `src/validators/schema_validator.py` | Hoàn thiện `validate_schema(name, df)`: kiểm tra dataset hợp lệ, cột trùng lặp và thiếu cột bắt buộc theo `REQUIRED`, ném `ValueError` kèm tên dataset và danh sách cột thiếu. |
| `src/validators/business_validator.py` | Hoàn thiện `split_valid_invalid(name, df)`: kiểm tra toàn bộ row-level rules (email, enum `status`/`channel`/`payment_status`/`payment_method`, tiền không âm, `quantity > 0` nguyên, `0 <= discount_amount <= quantity * unit_price`, required dates & `updated_at >= created_at`) và quarantine bản ghi **duplicate PK mâu thuẫn** (không tự ý chọn 1 trong 2). |
| `src/validators/integrity_validator.py` | Hoàn thiện `split_cross_table_invalid(name, df, reference_ids, order_dates)`, `split_duplicate_pk(name, df)` và `load_reference_context()`: kiểm tra FK (`products -> categories`, `orders -> customers`, `order_items -> orders/products`, `payments -> orders`) và trình tự thời gian `payment_date >= order_date`. |
| `src/quality_report.py` | Hoàn thiện `build_report(stats, run_id, out_dir)`: lưu báo cáo CSV cấp dataset và bắt buộc invariant `Input = Valid + Rejected` (ném `ValueError` nếu vi phạm). |
| `src/run_dq.py` | Entrypoint chạy blind profiling -> schema/business/duplicate PK -> normalize -> cross-table integrity -> xuất `data/reject/<run_id>/` (giữ nguyên RAW, xác minh SHA-256) -> upsert chỉ các dòng hợp lệ vào PostgreSQL -> sinh báo cáo CSV. |
| `reports/day_2026-07-02_profile.json` | Kết quả blind profiling trên batch `data/dirty/day_2026-07-02/`. |
| `data/reject/session07_day_2026-07-02/` | 5 file reject CSV (`customers`, `products`, `orders`, `order_items`, `payments`) kèm cột `error_code` và `error_detail` đọc được. |
| `reports/dq_report_session07_day_2026-07-02.csv` | Báo cáo DQ cấp dataset thỏa invariant `Input = Valid + Rejected` (`480 = 458 + 22`). |

## 2. Kết quả Blind Profiling & Phát hiện lỗi trên `data/dirty/day_2026-07-02/`

Lệnh chạy:

```bash
.venv/bin/python -m src.run_dq --input-dir data/dirty/day_2026-07-02 --run-id session07_day_2026-07-02
```

### Tổng hợp cấp dataset (`reports/dq_report_session07_day_2026-07-02.csv`)

| Dataset | Input | Valid | Rejected | Reject Rate | Invariant `Input = Valid + Rejected` | Chi tiết `error_code` |
| --- | ---: | ---: | ---: | ---: | :---: | --- |
| `customers` | 40 | 35 | 5 | 12.50% | **PASS** | `DUPLICATE_PK:2; INVALID_EMAIL:1; INVALID_STATUS:1; MISSING_FULL_NAME:1` |
| `products` | 30 | 26 | 4 | 13.33% | **PASS** | `DUPLICATE_PK:2; INVALID_CATEGORY_FK:1; NEGATIVE_PRICE:1` |
| `orders` | 100 | 95 | 5 | 5.00% | **PASS** | `DUPLICATE_PK:2; INVALID_CUSTOMER_FK:1; INVALID_ORDER_DATE:1; INVALID_STATUS:1` |
| `order_items` | 220 | 216 | 4 | 1.82% | **PASS** | `INVALID_ORDER_FK:1; INVALID_PRODUCT_FK:1; INVALID_QUANTITY:1; NEGATIVE_DISCOUNT:1` |
| `payments` | 90 | 86 | 4 | 4.44% | **PASS** | `INVALID_ORDER_FK:1; INVALID_PAYMENT_STATUS:1; NEGATIVE_AMOUNT:1; PAYMENT_BEFORE_ORDER:1` |
| **Tổng cộng** | **480** | **458** | **22** | **4.58%** | **PASS** | **22 bản ghi lỗi bị quarantine, 0 crash** |

### Danh sách chi tiết 22 bản ghi bị quarantine

- **`customers` (5 dòng):**
  - `CUS000001`: `INVALID_EMAIL` (`email='not-an-email'`)
  - `CUS000003` (2 dòng mâu thuẫn `Andrea Bernard` vs `Patrick Johnson`): `DUPLICATE_PK` (quarantine cả 2 dòng)
  - `CUS000004`: `MISSING_FULL_NAME` (`full_name` rỗng)
  - `CUS000005`: `INVALID_STATUS` (`status='UNKNOWN'`)
- **`products` (4 dòng):**
  - `PRD000001`: `NEGATIVE_PRICE` (`unit_price=-1000`)
  - `PRD000002`: `INVALID_CATEGORY_FK` (`category_id='CAT999'`)
  - `PRD000004` (2 dòng mâu thuẫn `Product 003 Physical` vs `Product 004 Degree`): `DUPLICATE_PK` (quarantine cả 2 dòng)
- **`orders` (5 dòng):**
  - `ORD005001`: `INVALID_CUSTOMER_FK` (`customer_id='CUS999999'`)
  - `ORD005002`: `INVALID_STATUS` (`status='done'`)
  - `ORD005004` (2 dòng mâu thuẫn `CUS000217` vs `CUS000948`): `DUPLICATE_PK` (quarantine cả 2 dòng)
  - `ORD005005`: `INVALID_ORDER_DATE` (`order_date='bad-date'`)
- **`order_items` (4 dòng):**
  - `ITM00012718`: `INVALID_QUANTITY` (`quantity=0`)
  - `ITM00012719`: `INVALID_PRODUCT_FK` (`product_id='PRD999999'`)
  - `ITM00012720`: `NEGATIVE_DISCOUNT` (`discount_amount=-1`)
  - `ITM00012721`: `INVALID_ORDER_FK` (`order_id='ORD999999'`)
- **`payments` (4 dòng):**
  - `PAY004518`: `INVALID_ORDER_FK` (`order_id='ORD999999'`)
  - `PAY004519`: `INVALID_PAYMENT_STATUS` (`payment_status='paid'`)
  - `PAY004520`: `NEGATIVE_AMOUNT` (`amount=-500`)
  - `PAY004521`: `PAYMENT_BEFORE_ORDER` (`payment_date=2025-01-01T00:00:00+07:00 < ORD005005.order_date=2026-07-01T08:59:00+07:00`)

## 3. Kiểm chứng trạng thái PostgreSQL & RAW Immutability

- Upsert 458 bản ghi hợp lệ vào PostgreSQL `core.*` thành công hoàn toàn (`0` crash, `0` vi phạm constraint):
  - `core.customers`: `1,050` rows (`duplicate_pks = 0`)
  - `core.products`: `520` rows (`duplicate_pks = 0`)
  - `core.orders`: `5,600` rows (`duplicate_pks = 0`)
  - `core.order_items`: `14,250` rows (`duplicate_pks = 0`)
  - `core.payments`: `5,053` rows (`duplicate_pks = 0`)
- SHA-256 của toàn bộ 5 file nguồn trong `data/dirty/day_2026-07-02/` trước và sau khi chạy khớp 100% (`raw_unchanged=True`).

## 4. Kiểm chứng Checkpoint & Automated Tests

```bash
.venv/bin/python -m pytest -q tests/test_validators_public.py
.venv/bin/python -m pytest -v tests/test_session_07.py
```

| Checkpoint tối thiểu | Trạng thái | Bằng chứng |
| --- | :--------: | --- |
| Dirty row không làm pipeline crash toàn batch | **PASS** | `src.run_dq` chạy trọn 480 dòng, quarantine 22 dòng lỗi, upsert thành công 458 dòng sạch vào PostgreSQL |
| Reject có `error_code` đọc được | **PASS** | 5 file tại `data/reject/session07_day_2026-07-02/*_reject.csv` đều có `error_code` và `error_detail` |
| Referential integrity và payment chronology được kiểm tra | **PASS** | Phát hiện đủ `INVALID_CATEGORY_FK`, `INVALID_CUSTOMER_FK`, `INVALID_ORDER_FK`, `INVALID_PRODUCT_FK`, `PAYMENT_BEFORE_ORDER` + unit tests |
| `pytest -q tests/test_validators_public.py` pass | **PASS** | `4 passed` |
| Invariant `Input = Valid + Rejected` & RAW nguyên trạng | **PASS** | `reports/dq_report_session07_day_2026-07-02.csv`, `test_build_report_*`, `raw_unchanged=True` |
