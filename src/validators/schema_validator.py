from __future__ import annotations

import pandas as pd

REQUIRED: dict[str, list[str]] = {
    "customers": ["customer_id", "full_name", "email", "status"],
    "products": ["product_id", "category_id", "product_name", "unit_price", "status"],
    "orders": ["order_id", "customer_id", "order_date", "status", "order_total"],
    "order_items": [
        "order_item_id",
        "order_id",
        "product_id",
        "quantity",
        "unit_price",
        "discount_amount",
    ],
    "payments": ["payment_id", "order_id", "payment_date", "payment_status", "amount"],
}


def validate_schema(name: str, df: pd.DataFrame) -> bool:
    """Validate that dataset `df` contains all required columns for `name`.

    Raises ValueError with dataset name and column details if validation fails.
    """
    if name not in REQUIRED:
        supported = ", ".join(REQUIRED.keys())
        raise ValueError(f"Unknown dataset '{name}'. Supported datasets: {supported}")
    if df is None or not isinstance(df, pd.DataFrame):
        raise ValueError(f"Dataset '{name}' must be a pandas DataFrame")

    dup_cols = df.columns[df.columns.duplicated()].tolist()
    if dup_cols:
        raise ValueError(
            f"Dataset '{name}' contains duplicate column(s): {', '.join(map(str, dup_cols))}"
        )

    missing = [col for col in REQUIRED[name] if col not in df.columns]
    if missing:
        raise ValueError(
            f"Dataset '{name}' is missing required column(s): {', '.join(missing)}"
        )

    return True
