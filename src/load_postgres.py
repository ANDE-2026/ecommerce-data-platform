from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .database import engine
from .logger import get_logger

PK: dict[str, str] = {
    "customers": "customer_id",
    "products": "product_id",
    "orders": "order_id",
    "order_items": "order_item_id",
    "payments": "payment_id",
}

TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "customers": (
        "customer_id",
        "full_name",
        "email",
        "phone",
        "city",
        "customer_segment",
        "status",
        "source_system",
        "created_at",
        "updated_at",
    ),
    "products": (
        "product_id",
        "category_id",
        "product_name",
        "unit_price",
        "cost_price",
        "status",
        "source_system",
        "created_at",
        "updated_at",
    ),
    "orders": (
        "order_id",
        "customer_id",
        "order_date",
        "status",
        "shipping_city",
        "channel",
        "order_total",
        "source_system",
        "created_at",
        "updated_at",
    ),
    "order_items": (
        "order_item_id",
        "order_id",
        "product_id",
        "quantity",
        "unit_price",
        "discount_amount",
        "source_system",
        "created_at",
        "updated_at",
    ),
    "payments": (
        "payment_id",
        "order_id",
        "payment_date",
        "payment_method",
        "payment_status",
        "amount",
        "source_system",
        "created_at",
        "updated_at",
    ),
}

logger = get_logger("pipeline")


def _to_db_value(value: Any) -> Any:
    """Convert pandas/numpy scalar types to native Python values safe for psycopg."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def _build_upsert_sql(
    table_name: str,
    pk_col: str,
    columns: list[str],
    row_count: int,
) -> str:
    """Build parameterized multi-row INSERT ... ON CONFLICT DO UPDATE SQL."""
    col_list = ", ".join(columns)
    row_placeholders = [
        "(" + ", ".join(f":r{row_idx}_{col}" for col in columns) + ")"
        for row_idx in range(row_count)
    ]
    values_clause = ",\n        ".join(row_placeholders)

    update_assignments = [
        f"{col} = EXCLUDED.{col}" for col in columns if col != pk_col
    ]
    if "ingested_at" not in columns:
        update_assignments.append("ingested_at = now()")

    update_clause = ",\n        ".join(update_assignments)
    return (
        f"INSERT INTO core.{table_name} ({col_list})\n"
        f"VALUES\n        {values_clause}\n"
        f"ON CONFLICT ({pk_col}) DO UPDATE SET\n        {update_clause}\n"
        f"RETURNING (xmax = 0) AS is_inserted"
    )


def upsert_dataframe(
    name: str,
    df: pd.DataFrame,
    *,
    conn: Connection | None = None,
    chunk_size: int = 500,
) -> dict[str, Any]:
    """Upsert a DataFrame into core.<name> using INSERT ... ON CONFLICT DO UPDATE.

    Returns inserted/updated statistics using PostgreSQL's (xmax = 0) idiom.
    """
    if name not in PK:
        supported = ", ".join(PK.keys())
        raise ValueError(f"Unsupported target table '{name}'. Supported: {supported}")
    if chunk_size < 1:
        raise ValueError("chunk_size must be at least 1")

    pk_col = PK[name]
    if df is None or df.empty:
        return {
            "table": f"core.{name}",
            "pk": pk_col,
            "input_rows": 0,
            "deduped_rows": 0,
            "inserted": 0,
            "updated": 0,
        }

    if pk_col not in df.columns:
        raise ValueError(f"DataFrame for core.{name} is missing primary key column '{pk_col}'")

    allowed_cols = set(TABLE_COLUMNS[name]) | {"ingested_at"}
    ordered_cols = [col for col in TABLE_COLUMNS[name] if col in df.columns]
    if "ingested_at" in df.columns:
        ordered_cols.append("ingested_at")

    extra_cols = [col for col in df.columns if col not in allowed_cols]
    if extra_cols:
        logger.warning(
            "Ignoring non-schema columns for core.%s: %s",
            name,
            ", ".join(extra_cols),
        )

    input_rows = len(df)
    work_df = df[ordered_cols].copy()
    if work_df[pk_col].isna().any():
        raise ValueError(f"DataFrame for core.{name} contains null primary key values in '{pk_col}'")

    # Collapse duplicate PKs within the same batch (keep latest row) to prevent
    # PostgreSQL CardinalityViolation during multi-row ON CONFLICT DO UPDATE.
    if "updated_at" in work_df.columns:
        work_df = work_df.sort_values(by=["updated_at"], kind="mergesort", na_position="first")
    deduped_df = work_df.drop_duplicates(subset=[pk_col], keep="last")
    deduped_rows = len(deduped_df)
    if deduped_rows < input_rows:
        logger.warning(
            "Collapsed %d duplicate PK row(s) in incoming batch for core.%s before upsert",
            input_rows - deduped_rows,
            name,
        )

    records = deduped_df.to_dict(orient="records")

    def _execute_chunks(connection: Connection) -> tuple[int, int]:
        total_inserted = 0
        total_updated = 0
        for start in range(0, len(records), chunk_size):
            batch = records[start : start + chunk_size]
            sql = _build_upsert_sql(name, pk_col, ordered_cols, len(batch))
            params: dict[str, Any] = {}
            for row_idx, row in enumerate(batch):
                for col in ordered_cols:
                    params[f"r{row_idx}_{col}"] = _to_db_value(row[col])

            flags = connection.execute(text(sql), params).scalars().all()
            batch_inserted = sum(1 for is_ins in flags if is_ins)
            batch_updated = len(flags) - batch_inserted
            total_inserted += batch_inserted
            total_updated += batch_updated
        return total_inserted, total_updated

    if conn is not None:
        inserted, updated = _execute_chunks(conn)
    else:
        with engine.begin() as tx_conn:
            inserted, updated = _execute_chunks(tx_conn)

    stats = {
        "table": f"core.{name}",
        "pk": pk_col,
        "input_rows": input_rows,
        "deduped_rows": deduped_rows,
        "inserted": inserted,
        "updated": updated,
    }
    logger.info(
        "Upserted core.%s: input=%d, deduped=%d, inserted=%d, updated=%d",
        name,
        input_rows,
        deduped_rows,
        inserted,
        updated,
    )
    return stats


def get_core_row_counts(conn: Connection | None = None) -> dict[str, int]:
    """Return current row counts for all core OLTP tables managed by the pipeline."""
    def _query(connection: Connection) -> dict[str, int]:
        counts: dict[str, int] = {}
        for table_name in PK:
            counts[table_name] = int(
                connection.execute(text(f"SELECT COUNT(*) FROM core.{table_name}")).scalar_one()
            )
        return counts

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)


def verify_no_duplicate_pks(conn: Connection | None = None) -> dict[str, dict[str, Any]]:
    """Check COUNT(*) vs COUNT(DISTINCT pk) for every core table."""
    def _query(connection: Connection) -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        for table_name, pk_col in PK.items():
            row = connection.execute(
                text(
                    f"SELECT COUNT(*) AS total_rows, COUNT(DISTINCT {pk_col}) AS distinct_pks "
                    f"FROM core.{table_name}"
                )
            ).mappings().one()
            total_rows = int(row["total_rows"])
            distinct_pks = int(row["distinct_pks"])
            results[table_name] = {
                "pk": pk_col,
                "total_rows": total_rows,
                "distinct_pks": distinct_pks,
                "duplicate_pks": total_rows - distinct_pks,
            }
        return results

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)
