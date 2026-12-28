from __future__ import annotations

from pathlib import Path
import pandas as pd
import pytest

from src.quality_report import build_report
from src.run_dq import run_dq_batch
from src.validators import (
    split_cross_table_invalid,
    split_duplicate_pk,
    split_valid_invalid,
    validate_schema,
)


# ---------------------------------------------------------------------------
# 1. Schema validation
# ---------------------------------------------------------------------------


def test_validate_schema_passes_with_required_columns():
    df = pd.DataFrame(
        [{"customer_id": "CUS1", "full_name": "Alice", "email": "a@b.com", "status": "active"}]
    )
    assert validate_schema("customers", df) is True


def test_validate_schema_raises_with_dataset_and_missing_columns():
    df = pd.DataFrame([{"customer_id": "CUS1", "email": "a@b.com"}])
    with pytest.raises(ValueError) as exc_info:
        validate_schema("customers", df)
    msg = str(exc_info.value)
    assert "customers" in msg
    assert "full_name" in msg
    assert "status" in msg


def test_validate_schema_rejects_unknown_dataset():
    df = pd.DataFrame([{"id": 1}])
    with pytest.raises(ValueError, match="Unknown dataset"):
        validate_schema("unknown_table", df)


# ---------------------------------------------------------------------------
# 2. Row-level business rules
# ---------------------------------------------------------------------------


def test_customers_business_rules_and_non_mutation():
    df = pd.DataFrame(
        [
            {"customer_id": "CUS1", "full_name": "Valid", "email": "v@example.com", "status": "active"},
            {"customer_id": "CUS2", "full_name": "", "email": "v2@example.com", "status": "active"},
            {"customer_id": "CUS3", "full_name": "Bad Status", "email": "v3@example.com", "status": "UNKNOWN"},
            {"customer_id": "CUS4", "full_name": "Bad Email", "email": "not-an-email", "status": "inactive"},
        ]
    )
    original_copy = df.copy(deep=True)
    valid, reject = split_valid_invalid("customers", df)

    pd.testing.assert_frame_equal(df, original_copy)
    assert len(valid) == 1
    assert len(reject) == 3
    assert len(valid) + len(reject) == len(df)
    codes_by_id = dict(zip(reject["customer_id"], reject["error_code"]))
    assert "MISSING_FULL_NAME" in codes_by_id["CUS2"]
    assert "INVALID_STATUS" in codes_by_id["CUS3"]
    assert "INVALID_EMAIL" in codes_by_id["CUS4"]


def test_products_business_rules():
    df = pd.DataFrame(
        [
            {"product_id": "P1", "category_id": "C1", "product_name": "Good", "unit_price": 100, "cost_price": 50, "status": "active"},
            {"product_id": "P2", "category_id": "C1", "product_name": "NegPrice", "unit_price": -10, "cost_price": 50, "status": "active"},
            {"product_id": "P3", "category_id": "C1", "product_name": "NegCost", "unit_price": 100, "cost_price": -5, "status": "discontinued"},
            {"product_id": "P4", "category_id": "C1", "product_name": "BadStat", "unit_price": 100, "cost_price": 50, "status": "archived"},
        ]
    )
    valid, reject = split_valid_invalid("products", df)
    assert len(valid) == 1
    assert len(reject) == 3
    codes_by_id = dict(zip(reject["product_id"], reject["error_code"]))
    assert "NEGATIVE_PRICE" in codes_by_id["P2"]
    assert "NEGATIVE_COST_PRICE" in codes_by_id["P3"]
    assert "INVALID_STATUS" in codes_by_id["P4"]


def test_orders_business_rules():
    df = pd.DataFrame(
        [
            {
                "order_id": "O1",
                "customer_id": "C1",
                "order_date": "2026-07-01T10:00:00+07:00",
                "status": "completed",
                "channel": "web",
                "order_total": 1000,
            },
            {
                "order_id": "O2",
                "customer_id": "C1",
                "order_date": "bad-date",
                "status": "completed",
                "channel": "web",
                "order_total": 1000,
            },
            {
                "order_id": "O3",
                "customer_id": "C1",
                "order_date": "2026-07-01T10:00:00+07:00",
                "status": "done",
                "channel": "fax",
                "order_total": -1,
            },
        ]
    )
    valid, reject = split_valid_invalid("orders", df)
    assert len(valid) == 1
    assert len(reject) == 2
    codes_by_id = dict(zip(reject["order_id"], reject["error_code"]))
    assert "INVALID_ORDER_DATE" in codes_by_id["O2"]
    assert "INVALID_STATUS" in codes_by_id["O3"]
    assert "INVALID_CHANNEL" in codes_by_id["O3"]
    assert "NEGATIVE_ORDER_TOTAL" in codes_by_id["O3"]


def test_order_items_business_rules_quantity_and_discount():
    df = pd.DataFrame(
        [
            {"order_item_id": "I1", "order_id": "O1", "product_id": "P1", "quantity": 2, "unit_price": 100, "discount_amount": 50},
            {"order_item_id": "I2", "order_id": "O1", "product_id": "P1", "quantity": 0, "unit_price": 100, "discount_amount": 0},
            {"order_item_id": "I3", "order_id": "O1", "product_id": "P1", "quantity": 1, "unit_price": 100, "discount_amount": -1},
            {"order_item_id": "I4", "order_id": "O1", "product_id": "P1", "quantity": 2, "unit_price": 100, "discount_amount": 250},
        ]
    )
    valid, reject = split_valid_invalid("order_items", df)
    assert len(valid) == 1
    assert len(reject) == 3
    codes_by_id = dict(zip(reject["order_item_id"], reject["error_code"]))
    assert "INVALID_QUANTITY" in codes_by_id["I2"]
    assert "NEGATIVE_DISCOUNT" in codes_by_id["I3"]
    assert "DISCOUNT_EXCEEDS_GROSS" in codes_by_id["I4"]


def test_payments_business_rules():
    df = pd.DataFrame(
        [
            {
                "payment_id": "PAY1",
                "order_id": "O1",
                "payment_date": "2026-07-01T12:00:00+07:00",
                "payment_method": "card",
                "payment_status": "success",
                "amount": 500,
            },
            {
                "payment_id": "PAY2",
                "order_id": "O1",
                "payment_date": "2026-07-01T12:00:00+07:00",
                "payment_method": "crypto",
                "payment_status": "paid",
                "amount": -500,
            },
        ]
    )
    valid, reject = split_valid_invalid("payments", df)
    assert len(valid) == 1
    assert len(reject) == 1
    code = reject.iloc[0]["error_code"]
    assert "INVALID_PAYMENT_STATUS" in code
    assert "INVALID_PAYMENT_METHOD" in code
    assert "NEGATIVE_AMOUNT" in code


# ---------------------------------------------------------------------------
# 3. Duplicate PK handling (quarantine ambiguous conflicts)
# ---------------------------------------------------------------------------


def test_conflicting_duplicate_pk_quarantines_both_records():
    df = pd.DataFrame(
        [
            {"customer_id": "CUS3", "full_name": "Andrea", "email": "a@example.com", "status": "active"},
            {"customer_id": "CUS3", "full_name": "Patrick", "email": "p@example.com", "status": "active"},
            {"customer_id": "CUS4", "full_name": "Clean", "email": "c@example.com", "status": "active"},
        ]
    )
    valid, reject = split_valid_invalid("customers", df)
    assert list(valid["customer_id"]) == ["CUS4"]
    assert len(reject) == 2
    assert all("DUPLICATE_PK" in code for code in reject["error_code"])


def test_exact_duplicate_pk_keeps_one_and_quarantines_duplicate():
    df = pd.DataFrame(
        [
            {"customer_id": "CUS3", "full_name": "Andrea", "email": "a@example.com", "status": "active"},
            {"customer_id": "CUS3", "full_name": "Andrea", "email": "a@example.com", "status": "active"},
        ]
    )
    valid, reject = split_duplicate_pk("customers", df)
    assert len(valid) == 1
    assert len(reject) == 1
    assert "EXACT_DUPLICATE_PK" in reject.iloc[0]["error_code"]


# ---------------------------------------------------------------------------
# 4. Cross-table referential integrity & payment chronology
# ---------------------------------------------------------------------------


def test_cross_table_fk_checks_across_all_entities():
    refs = {
        "categories": {"CAT001"},
        "customers": {"CUS001"},
        "products": {"PRD001"},
        "orders": {"ORD001"},
    }

    p_valid, p_rej = split_cross_table_invalid(
        "products",
        pd.DataFrame(
            [
                {"product_id": "PRD001", "category_id": "CAT001"},
                {"product_id": "PRD002", "category_id": "CAT999"},
            ]
        ),
        reference_ids=refs,
    )
    assert len(p_valid) == 1 and len(p_rej) == 1
    assert "INVALID_CATEGORY_FK" in p_rej.iloc[0]["error_code"]

    o_valid, o_rej = split_cross_table_invalid(
        "orders",
        pd.DataFrame(
            [
                {"order_id": "ORD001", "customer_id": "CUS001"},
                {"order_id": "ORD002", "customer_id": "CUS999"},
            ]
        ),
        reference_ids=refs,
    )
    assert len(o_valid) == 1 and len(o_rej) == 1
    assert "INVALID_CUSTOMER_FK" in o_rej.iloc[0]["error_code"]

    oi_valid, oi_rej = split_cross_table_invalid(
        "order_items",
        pd.DataFrame(
            [
                {"order_item_id": "I1", "order_id": "ORD001", "product_id": "PRD001"},
                {"order_item_id": "I2", "order_id": "ORD999", "product_id": "PRD001"},
                {"order_item_id": "I3", "order_id": "ORD001", "product_id": "PRD999"},
                {"order_item_id": "I4", "order_id": "ORD999", "product_id": "PRD999"},
            ]
        ),
        reference_ids=refs,
    )
    assert len(oi_valid) == 1 and len(oi_rej) == 3
    codes = dict(zip(oi_rej["order_item_id"], oi_rej["error_code"]))
    assert "INVALID_ORDER_FK" in codes["I2"]
    assert "INVALID_PRODUCT_FK" in codes["I3"]
    assert "INVALID_ORDER_FK" in codes["I4"] and "INVALID_PRODUCT_FK" in codes["I4"]


def test_payment_chronology_and_order_fk():
    df = pd.DataFrame(
        [
            {"payment_id": "PAY1", "order_id": "ORD001", "payment_date": "2026-07-01T10:00:00+07:00"},
            {"payment_id": "PAY2", "order_id": "ORD001", "payment_date": "2025-01-01T00:00:00+07:00"},
            {"payment_id": "PAY3", "order_id": "ORD999", "payment_date": "2026-07-01T12:00:00+07:00"},
        ]
    )
    valid, reject = split_cross_table_invalid(
        "payments",
        df,
        reference_ids={"orders": {"ORD001"}},
        order_dates={"ORD001": "2026-07-01T10:00:00+07:00"},
    )
    assert list(valid["payment_id"]) == ["PAY1"]
    codes = dict(zip(reject["payment_id"], reject["error_code"]))
    assert "PAYMENT_BEFORE_ORDER" in codes["PAY2"]
    assert "INVALID_ORDER_FK" in codes["PAY3"]


# ---------------------------------------------------------------------------
# 5. DQ Report invariant Input = Valid + Rejected
# ---------------------------------------------------------------------------


def test_build_report_writes_csv_and_enforces_invariant(tmp_path: Path):
    stats = [
        {"dataset": "customers", "input_rows": 40, "valid_rows": 35, "rejected_rows": 5},
        {"dataset": "products", "input_rows": 30, "valid_rows": 26, "rejected_rows": 4},
    ]
    report_path = build_report(stats, run_id="test_run", out_dir=tmp_path)
    assert report_path.exists()
    df = pd.read_csv(report_path)
    assert len(df) == 2
    assert (df["input_rows"] == df["valid_rows"] + df["rejected_rows"]).all()


def test_build_report_raises_on_invariant_violation(tmp_path: Path):
    bad_stats = [{"dataset": "customers", "input_rows": 40, "valid_rows": 35, "rejected_rows": 4}]
    with pytest.raises(ValueError, match="DQ invariant violated"):
        build_report(bad_stats, run_id="bad_run", out_dir=tmp_path)


# ---------------------------------------------------------------------------
# 6. End-to-end Session 7 artifacts & dirty batch verification
# ---------------------------------------------------------------------------


def test_dirty_batch_end_to_end_offline_and_raw_intact(tmp_path: Path):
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

    result = run_dq_batch(
        "data/dirty/day_2026-07-02",
        run_id="pytest_run",
        reject_base_dir=tmp_path / "reject",
        report_dir=tmp_path / "reports",
        reference_ids=ref_ids,
        order_dates=order_dates,
        upsert=False,
        save_profile=False,
    )

    assert result["raw_unchanged"] is True
    assert Path(result["report_path"]).exists()

    expected = {
        "customers": (40, 35, 5),
        "products": (30, 26, 4),
        "orders": (100, 95, 5),
        "order_items": (220, 216, 4),
        "payments": (90, 86, 4),
    }
    for dataset, (exp_in, exp_val, exp_rej) in expected.items():
        info = result["datasets"][dataset]
        assert (info["input_rows"], info["valid_rows"], info["rejected_rows"]) == (
            exp_in,
            exp_val,
            exp_rej,
        )
        reject_csv = Path(info["reject_file"])
        assert reject_csv.exists()
        rej_df = pd.read_csv(reject_csv)
        assert len(rej_df) == exp_rej
        assert "error_code" in rej_df.columns
        assert rej_df["error_code"].notna().all()


def test_saved_session07_artifacts_exist_and_satisfy_invariant():
    report_path = Path("reports/dq_report_session07_day_2026-07-02.csv")
    reject_dir = Path("data/reject/session07_day_2026-07-02")
    assert report_path.exists()
    assert reject_dir.exists()

    df = pd.read_csv(report_path)
    assert len(df) == 5
    assert int(df["input_rows"].sum()) == 480
    assert int(df["valid_rows"].sum()) == 458
    assert int(df["rejected_rows"].sum()) == 22
    assert (df["input_rows"] == df["valid_rows"] + df["rejected_rows"]).all()

    for dataset in ("customers", "products", "orders", "order_items", "payments"):
        rej_file = reject_dir / f"{dataset}_reject.csv"
        assert rej_file.exists()
        rej_df = pd.read_csv(rej_file)
        assert len(rej_df) == int(df.loc[df["dataset"] == dataset, "rejected_rows"].iloc[0])
        assert rej_df["error_code"].notna().all()
