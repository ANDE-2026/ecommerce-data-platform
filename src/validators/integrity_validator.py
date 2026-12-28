from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .business_validator import (
    PK_BY_DATASET,
    _is_missing,
    _parse_timestamp,
    find_duplicate_pk_errors,
)

# (column_in_df, reference_keys_in_priority_order, error_code)
FK_RULES: dict[str, list[tuple[str, tuple[str, ...], str]]] = {
    "customers": [],
    "products": [
        ("category_id", ("categories", "category_id"), "INVALID_CATEGORY_FK"),
    ],
    "orders": [
        ("customer_id", ("customers", "customer_id"), "INVALID_CUSTOMER_FK"),
    ],
    "order_items": [
        ("order_id", ("orders", "order_id"), "INVALID_ORDER_FK"),
        ("product_id", ("products", "product_id"), "INVALID_PRODUCT_FK"),
    ],
    "payments": [
        ("order_id", ("orders", "order_id"), "INVALID_ORDER_FK"),
    ],
}


def _normalize_id_set(values: Iterable[Any]) -> set[str]:
    result: set[str] = set()
    for val in values:
        if not _is_missing(val):
            result.add(str(val).strip())
    return result


def _lookup_reference_set(
    reference_ids: Mapping[str, Iterable[Any]] | None,
    candidate_keys: tuple[str, ...],
) -> set[str] | None:
    if reference_ids is None:
        return None
    for key in candidate_keys:
        if key in reference_ids and reference_ids[key] is not None:
            return _normalize_id_set(reference_ids[key])
    return None


def _normalize_order_dates(
    order_dates: Mapping[Any, Any] | pd.Series | None,
) -> dict[str, pd.Timestamp]:
    if order_dates is None:
        return {}
    items = order_dates.items()
    normalized: dict[str, pd.Timestamp] = {}
    for oid, odate in items:
        if _is_missing(oid):
            continue
        ok, ts = _parse_timestamp(odate)
        if ok and ts is not None:
            normalized[str(oid).strip()] = ts
    return normalized


def split_duplicate_pk(
    name: str,
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Quarantine ambiguous conflicting duplicate PKs (and extra exact duplicates)."""
    if name not in PK_BY_DATASET:
        supported = ", ".join(PK_BY_DATASET.keys())
        raise ValueError(f"Unknown dataset '{name}'. Supported datasets: {supported}")

    base_cols = list(df.columns)
    if df.empty:
        return (
            df.copy(deep=True).reset_index(drop=True),
            pd.DataFrame(columns=[*base_cols, "error_code", "error_detail"]),
        )

    dup_errors = find_duplicate_pk_errors(name, df)
    valid_positions = [pos for pos in range(len(df)) if pos not in dup_errors]
    reject_positions = [pos for pos in range(len(df)) if pos in dup_errors]

    valid_df = df.iloc[valid_positions].copy(deep=True).reset_index(drop=True)
    if reject_positions:
        reject_df = df.iloc[reject_positions].copy(deep=True).reset_index(drop=True)
        reject_df["error_code"] = [dup_errors[pos][0] for pos in reject_positions]
        reject_df["error_detail"] = [dup_errors[pos][1] for pos in reject_positions]
    else:
        reject_df = pd.DataFrame(columns=[*base_cols, "error_code", "error_detail"])

    return valid_df, reject_df


def split_cross_table_invalid(
    name: str,
    df: pd.DataFrame,
    reference_ids: Mapping[str, Iterable[Any]] | None = None,
    order_dates: Mapping[Any, Any] | pd.Series | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate cross-table referential integrity, payment chronology, and duplicate PKs.

    Minimum rules:
    - products.category_id -> categories
    - orders.customer_id -> customers
    - order_items.order_id -> orders
    - order_items.product_id -> products
    - payments.order_id -> orders
    - payments.payment_date >= orders.order_date
    """
    if name not in FK_RULES:
        supported = ", ".join(FK_RULES.keys())
        raise ValueError(f"Unknown dataset '{name}'. Supported datasets: {supported}")

    base_cols = list(df.columns)
    if df.empty:
        return (
            df.copy(deep=True).reset_index(drop=True),
            pd.DataFrame(columns=[*base_cols, "error_code", "error_detail"]),
        )

    active_fk_checks: list[tuple[str, set[str], str]] = []
    for col, ref_keys, error_code in FK_RULES[name]:
        ref_set = _lookup_reference_set(reference_ids, ref_keys)
        if ref_set is not None and col in df.columns:
            active_fk_checks.append((col, ref_set, error_code))

    normalized_order_dates = (
        _normalize_order_dates(order_dates) if name == "payments" else {}
    )
    dup_errors = find_duplicate_pk_errors(name, df)

    valid_positions: list[int] = []
    reject_positions: list[int] = []
    reject_codes: list[str] = []
    reject_details: list[str] = []

    for pos in range(len(df)):
        row = df.iloc[pos]
        codes: list[str] = []
        details: list[str] = []

        if pos in dup_errors:
            dup_code, dup_detail = dup_errors[pos]
            codes.append(dup_code)
            details.append(dup_detail)

        for col, ref_set, error_code in active_fk_checks:
            val = row[col]
            key = "" if _is_missing(val) else str(val).strip()
            if not key or key not in ref_set:
                codes.append(error_code)
                details.append(f"{col}={val!r} not found in reference table")

        if (
            name == "payments"
            and normalized_order_dates
            and "order_id" in df.columns
            and "payment_date" in df.columns
        ):
            oid_val = row["order_id"]
            if not _is_missing(oid_val):
                oid = str(oid_val).strip()
                order_ts = normalized_order_dates.get(oid)
                if order_ts is not None:
                    ok_p, pay_ts = _parse_timestamp(row["payment_date"])
                    if ok_p and pay_ts is not None and pay_ts < order_ts:
                        codes.append("PAYMENT_BEFORE_ORDER")
                        details.append(
                            f"payment_date ({pay_ts.isoformat()}) < order_date ({order_ts.isoformat()}) "
                            f"for order_id='{oid}'"
                        )

        if codes:
            reject_positions.append(pos)
            reject_codes.append(";".join(codes))
            reject_details.append("; ".join(details))
        else:
            valid_positions.append(pos)

    valid_df = df.iloc[valid_positions].copy(deep=True).reset_index(drop=True)
    if reject_positions:
        reject_df = df.iloc[reject_positions].copy(deep=True).reset_index(drop=True)
        reject_df["error_code"] = reject_codes
        reject_df["error_detail"] = reject_details
    else:
        reject_df = pd.DataFrame(columns=[*base_cols, "error_code", "error_detail"])

    return valid_df, reject_df


def load_reference_context(
    conn: Connection | None = None,
) -> tuple[dict[str, set[str]], dict[str, pd.Timestamp]]:
    """Load existing PK sets and order_dates from PostgreSQL `core.*` tables."""
    from ..database import engine

    def _query(connection: Connection) -> tuple[dict[str, set[str]], dict[str, pd.Timestamp]]:
        categories = {
            str(r)
            for r in connection.execute(text("SELECT category_id FROM core.categories")).scalars()
        }
        customers = {
            str(r)
            for r in connection.execute(text("SELECT customer_id FROM core.customers")).scalars()
        }
        products = {
            str(r)
            for r in connection.execute(text("SELECT product_id FROM core.products")).scalars()
        }
        order_rows = connection.execute(
            text("SELECT order_id, order_date FROM core.orders")
        ).all()
        orders: set[str] = set()
        order_dates: dict[str, pd.Timestamp] = {}
        for oid, odate in order_rows:
            oid_str = str(oid)
            orders.add(oid_str)
            ok, ts = _parse_timestamp(odate)
            if ok and ts is not None:
                order_dates[oid_str] = ts

        reference_ids = {
            "categories": categories,
            "customers": customers,
            "products": products,
            "orders": orders,
        }
        return reference_ids, order_dates

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)
