from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from src.api_client import ApiAuthError
from src.checkpoint import get_dataset_watermark, load_pipeline_state, save_pipeline_state
from src.config import SETTINGS
from src.database import ping
from src.load_postgres import verify_no_duplicate_pks
from src.pipeline import DATASET_ORDER, resolve_dataset_sources, run
from src.refresh_mart import (
    DEFAULT_MART_SQL_PATH,
    extract_load_statements,
    reconcile_core_and_mart,
)


def _settings_with_api(key: str):
    return dataclasses.replace(SETTINGS, api_url="http://mock.local", api_key=key)


def _db_is_reachable() -> bool:
    try:
        return ping() == 1
    except Exception:
        return False


def _load_clean_reference_context() -> tuple[dict[str, set[str]], dict[str, pd.Timestamp]]:
    seed_cats = set(pd.read_csv("data/seed/categories.csv")["category_id"])
    seed_custs = set(pd.read_csv("data/seed/customers.csv")["customer_id"]) | set(
        pd.read_csv("data/incremental/day_2026-07-01/customers_daily.csv")["customer_id"]
    )
    seed_prods = set(pd.read_csv("data/seed/products.csv")["product_id"]) | set(
        pd.read_csv("data/incremental/day_2026-07-01/products_daily.csv")["product_id"]
    )
    orders_all = pd.concat(
        [
            pd.read_csv("data/seed/orders.csv")[["order_id", "order_date"]],
            pd.read_csv("data/incremental/day_2026-07-01/orders_daily.csv")[["order_id", "order_date"]],
        ],
        ignore_index=True,
    )
    ref_ids = {
        "categories": seed_cats,
        "customers": seed_custs,
        "products": seed_prods,
        "orders": set(orders_all["order_id"]),
    }
    order_dates = {
        str(row["order_id"]): pd.to_datetime(row["order_date"], utc=True)
        for _, row in orders_all.iterrows()
    }
    return ref_ids, order_dates


# ---------------------------------------------------------------------------
# 1. Source routing & dependency order
# ---------------------------------------------------------------------------


def test_resolve_dataset_sources_modes():
    file_map = resolve_dataset_sources("file")
    assert all(v == "file" for v in file_map.values())
    assert tuple(file_map.keys()) == DATASET_ORDER

    api_map = resolve_dataset_sources("api")
    assert all(v == "api" for v in api_map.values())

    both_map = resolve_dataset_sources("both")
    assert both_map == {
        "customers": "file",
        "products": "file",
        "orders": "api",
        "order_items": "api",
        "payments": "api",
    }

    with pytest.raises(ValueError, match="Unsupported source"):
        resolve_dataset_sources("kafka")


# ---------------------------------------------------------------------------
# 2. Both-source pipeline orchestration (mocked API + offline file batch)
# ---------------------------------------------------------------------------


def test_pipeline_dependency_order_and_both_source_routing(tmp_path: Path):
    ref_ids, order_dates = _load_clean_reference_context()
    raw_dir = tmp_path / "raw"
    reject_dir = tmp_path / "reject"
    report_dir = tmp_path / "reports"
    metadata_dir = tmp_path / "metadata"

    sample_api_rows = {
        "orders": [
            {
                "order_id": "ORD005001",
                "customer_id": "CUS000001",
                "order_date": "2026-07-01T09:00:00+07:00",
                "status": "completed",
                "shipping_city": "Ha Noi",
                "channel": "web",
                "order_total": 100000,
                "source_system": "ecommerce_api",
                "created_at": "2026-07-01T09:00:00+07:00",
                "updated_at": "2026-07-01T10:00:00+07:00",
            }
        ],
        "order_items": [
            {
                "order_item_id": "ITM00012718",
                "order_id": "ORD005001",
                "product_id": "PRD000001",
                "quantity": 1,
                "unit_price": 100000,
                "discount_amount": 0,
                "source_system": "ecommerce_api",
                "created_at": "2026-07-01T09:00:00+07:00",
                "updated_at": "2026-07-01T10:00:00+07:00",
            }
        ],
        "payments": [
            {
                "payment_id": "PAY004518",
                "order_id": "ORD005001",
                "payment_date": "2026-07-01T09:05:00+07:00",
                "payment_method": "card",
                "payment_status": "success",
                "amount": 100000,
                "source_system": "ecommerce_api",
                "created_at": "2026-07-01T09:05:00+07:00",
                "updated_at": "2026-07-01T10:00:00+07:00",
            }
        ],
    }
    fetch_order: list[str] = []

    def fake_fetch(dataset, **kwargs):
        fetch_order.append(dataset)
        rows = sample_api_rows[dataset]
        run_raw_dir = Path(kwargs["raw_dir"]) / kwargs["run_id"]
        run_raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = run_raw_dir / f"{dataset}.json"
        raw_path.write_text(json.dumps({"pages": [{"data": rows}]}), encoding="utf-8")
        return {
            "dataset": dataset,
            "endpoint": f"/{dataset.replace('_', '-')}",
            "pages_fetched": 1,
            "reported_total": len(rows),
            "records": rows,
            "pages": [{"data": rows}],
            "raw_path": raw_path,
        }

    with (
        patch("src.pipeline.SETTINGS", _settings_with_api("training-key")),
        patch("src.pipeline.check_health", return_value={"status": "ok"}),
        patch("src.pipeline.fetch_all_pages_with_metadata", side_effect=fake_fetch),
    ):
        result = run(
            "data/incremental/day_2026-07-01",
            source="both",
            refresh=False,
            run_id="unit_both_run",
            raw_dir=raw_dir,
            reject_dir=reject_dir,
            report_dir=report_dir,
            metadata_dir=metadata_dir,
            upsert=False,
            save_checkpoint=True,
            reference_ids=ref_ids,
            order_dates=order_dates,
        )

    assert fetch_order == ["orders", "order_items", "payments"]
    assert result["datasets"]["customers"]["source"] == "file"
    assert result["datasets"]["products"]["source"] == "file"
    assert result["datasets"]["orders"]["source"] == "api"
    assert (raw_dir / "unit_both_run" / "orders.json").exists()
    assert (raw_dir / "unit_both_run" / "order_items.json").exists()
    assert (raw_dir / "unit_both_run" / "payments.json").exists()

    assert (report_dir / "dq_report_unit_both_run.csv").exists()
    assert (report_dir / "data_quality_report.csv").exists()
    dq_df = pd.read_csv(report_dir / "data_quality_report.csv")
    assert len(dq_df) == 5
    assert (dq_df["input_rows"] == dq_df["valid_rows"] + dq_df["rejected_rows"]).all()

    state = load_pipeline_state(metadata_dir)
    assert state["last_run_id"] == "unit_both_run"
    assert state["last_run_status"] == "success"
    assert get_dataset_watermark(state, "orders") == "2026-07-01T10:00:00+07:00"


# ---------------------------------------------------------------------------
# 3. Empty incremental API response & failure checkpoint safety
# ---------------------------------------------------------------------------


def test_pipeline_empty_incremental_api_response_does_not_fail_schema(tmp_path: Path):
    ref_ids, order_dates = _load_clean_reference_context()
    metadata_dir = tmp_path / "metadata"
    save_pipeline_state(
        run_id="prev_run",
        dataset_results={
            "orders": {
                "endpoint": "/orders",
                "pk": "order_id",
                "max_updated_at": "2026-07-02T01:44:00+07:00",
            },
            "order_items": {
                "endpoint": "/order-items",
                "pk": "order_item_id",
                "max_updated_at": "2026-07-01T22:59:00+07:00",
            },
            "payments": {
                "endpoint": "/payments",
                "pk": "payment_id",
                "max_updated_at": "2026-07-02T03:22:00+07:00",
            },
        },
        status="success",
        metadata_dir=metadata_dir,
    )

    observed_updated_after: dict[str, str | None] = {}

    def fake_empty_fetch(dataset, **kwargs):
        observed_updated_after[dataset] = kwargs.get("updated_after")
        run_raw_dir = Path(kwargs["raw_dir"]) / kwargs["run_id"]
        run_raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = run_raw_dir / f"{dataset}.json"
        raw_path.write_text(json.dumps({"pages": [{"data": []}]}), encoding="utf-8")
        return {
            "dataset": dataset,
            "endpoint": f"/{dataset.replace('_', '-')}",
            "pages_fetched": 1,
            "reported_total": 0,
            "records": [],
            "pages": [{"data": []}],
            "raw_path": raw_path,
        }

    with (
        patch("src.pipeline.SETTINGS", _settings_with_api("training-key")),
        patch("src.pipeline.check_health", return_value={"status": "ok"}),
        patch("src.pipeline.fetch_all_pages_with_metadata", side_effect=fake_empty_fetch),
    ):
        result = run(
            "data/incremental/day_2026-07-01",
            source="both",
            refresh=False,
            run_id="empty_inc_run",
            use_watermark=True,
            raw_dir=tmp_path / "raw",
            reject_dir=tmp_path / "reject",
            report_dir=tmp_path / "reports",
            metadata_dir=metadata_dir,
            upsert=False,
            save_checkpoint=True,
            reference_ids=ref_ids,
            order_dates=order_dates,
        )

    assert observed_updated_after == {
        "orders": "2026-07-02T01:44:00+07:00",
        "order_items": "2026-07-01T22:59:00+07:00",
        "payments": "2026-07-02T03:22:00+07:00",
    }
    for ds in ("orders", "order_items", "payments"):
        info = result["datasets"][ds]
        assert (info["input_rows"], info["valid_rows"], info["rejected_rows"]) == (0, 0, 0)

    state_after = load_pipeline_state(metadata_dir)
    assert get_dataset_watermark(state_after, "orders") == "2026-07-02T01:44:00+07:00"


def test_pipeline_does_not_advance_checkpoint_on_failure(tmp_path: Path):
    ref_ids, order_dates = _load_clean_reference_context()
    metadata_dir = tmp_path / "metadata"
    save_pipeline_state(
        run_id="good_run",
        dataset_results={
            "customers": {
                "endpoint": "customers_daily.csv",
                "pk": "customer_id",
                "max_updated_at": "2026-07-01T09:59:00+07:00",
            },
            "orders": {
                "endpoint": "/orders",
                "pk": "order_id",
                "max_updated_at": "2026-07-01T20:00:00+07:00",
            },
        },
        status="success",
        metadata_dir=metadata_dir,
    )

    def failing_fetch(dataset, **kwargs):
        raise ApiAuthError("API authentication failed (HTTP 401): Invalid API key", status_code=401)

    with (
        patch("src.pipeline.SETTINGS", _settings_with_api("bad-key")),
        patch("src.pipeline.check_health", return_value={"status": "ok"}),
        patch("src.pipeline.fetch_all_pages_with_metadata", side_effect=failing_fetch),
    ):
        with pytest.raises(ApiAuthError):
            run(
                "data/incremental/day_2026-07-01",
                source="both",
                refresh=False,
                run_id="failed_run",
                raw_dir=tmp_path / "raw",
                reject_dir=tmp_path / "reject",
                report_dir=tmp_path / "reports",
                metadata_dir=metadata_dir,
                upsert=False,
                save_checkpoint=True,
                reference_ids=ref_ids,
                order_dates=order_dates,
            )

    state_after = load_pipeline_state(metadata_dir)
    assert state_after["last_run_id"] == "good_run"
    assert get_dataset_watermark(state_after, "orders") == "2026-07-01T20:00:00+07:00"


# ---------------------------------------------------------------------------
# 4. Dirty batch quarantine + DQ report via src.pipeline.run
# ---------------------------------------------------------------------------


def test_pipeline_dirty_batch_quarantines_rejects_and_writes_dq_report(tmp_path: Path):
    ref_ids, order_dates = _load_clean_reference_context()
    reject_dir = tmp_path / "reject"
    report_dir = tmp_path / "reports"
    metadata_dir = tmp_path / "metadata"

    result = run(
        "data/dirty/day_2026-07-02",
        source="file",
        refresh=False,
        run_id="unit_dirty",
        reject_dir=reject_dir,
        report_dir=report_dir,
        metadata_dir=metadata_dir,
        upsert=False,
        save_checkpoint=False,
        reference_ids=ref_ids,
        order_dates=order_dates,
    )

    assert result["raw_unchanged"] is True
    assert (report_dir / "data_quality_report.csv").exists()
    dq_df = pd.read_csv(report_dir / "data_quality_report.csv")
    assert int(dq_df["input_rows"].sum()) == 480
    assert int(dq_df["valid_rows"].sum()) == 458
    assert int(dq_df["rejected_rows"].sum()) == 22

    for dataset in DATASET_ORDER:
        rej_path = Path(result["datasets"][dataset]["reject_file"])
        assert rej_path.exists()
        rej_df = pd.read_csv(rej_path)
        assert "error_code" in rej_df.columns
        assert rej_df["error_code"].notna().all()


# ---------------------------------------------------------------------------
# 5. Session 4 Data Mart SQL parsing
# ---------------------------------------------------------------------------


def test_extract_load_statements_from_session04_sql():
    sql_text = DEFAULT_MART_SQL_PATH.read_text(encoding="utf-8")
    statements = extract_load_statements(sql_text)
    assert len(statements) == 22
    joined = "\n".join(statements)
    assert "CREATE SCHEMA IF NOT EXISTS mart" in joined
    assert "INSERT INTO mart.dim_date" in joined
    assert "INSERT INTO mart.fact_sales" in joined
    assert "RECON_1_ROW_AND_ENTITY_COUNTS" not in joined
    assert "KPI 1:" not in joined


# ---------------------------------------------------------------------------
# 6. Saved Session 8 artifacts & live DB/Mart verification
# ---------------------------------------------------------------------------


def test_saved_session08_artifacts_and_automation_scripts():
    assert Path("reports/data_quality_report.csv").exists()
    dq_df = pd.read_csv("reports/data_quality_report.csv")
    assert len(dq_df) == 5
    assert (dq_df["input_rows"] == dq_df["valid_rows"] + dq_df["rejected_rows"]).all()

    state = load_pipeline_state()
    assert state["last_run_status"] == "success"
    assert state["watermark_field"] == "updated_at"
    for ds in DATASET_ORDER:
        wm = get_dataset_watermark(state, ds)
        assert wm is not None and "+07:00" in wm

    assert Path("logs/pipeline.log").exists()
    assert Path("scripts/cron_example.txt").exists()
    run_daily = Path("scripts/run_daily.sh")
    assert run_daily.exists()
    assert os.access(run_daily, os.X_OK)
    assert Path("labs/lab8_verification_evidence.md").exists()


@pytest.mark.skipif(not _db_is_reachable(), reason="PostgreSQL container is not running on localhost:5432")
def test_live_core_no_duplicates_and_mart_reconciliation_passes():
    pk_report = verify_no_duplicate_pks()
    for dataset, info in pk_report.items():
        assert info["duplicate_pks"] == 0, f"Duplicate PKs in core.{dataset}"

    recon = reconcile_core_and_mart()
    assert recon["all_passed"] is True
