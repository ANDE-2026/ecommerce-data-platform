from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from src.api_client import (
    ApiAuthError,
    ApiBadRequestError,
    ApiRequestError,
    DATASET_ORDER,
    check_health,
    fetch_all_pages,
    fetch_all_pages_with_metadata,
    load_raw_records,
    resolve_resource,
)
from src.checkpoint import (
    compute_max_updated_at,
    get_dataset_watermark,
    load_pipeline_state,
    save_pipeline_state,
)
from src.database import engine, ping
from src.load_postgres import (
    get_core_row_counts,
    upsert_dataframe,
    verify_no_duplicate_pks,
)
from src.transform import normalize


def _make_response(status_code: int, payload: dict) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers["Content-Type"] = "application/json"
    return resp


def _api_is_reachable() -> bool:
    try:
        return check_health(timeout=2, max_retries=1).get("status") == "ok"
    except Exception:
        return False


def _db_is_reachable() -> bool:
    try:
        return ping() == 1
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Unit tests (HTTP client, pagination, retry, RAW capture, checkpoint)
# ---------------------------------------------------------------------------


def test_resolve_resource_maps_order_items_alias():
    assert resolve_resource("order_items") == ("order_items", "order-items")
    assert resolve_resource("order-items") == ("order_items", "order-items")
    assert resolve_resource("orders") == ("orders", "orders")
    with pytest.raises(ValueError):
        resolve_resource("unknown_table")


def test_wrong_api_key_raises_auth_error_without_retry():
    session = MagicMock(spec=requests.Session)
    session.get.return_value = _make_response(401, {"detail": "Invalid API key"})

    with pytest.raises(ApiAuthError) as exc_info:
        fetch_all_pages(
            "orders",
            api_url="http://mock.local",
            api_key="wrong-key",
            max_retries=3,
            session=session,
            sleep_fn=lambda _: None,
        )

    assert exc_info.value.status_code == 401
    assert "Invalid API key" in str(exc_info.value)
    assert session.get.call_count == 1


def test_bad_request_400_does_not_retry():
    session = MagicMock(spec=requests.Session)
    session.get.return_value = _make_response(400, {"detail": "updated_after must be ISO 8601"})

    with pytest.raises(ApiBadRequestError) as exc_info:
        fetch_all_pages(
            "orders",
            updated_after="not-a-date",
            api_url="http://mock.local",
            api_key="training-key",
            max_retries=3,
            session=session,
            sleep_fn=lambda _: None,
        )

    assert exc_info.value.status_code == 400
    assert session.get.call_count == 1


def test_bounded_retry_recovers_after_transient_503_and_timeout():
    session = MagicMock(spec=requests.Session)
    session.get.side_effect = [
        requests.Timeout("read timed out"),
        _make_response(503, {"detail": "Service unavailable"}),
        _make_response(
            200,
            {
                "page": 1,
                "page_size": 2,
                "total": 1,
                "has_next": False,
                "data": [{"order_id": "ORD1"}],
            },
        ),
    ]
    sleeps: list[float] = []

    rows = fetch_all_pages(
        "orders",
        page_size=2,
        timeout=5,
        max_retries=3,
        backoff_factor=0.25,
        api_url="http://mock.local",
        api_key="training-key",
        session=session,
        sleep_fn=sleeps.append,
    )

    assert rows == [{"order_id": "ORD1"}]
    assert session.get.call_count == 3
    assert sleeps == [0.25, 0.5]


def test_bounded_retry_exhaustion_raises_api_request_error():
    session = MagicMock(spec=requests.Session)
    session.get.side_effect = [
        _make_response(502, {"detail": "Bad gateway"}),
        _make_response(502, {"detail": "Bad gateway"}),
        _make_response(502, {"detail": "Bad gateway"}),
    ]

    with pytest.raises(ApiRequestError) as exc_info:
        fetch_all_pages(
            "orders",
            max_retries=3,
            api_url="http://mock.local",
            api_key="training-key",
            session=session,
            sleep_fn=lambda _: None,
        )

    assert exc_info.value.status_code == 502
    assert exc_info.value.attempts == 3
    assert session.get.call_count == 3


def test_pagination_fetches_until_has_next_false_and_saves_raw(tmp_path: Path):
    session = MagicMock(spec=requests.Session)
    session.get.side_effect = [
        _make_response(
            200,
            {
                "page": 1,
                "page_size": 2,
                "total": 3,
                "has_next": True,
                "data": [{"order_item_id": "ITM1"}, {"order_item_id": "ITM2"}],
            },
        ),
        _make_response(
            200,
            {
                "page": 2,
                "page_size": 2,
                "total": 3,
                "has_next": False,
                "data": [{"order_item_id": "ITM3"}],
            },
        ),
    ]

    result = fetch_all_pages_with_metadata(
        "order_items",
        page_size=2,
        api_url="http://mock.local",
        api_key="training-key",
        run_id="test_run_001",
        raw_dir=tmp_path,
        session=session,
        sleep_fn=lambda _: None,
    )

    assert result["endpoint"] == "/order-items"
    assert result["pages_fetched"] == 2
    assert len(result["records"]) == 3
    raw_path = result["raw_path"]
    assert raw_path == tmp_path / "test_run_001" / "order_items.json"
    assert raw_path.exists()
    assert load_raw_records(raw_path) == [
        {"order_item_id": "ITM1"},
        {"order_item_id": "ITM2"},
        {"order_item_id": "ITM3"},
    ]


def test_checkpoint_watermark_is_monotonic_and_only_advances_on_success(tmp_path: Path):
    df1 = pd.DataFrame(
        [
            {"order_id": "ORD1", "updated_at": "2026-07-01T10:00:00+07:00"},
            {"order_id": "ORD2", "updated_at": "2026-07-01T15:30:00+07:00"},
        ]
    )
    wm1 = compute_max_updated_at(df1)
    assert wm1 == "2026-07-01T15:30:00+07:00"

    save_pipeline_state(
        run_id="run_1",
        dataset_results={
            "orders": {
                "endpoint": "/orders",
                "pk": "order_id",
                "max_updated_at": wm1,
                "records_fetched": 2,
                "inserted": 2,
                "updated": 0,
            }
        },
        status="success",
        metadata_dir=tmp_path,
    )

    state = load_pipeline_state(tmp_path)
    assert get_dataset_watermark(state, "orders") == "2026-07-01T15:30:00+07:00"

    # Failed run must not advance watermark
    save_pipeline_state(
        run_id="run_2_failed",
        dataset_results={
            "orders": {
                "endpoint": "/orders",
                "pk": "order_id",
                "max_updated_at": "2026-07-02T00:00:00+07:00",
                "records_fetched": 1,
                "inserted": 0,
                "updated": 0,
            }
        },
        status="failed",
        metadata_dir=tmp_path,
    )
    state_after_fail = load_pipeline_state(tmp_path)
    assert get_dataset_watermark(state_after_fail, "orders") == "2026-07-01T15:30:00+07:00"

    # Older watermark on a successful run must not move backward
    save_pipeline_state(
        run_id="run_3_older",
        dataset_results={
            "orders": {
                "endpoint": "/orders",
                "pk": "order_id",
                "max_updated_at": "2026-07-01T12:00:00+07:00",
                "records_fetched": 1,
                "inserted": 0,
                "updated": 1,
            }
        },
        status="success",
        metadata_dir=tmp_path,
    )
    state_after_older = load_pipeline_state(tmp_path)
    assert get_dataset_watermark(state_after_older, "orders") == "2026-07-01T15:30:00+07:00"


# ---------------------------------------------------------------------------
# Integration tests against live Mock API & PostgreSQL
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _api_is_reachable(), reason="Mock API container is not running on localhost:8000")
def test_live_api_wrong_key_and_pagination_counts():
    assert check_health() == {"status": "ok"}

    with pytest.raises(ApiAuthError) as exc_info:
        fetch_all_pages("orders", api_key="invalid-api-key", page_size=5)
    assert exc_info.value.status_code == 401

    expected_counts = {
        "customers": 100,
        "products": 50,
        "orders": 600,
        "order_items": 1533,
        "payments": 536,
    }
    for dataset, expected in expected_counts.items():
        rows = fetch_all_pages(dataset, page_size=100)
        assert len(rows) == expected

    # updated_after filtering
    filtered = fetch_all_pages("orders", updated_after="2026-07-02T00:00:00+07:00", page_size=10)
    assert len(filtered) == 25


@pytest.mark.skipif(not _db_is_reachable(), reason="PostgreSQL container is not running on localhost:5432")
def test_live_upsert_idempotency_and_no_duplicate_pks():
    # Verify persisted RAW artifacts exist from Session 6 run
    raw_dir = Path("data/raw/session06_run1")
    for dataset in DATASET_ORDER:
        assert (raw_dir / f"{dataset}.json").exists()

    # Verify zero duplicate PKs in PostgreSQL
    pk_report = verify_no_duplicate_pks()
    for dataset, info in pk_report.items():
        assert info["duplicate_pks"] == 0, f"Duplicate PKs found in core.{dataset}"

    # Verify upsert idempotency inside a rolled-back transaction (safe and repeatable)
    orders_raw = load_raw_records(raw_dir / "orders.json")
    orders_df = normalize(pd.DataFrame(orders_raw))

    with engine.connect() as conn:
        tx = conn.begin()
        try:
            before = get_core_row_counts(conn=conn)
            stats_1 = upsert_dataframe("orders", orders_df, conn=conn)
            after_1 = get_core_row_counts(conn=conn)
            stats_2 = upsert_dataframe("orders", orders_df, conn=conn)
            after_2 = get_core_row_counts(conn=conn)

            assert stats_1["inserted"] == 0
            assert stats_1["updated"] == 600
            assert stats_2["inserted"] == 0
            assert stats_2["updated"] == 600
            assert before == after_1 == after_2

            # Also verify an in-batch duplicate PK + brand-new synthetic insert + update
            synthetic = pd.DataFrame(
                [
                    {
                        "customer_id": "CUS_TEST_01",
                        "full_name": "Initial Name",
                        "email": "cus_test_01@example.com",
                        "phone": "0900000001",
                        "city": "Ha Noi",
                        "customer_segment": "Gold",
                        "status": "active",
                        "source_system": "ecommerce_api",
                        "created_at": "2026-07-01T08:00:00+07:00",
                        "updated_at": "2026-07-01T08:00:00+07:00",
                    },
                    {
                        "customer_id": "CUS_TEST_01",
                        "full_name": "Latest Name",
                        "email": "cus_test_01@example.com",
                        "phone": "0900000001",
                        "city": "Da Nang",
                        "customer_segment": "Platinum",
                        "status": "active",
                        "source_system": "ecommerce_api",
                        "created_at": "2026-07-01T08:00:00+07:00",
                        "updated_at": "2026-07-01T09:00:00+07:00",
                    },
                ]
            )
            norm_syn = normalize(synthetic)
            syn_first = upsert_dataframe("customers", norm_syn, conn=conn)
            syn_second = upsert_dataframe("customers", norm_syn, conn=conn)
            assert syn_first["input_rows"] == 2
            assert syn_first["deduped_rows"] == 1
            assert syn_first["inserted"] == 1
            assert syn_first["updated"] == 0
            assert syn_second["inserted"] == 0
            assert syn_second["updated"] == 1
        finally:
            tx.rollback()


def test_saved_pipeline_state_artifact_structure():
    state_path = Path("metadata/pipeline_state.json")
    assert state_path.exists()
    state = load_pipeline_state()
    assert state["last_run_status"] == "success"
    assert state["watermark_field"] == "updated_at"
    for dataset in DATASET_ORDER:
        wm = get_dataset_watermark(state, dataset)
        assert wm is not None and "+07:00" in wm
