# Lab 6 Verification Evidence — Data Ingestion từ REST API

## 1. Phạm vi triển khai

Đã hoàn thiện pipeline ingestion từ Mock REST API (`http://localhost:8000`) vào PostgreSQL (`core.*`) theo đúng yêu cầu của `labs/session_06.md`:

| Module / Artifact | Nội dung triển khai |
| --- | --- |
| `src/api_client.py` | HTTP client dùng `requests` với `X-API-Key` từ `.env`, `timeout`, `raise_for_status()`, bounded retry có exponential backoff cho lỗi tạm thời (`Timeout`, `ConnectionError`, HTTP `429`/`5xx`), tách exception rõ ràng (`ApiAuthError` cho `401`/`403` không retry, `ApiBadRequestError` cho `4xx` không retry, `ApiRequestError` khi hết retry), pagination đến khi `has_next=false`, và lưu RAW JSON trước normalize (`save_raw_pages`). |
| `src/load_postgres.py` | Hoàn thiện `upsert_dataframe(name, df)` dùng `INSERT INTO core.<table> ... ON CONFLICT (<pk>) DO UPDATE SET ... RETURNING (xmax = 0) AS is_inserted` theo chunk trong transaction, tự khử duplicate PK trong cùng batch trước khi upsert, và trả thống kê `inserted` / `updated` chính xác. |
| `src/checkpoint.py` | Quản lý trạng thái watermark `updated_at` theo từng dataset trong `metadata/pipeline_state.json` với atomic write; watermark chỉ tiến lên đơn điệu sau run thành công (`status="success"`). |
| `src/ingest_api.py` | Entrypoint chạy đầy đủ quy trình Session 6 theo thứ tự phụ thuộc FK (`customers -> products -> orders -> order_items -> payments`): preflight `/health` & DB `ping()` -> RAW capture -> `normalize()` -> upsert PostgreSQL -> ghi checkpoint. |
| `data/raw/session06_run1/` | 5 file RAW JSON giữ nguyên payload từng trang trả về từ Mock API trước bước `normalize()`. |
| `metadata/pipeline_state.json` | File checkpoint lưu watermark `updated_at` lớn nhất của 5 dataset sau run thành công. |

## 2. Kết quả khám phá Mock API

- `GET /health` -> `HTTP 200`, `{"status": "ok"}`.
- `GET /orders?page=1&page_size=5` với header sai `X-API-Key: wrong-key` -> `HTTP 401` (`Invalid API key`), `fetch_all_pages()` ném `ApiAuthError(status_code=401)` ngay lập tức và không retry.
- `GET /orders?page=1&page_size=5&updated_after=2026-07-02T00:00:00+07:00` với key hợp lệ -> `HTTP 200`, `total=25`, `has_next=true`.

## 3. Kết quả chạy Ingestion (Run 1) & Kiểm chứng Idempotency (Run 2)

Lệnh chạy Run 1:

```bash
.venv/bin/python -m src.ingest_api --run-id session06_run1 --page-size 100
```

| Dataset | Endpoint | Pages (`page_size=100`) | Records fetched | Row count trước Run 1 | Run 1 (`inserted` / `updated`) | Row count sau Run 1 | Run 2 (`inserted` / `updated`) | Row count sau Run 2 | Watermark `updated_at` |
| --- | --- | ---: | ---: | ---: | :---: | ---: | :---: | ---: | --- |
| `customers` | `/customers` | 1 | 100 | 1,000 | 50 / 50 | 1,050 | 0 / 100 | 1,050 | `2026-07-01T09:59:00+07:00` |
| `products` | `/products` | 1 | 50 | 500 | 20 / 30 | 520 | 0 / 50 | 520 | `2026-07-01T10:40:00+07:00` |
| `orders` | `/orders` | 6 | 600 | 5,000 | 600 / 0 | 5,600 | 0 / 600 | 5,600 | `2026-07-02T01:44:00+07:00` |
| `order_items` | `/order-items` | 16 | 1,533 | 12,717 | 1,533 / 0 | 14,250 | 0 / 1,533 | 14,250 | `2026-07-01T22:59:00+07:00` |
| `payments` | `/payments` | 6 | 536 | 4,517 | 536 / 0 | 5,053 | 0 / 536 | 5,053 | `2026-07-02T03:22:00+07:00` |

### Kiểm chứng không tạo duplicate PK & Watermark incremental

- Kiểm tra `COUNT(*)` vs `COUNT(DISTINCT pk)` trên toàn bộ 5 bảng `core.*`: `duplicate_pks = 0` trên cả 5 bảng (`1050 / 520 / 5600 / 14250 / 5053`).
- Gọi lại API với `updated_after` lấy từ `metadata/pipeline_state.json`: cả 5 endpoint đều trả về `0` bản ghi mới (xác nhận cơ chế watermark hoạt động đúng với tham số `updated_after`).

## 4. Mẫu log kiểm chứng (`logs/pipeline.log`)

```text
2026-12-25 09:44:54 | INFO     | pipeline | Starting Session 6 API ingestion run_id=session06_run1
2026-12-25 09:44:54 | INFO     | pipeline | API health check succeeded: {'status': 'ok'}
2026-12-25 09:44:54 | INFO     | pipeline | Saved RAW API artifact for 'customers': .../data/raw/session06_run1/customers.json (1 pages, 100 records)
2026-12-25 09:44:54 | INFO     | pipeline | Upserted core.customers: input=100, deduped=100, inserted=50, updated=50
2026-12-25 09:44:54 | INFO     | pipeline | Saved RAW API artifact for 'orders': .../data/raw/session06_run1/orders.json (6 pages, 600 records)
2026-12-25 09:44:54 | INFO     | pipeline | Upserted core.orders: input=600, deduped=600, inserted=600, updated=0
2026-12-25 09:44:54 | INFO     | pipeline | Saved RAW API artifact for 'order_items': .../data/raw/session06_run1/order_items.json (16 pages, 1533 records)
2026-12-25 09:44:54 | INFO     | pipeline | Upserted core.order_items: input=1533, deduped=1533, inserted=1533, updated=0
2026-12-25 09:44:55 | INFO     | pipeline | Upserted core.payments: input=536, deduped=536, inserted=536, updated=0
2026-12-25 09:44:55 | INFO     | pipeline | Saved checkpoint state to .../metadata/pipeline_state.json (run_id=session06_run1, status=success)
2026-12-25 09:45:25 | ERROR    | pipeline | API authentication failed for http://localhost:8000/orders (HTTP 401): Invalid API key
2026-12-25 09:45:25 | INFO     | pipeline | Completed Session 6 API ingestion run_id=session06_run2_idempotency | counts_before={'customers': 1050, 'products': 520, 'orders': 5600, 'order_items': 14250, 'payments': 5053} | counts_after={'customers': 1050, 'products': 520, 'orders': 5600, 'order_items': 14250, 'payments': 5053}
```

## 5. Kiểm chứng Checkpoint & Automated Tests

Lệnh chạy kiểm thử:

```bash
.venv/bin/python -m pytest -v tests/test_session_06.py
```

| Checkpoint tối thiểu | Trạng thái | Bằng chứng |
| --- | :--------: | --- |
| API sai key trả lỗi; code xử lý exception rõ ràng | **PASS** | `test_wrong_api_key_raises_auth_error_without_retry`, `test_live_api_wrong_key_and_pagination_counts` (`ApiAuthError`, HTTP 401) |
| Pagination lấy đủ records (`has_next=false`) | **PASS** | `test_pagination_fetches_until_has_next_false_and_saves_raw`, `test_live_api_wrong_key_and_pagination_counts` (`100 / 50 / 600 / 1533 / 536`) |
| Bounded retry + timeout | **PASS** | `test_bounded_retry_recovers_after_transient_503_and_timeout`, `test_bounded_retry_exhaustion_raises_api_request_error` |
| Có RAW JSON artifact lưu trước normalize | **PASS** | `data/raw/session06_run1/{customers,products,orders,order_items,payments}.json` |
| Rerun không tạo duplicate PK trong PostgreSQL | **PASS** | Run 2 `inserted=0` trên 5 bảng, `test_live_upsert_idempotency_and_no_duplicate_pks` |
| Thiết kế watermark `updated_at` trong `metadata/pipeline_state.json` | **PASS** | `metadata/pipeline_state.json`, `test_checkpoint_watermark_is_monotonic_and_only_advances_on_success`, `test_saved_pipeline_state_artifact_structure` |
