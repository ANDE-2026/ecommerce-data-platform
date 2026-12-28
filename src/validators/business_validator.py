from __future__ import annotations

import math
import re
from typing import Any

import pandas as pd

from .schema_validator import validate_schema

PK_BY_DATASET: dict[str, str] = {
    "customers": "customer_id",
    "products": "product_id",
    "orders": "order_id",
    "order_items": "order_item_id",
    "payments": "payment_id",
}

VALID_ENUMS: dict[str, dict[str, set[str]]] = {
    "customers": {
        "status": {"active", "inactive"},
    },
    "products": {
        "status": {"active", "inactive", "discontinued"},
    },
    "orders": {
        "status": {"pending", "confirmed", "shipped", "completed", "cancelled"},
        "channel": {"web", "mobile_app", "social"},
    },
    "order_items": {},
    "payments": {
        "payment_status": {"pending", "success", "failed", "refunded"},
        "payment_method": {"cash", "bank_transfer", "card", "e_wallet"},
    },
}

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(value, str) and value.strip() == ""


def _parse_float(value: Any) -> tuple[bool, float | None]:
    if _is_missing(value) or isinstance(value, bool):
        return False, None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return False, None
    if math.isnan(num) or math.isinf(num):
        return False, None
    return True, num


def _parse_int(value: Any) -> tuple[bool, int | None]:
    ok, num = _parse_float(value)
    if not ok or num is None or not num.is_integer():
        return False, None
    return True, int(num)


def _parse_timestamp(value: Any) -> tuple[bool, pd.Timestamp | None]:
    if _is_missing(value):
        return False, None
    ts = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(ts):
        return False, None
    return True, ts


def _normalized_enum(value: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(value).strip().lower())


def _canonical_row_signature(row: pd.Series, cols: list[str]) -> tuple[str, ...]:
    sig: list[str] = []
    for col in cols:
        val = row[col]
        if _is_missing(val):
            sig.append("<NA>")
        elif isinstance(val, pd.Timestamp):
            sig.append(val.tz_convert("UTC").isoformat() if val.tzinfo else val.isoformat())
        else:
            sig.append(str(val).strip())
    return tuple(sig)


def find_duplicate_pk_errors(
    name: str, df: pd.DataFrame
) -> dict[int, tuple[str, str]]:
    """Identify duplicate primary keys in `df` by positional index.

    - Conflicting rows sharing the same PK: ALL rows with that PK are flagged
      with `DUPLICATE_PK` (never arbitrarily choose one conflicting record).
    - Exact identical duplicate rows sharing the same PK: keep the first row
      and flag subsequent duplicate copies with `EXACT_DUPLICATE_PK`.
    """
    pk_col = PK_BY_DATASET.get(name)
    if not pk_col or pk_col not in df.columns or df.empty:
        return {}

    compare_cols = [c for c in df.columns if c not in {"ingested_at", "error_code", "error_detail"}]
    pk_groups: dict[str, list[int]] = {}
    for pos in range(len(df)):
        val = df.iloc[pos][pk_col]
        if _is_missing(val):
            continue
        key = str(val).strip()
        pk_groups.setdefault(key, []).append(pos)

    errors: dict[int, tuple[str, str]] = {}
    for pk_val, positions in pk_groups.items():
        if len(positions) <= 1:
            continue
        signatures = [
            _canonical_row_signature(df.iloc[pos], compare_cols) for pos in positions
        ]
        if len(set(signatures)) > 1:
            detail = (
                f"Conflicting duplicate primary key {pk_col}='{pk_val}' "
                f"({len(positions)} ambiguous records quarantined)"
            )
            for pos in positions:
                errors[pos] = ("DUPLICATE_PK", detail)
        else:
            detail = f"Exact duplicate primary key {pk_col}='{pk_val}'"
            for pos in positions[1:]:
                errors[pos] = ("EXACT_DUPLICATE_PK", detail)
    return errors


def _validate_audit_timestamps(
    row: pd.Series,
    columns: set[str],
    codes: list[str],
    details: list[str],
) -> None:
    created_ts = None
    updated_ts = None
    if "created_at" in columns:
        ok_c, created_ts = _parse_timestamp(row["created_at"])
        if not ok_c:
            codes.append("INVALID_CREATED_AT")
            details.append(f"Invalid created_at={row['created_at']!r}")
    if "updated_at" in columns:
        ok_u, updated_ts = _parse_timestamp(row["updated_at"])
        if not ok_u:
            codes.append("INVALID_UPDATED_AT")
            details.append(f"Invalid updated_at={row['updated_at']!r}")
    if created_ts is not None and updated_ts is not None and updated_ts < created_ts:
        codes.append("INVALID_TIMESTAMP_ORDER")
        details.append("updated_at is earlier than created_at")


def _check_row(name: str, row: pd.Series, columns: set[str]) -> tuple[list[str], list[str]]:
    codes: list[str] = []
    details: list[str] = []

    pk_col = PK_BY_DATASET[name]
    if _is_missing(row[pk_col]):
        codes.append("MISSING_PK")
        details.append(f"Missing primary key '{pk_col}'")

    if name == "customers":
        if _is_missing(row["full_name"]):
            codes.append("MISSING_FULL_NAME")
            details.append("full_name is missing or blank")

        email_val = row["email"]
        if _is_missing(email_val) or not EMAIL_REGEX.match(str(email_val).strip()):
            codes.append("INVALID_EMAIL")
            details.append(f"Invalid email={email_val!r}")

        status_val = row["status"]
        if _is_missing(status_val) or _normalized_enum(status_val) not in VALID_ENUMS["customers"]["status"]:
            codes.append("INVALID_STATUS")
            details.append(f"Invalid customer status={status_val!r}")

    elif name == "products":
        if _is_missing(row["category_id"]):
            codes.append("MISSING_CATEGORY_ID")
            details.append("category_id is missing or blank")

        if _is_missing(row["product_name"]):
            codes.append("MISSING_PRODUCT_NAME")
            details.append("product_name is missing or blank")

        ok_price, unit_price = _parse_float(row["unit_price"])
        if not ok_price or unit_price is None:
            codes.append("INVALID_PRICE")
            details.append(f"Non-numeric unit_price={row['unit_price']!r}")
        elif unit_price < 0:
            codes.append("NEGATIVE_PRICE")
            details.append(f"Negative unit_price={unit_price}")

        if "cost_price" in columns:
            ok_cost, cost_price = _parse_float(row["cost_price"])
            if not ok_cost or cost_price is None:
                codes.append("INVALID_COST_PRICE")
                details.append(f"Non-numeric cost_price={row['cost_price']!r}")
            elif cost_price < 0:
                codes.append("NEGATIVE_COST_PRICE")
                details.append(f"Negative cost_price={cost_price}")

        status_val = row["status"]
        if _is_missing(status_val) or _normalized_enum(status_val) not in VALID_ENUMS["products"]["status"]:
            codes.append("INVALID_STATUS")
            details.append(f"Invalid product status={status_val!r}")

    elif name == "orders":
        if _is_missing(row["customer_id"]):
            codes.append("MISSING_CUSTOMER_ID")
            details.append("customer_id is missing or blank")

        ok_od, _ = _parse_timestamp(row["order_date"])
        if not ok_od:
            codes.append("INVALID_ORDER_DATE")
            details.append(f"Invalid order_date={row['order_date']!r}")

        status_val = row["status"]
        if _is_missing(status_val) or _normalized_enum(status_val) not in VALID_ENUMS["orders"]["status"]:
            codes.append("INVALID_STATUS")
            details.append(f"Invalid order status={status_val!r}")

        if "channel" in columns:
            ch_val = row["channel"]
            if _is_missing(ch_val) or _normalized_enum(ch_val) not in VALID_ENUMS["orders"]["channel"]:
                codes.append("INVALID_CHANNEL")
                details.append(f"Invalid channel={ch_val!r}")

        ok_total, order_total = _parse_float(row["order_total"])
        if not ok_total or order_total is None:
            codes.append("INVALID_ORDER_TOTAL")
            details.append(f"Non-numeric order_total={row['order_total']!r}")
        elif order_total < 0:
            codes.append("NEGATIVE_ORDER_TOTAL")
            details.append(f"Negative order_total={order_total}")

    elif name == "order_items":
        if _is_missing(row["order_id"]):
            codes.append("MISSING_ORDER_ID")
            details.append("order_id is missing or blank")

        if _is_missing(row["product_id"]):
            codes.append("MISSING_PRODUCT_ID")
            details.append("product_id is missing or blank")

        ok_qty, qty = _parse_int(row["quantity"])
        if not ok_qty or qty is None or qty <= 0:
            codes.append("INVALID_QUANTITY")
            details.append(f"Invalid quantity={row['quantity']!r} (must be integer > 0)")

        ok_price, unit_price = _parse_float(row["unit_price"])
        if not ok_price or unit_price is None:
            codes.append("INVALID_PRICE")
            details.append(f"Non-numeric unit_price={row['unit_price']!r}")
        elif unit_price < 0:
            codes.append("NEGATIVE_PRICE")
            details.append(f"Negative unit_price={unit_price}")

        ok_disc, discount = _parse_float(row["discount_amount"])
        if not ok_disc or discount is None:
            codes.append("INVALID_DISCOUNT")
            details.append(f"Non-numeric discount_amount={row['discount_amount']!r}")
        elif discount < 0:
            codes.append("NEGATIVE_DISCOUNT")
            details.append(f"Negative discount_amount={discount}")
        elif ok_qty and qty is not None and qty > 0 and ok_price and unit_price is not None and unit_price >= 0:
            gross = qty * unit_price
            if discount > gross:
                codes.append("DISCOUNT_EXCEEDS_GROSS")
                details.append(f"discount_amount={discount} exceeds gross={gross}")

    elif name == "payments":
        if _is_missing(row["order_id"]):
            codes.append("MISSING_ORDER_ID")
            details.append("order_id is missing or blank")

        ok_pd, _ = _parse_timestamp(row["payment_date"])
        if not ok_pd:
            codes.append("INVALID_PAYMENT_DATE")
            details.append(f"Invalid payment_date={row['payment_date']!r}")

        status_val = row["payment_status"]
        if (
            _is_missing(status_val)
            or _normalized_enum(status_val) not in VALID_ENUMS["payments"]["payment_status"]
        ):
            codes.append("INVALID_PAYMENT_STATUS")
            details.append(f"Invalid payment_status={status_val!r}")

        if "payment_method" in columns:
            method_val = row["payment_method"]
            if (
                _is_missing(method_val)
                or _normalized_enum(method_val) not in VALID_ENUMS["payments"]["payment_method"]
            ):
                codes.append("INVALID_PAYMENT_METHOD")
                details.append(f"Invalid payment_method={method_val!r}")

        ok_amt, amount = _parse_float(row["amount"])
        if not ok_amt or amount is None:
            codes.append("INVALID_AMOUNT")
            details.append(f"Non-numeric amount={row['amount']!r}")
        elif amount < 0:
            codes.append("NEGATIVE_AMOUNT")
            details.append(f"Negative amount={amount}")

    _validate_audit_timestamps(row, columns, codes, details)
    return codes, details


def split_valid_invalid(
    name: str,
    df: pd.DataFrame,
    *,
    check_duplicate_pk: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split `df` into `(valid_df, reject_df)` using row-level business rules and duplicate PK checks.

    `reject_df` contains all original columns plus `error_code` and `error_detail`.
    Guarantees `len(valid_df) + len(reject_df) == len(df)` without mutating `df`.
    """
    validate_schema(name, df)

    base_cols = list(df.columns)
    if df.empty:
        valid_empty = df.copy(deep=True).reset_index(drop=True)
        reject_empty = pd.DataFrame(columns=[*base_cols, "error_code", "error_detail"])
        return valid_empty, reject_empty

    dup_errors = find_duplicate_pk_errors(name, df) if check_duplicate_pk else {}
    columns_set = set(df.columns)

    valid_positions: list[int] = []
    reject_positions: list[int] = []
    reject_codes: list[str] = []
    reject_details: list[str] = []

    for pos in range(len(df)):
        row = df.iloc[pos]
        codes, details = _check_row(name, row, columns_set)
        if pos in dup_errors:
            dup_code, dup_detail = dup_errors[pos]
            codes.append(dup_code)
            details.append(dup_detail)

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
