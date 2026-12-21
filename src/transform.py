import re
import pandas as pd

ENUM_COLUMNS = {
    "status",
    "payment_status",
    "payment_method",
    "channel",
    "source_system",
}

TITLE_ENUM_COLUMNS = {
    "customer_segment",
}

NUMERIC_COLUMNS = {
    "unit_price",
    "cost_price",
    "order_total",
    "discount_amount",
    "amount",
    "quantity",
}

INTEGER_COLUMNS = {
    "quantity",
}

DATETIME_SUFFIXES = ("_at", "_date")
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"


def _normalize_column_name(col: str) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", str(col).strip().lower())
    return re.sub(r"_+", "_", cleaned).strip("_")


def _clean_text_series(series: pd.Series) -> pd.Series:
    def _clean_value(val):
        if pd.isna(val):
            return pd.NA
        text = re.sub(r"\s+", " ", str(val)).strip()
        return text if text != "" else pd.NA

    return series.map(_clean_value)


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize column names, strings, email/enums, numerics, and datetimes.

    Returns a new DataFrame without mutating the input DataFrame or source files.
    """
    out = df.copy(deep=True)
    out.columns = [_normalize_column_name(col) for col in out.columns]

    # 1. Clean all text/object columns
    for col in out.columns:
        if pd.api.types.is_object_dtype(out[col]) or pd.api.types.is_string_dtype(out[col]):
            out[col] = _clean_text_series(out[col])

    # 2. Email normalization
    if "email" in out.columns:
        out["email"] = out["email"].map(
            lambda v: v.lower() if pd.notna(v) else pd.NA
        )

    # 3. Enum normalization
    for col in ENUM_COLUMNS:
        if col in out.columns:
            out[col] = out[col].map(
                lambda v: re.sub(r"[\s\-]+", "_", str(v).strip().lower())
                if pd.notna(v)
                else pd.NA
            )

    for col in TITLE_ENUM_COLUMNS:
        if col in out.columns:
            out[col] = out[col].map(
                lambda v: str(v).strip().title() if pd.notna(v) else pd.NA
            )

    # 4. Numeric normalization
    for col in NUMERIC_COLUMNS:
        if col in out.columns:
            numeric_series = pd.to_numeric(out[col], errors="coerce")
            if col in INTEGER_COLUMNS:
                non_null = numeric_series.dropna()
                if len(non_null) == 0 or (non_null % 1 == 0).all():
                    out[col] = numeric_series.astype("Int64")
                else:
                    out[col] = numeric_series
            else:
                out[col] = numeric_series

    # 5. Datetime normalization (ISO 8601 -> Asia/Ho_Chi_Minh +07:00)
    for col in out.columns:
        if col.endswith(DATETIME_SUFFIXES):
            parsed = pd.to_datetime(out[col], errors="coerce", utc=True)
            out[col] = parsed.dt.tz_convert(DEFAULT_TIMEZONE)

    return out
