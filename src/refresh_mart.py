from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from .config import SETTINGS
from .database import engine
from .logger import get_logger

DEFAULT_MART_SQL_PATH = SETTINGS.root / "sql" / "student" / "04_data_mart.sql"

MART_TABLES: tuple[str, ...] = (
    "dim_date",
    "dim_customer",
    "dim_product",
    "dim_payment_method",
    "dim_order_status",
    "fact_sales",
)

_EXECUTABLE_PREFIXES = ("CREATE", "INSERT", "WITH")

logger = get_logger("pipeline")


def _to_native_number(value: Any, *, as_int: bool = False) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return int(value) if as_int else float(value)
    if as_int:
        return int(value)
    if isinstance(value, (int, float)):
        return value
    return float(value)


def _strip_comments_and_split(sql_text: str) -> list[str]:
    """Strip SQL comments safely (respecting string literals) and split on ';'."""
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql_text)
    in_single_quote = False

    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""

        if in_single_quote:
            buf.append(ch)
            if ch == "'" and nxt == "'":
                buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_single_quote = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            # Skip until newline
            while i < n and sql_text[i] != "\n":
                i += 1
            continue

        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (sql_text[i] == "*" and sql_text[i + 1] == "/"):
                i += 1
            i += 2
            continue

        if ch == "'":
            in_single_quote = True
            buf.append(ch)
            i += 1
            continue

        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf.clear()
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def extract_load_statements(sql_text: str) -> list[str]:
    """Extract PHẦN 2 (DDL) and PHẦN 3 (idempotent load) statements from 04_data_mart.sql."""
    marker = "-- PHẦN 4:"
    load_section = sql_text.split(marker, maxsplit=1)[0]
    raw_statements = _strip_comments_and_split(load_section)

    executable: list[str] = []
    for stmt in raw_statements:
        first_token = stmt.lstrip().split(None, 1)[0].upper()
        if first_token in _EXECUTABLE_PREFIXES:
            executable.append(stmt)

    if not executable:
        raise ValueError("No executable DDL/DML statements extracted from Data Mart SQL")
    return executable


def get_mart_row_counts(conn: Connection | None = None) -> dict[str, int]:
    """Return row counts for all tables in schema `mart`, or `{}` if not yet created."""

    def _query(connection: Connection) -> dict[str, int]:
        exists = connection.execute(text("SELECT to_regclass('mart.fact_sales')")).scalar_one()
        if exists is None:
            return {}
        counts: dict[str, int] = {}
        for table_name in MART_TABLES:
            counts[table_name] = int(
                connection.execute(text(f"SELECT COUNT(*) FROM mart.{table_name}")).scalar_one()
            )
        return counts

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)


def get_mart_kpis(conn: Connection | None = None) -> dict[str, Any] | None:
    """Measure KPI 1 (Completed Orders summary) directly from `mart.*`."""
    sql = text(
        """
        SELECT
            COUNT(DISTINCT fs.order_id)                             AS total_completed_orders,
            COUNT(DISTINCT fs.customer_key)                         AS active_customers,
            COALESCE(SUM(fs.quantity), 0)                           AS total_units_sold,
            ROUND(COALESCE(SUM(fs.gross_amount), 0), 2)             AS gross_revenue,
            ROUND(COALESCE(SUM(fs.discount_amount), 0), 2)          AS total_discount,
            ROUND(COALESCE(SUM(fs.net_revenue), 0), 2)              AS total_net_revenue,
            ROUND(COALESCE(SUM(fs.cogs_amount), 0), 2)              AS total_cogs,
            ROUND(COALESCE(SUM(fs.gross_profit), 0), 2)             AS total_gross_profit,
            ROUND(SUM(fs.gross_profit) * 100.0 / NULLIF(SUM(fs.net_revenue), 0), 2) AS gross_margin_pct,
            ROUND(SUM(fs.net_revenue) / NULLIF(COUNT(DISTINCT fs.order_id), 0), 2)  AS aov
        FROM mart.fact_sales fs
        JOIN mart.dim_order_status dos
          ON dos.order_status_key = fs.order_status_key
        WHERE dos.is_revenue_recognized = TRUE
        """
    )

    def _query(connection: Connection) -> dict[str, Any] | None:
        exists = connection.execute(text("SELECT to_regclass('mart.fact_sales')")).scalar_one()
        if exists is None:
            return None
        row = connection.execute(sql).mappings().one()
        return {
            "total_completed_orders": _to_native_number(row["total_completed_orders"], as_int=True) or 0,
            "active_customers": _to_native_number(row["active_customers"], as_int=True) or 0,
            "total_units_sold": _to_native_number(row["total_units_sold"], as_int=True) or 0,
            "gross_revenue": _to_native_number(row["gross_revenue"]) or 0.0,
            "total_discount": _to_native_number(row["total_discount"]) or 0.0,
            "total_net_revenue": _to_native_number(row["total_net_revenue"]) or 0.0,
            "total_cogs": _to_native_number(row["total_cogs"]) or 0.0,
            "total_gross_profit": _to_native_number(row["total_gross_profit"]) or 0.0,
            "gross_margin_pct": _to_native_number(row["gross_margin_pct"]),
            "aov": _to_native_number(row["aov"]),
        }

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)


def reconcile_core_and_mart(conn: Connection | None = None) -> dict[str, Any]:
    """Run core <-> mart reconciliation checks matching PHẦN 5 of 04_data_mart.sql."""
    recon_1_sql = text(
        """
        WITH oltp AS (
            SELECT
                COUNT(*)                         AS item_rows,
                COUNT(DISTINCT oi.order_id)      AS distinct_orders,
                COUNT(DISTINCT o.customer_id)    AS distinct_customers,
                COUNT(DISTINCT oi.product_id)    AS distinct_products
            FROM core.order_items oi
            JOIN core.orders o ON o.order_id = oi.order_id
        ),
        dm AS (
            SELECT
                COUNT(*)                         AS item_rows,
                COUNT(DISTINCT order_id)         AS distinct_orders,
                COUNT(DISTINCT customer_key)     AS distinct_customers,
                COUNT(DISTINCT product_key)      AS distinct_products
            FROM mart.fact_sales
        )
        SELECT
            oltp.item_rows,
            dm.item_rows                         AS mart_item_rows,
            oltp.distinct_orders                 AS oltp_orders,
            dm.distinct_orders                   AS mart_orders,
            oltp.distinct_customers              AS oltp_customers,
            dm.distinct_customers                AS mart_customers,
            oltp.distinct_products               AS oltp_products,
            dm.distinct_products                 AS mart_products,
            CASE
                WHEN oltp.item_rows = dm.item_rows
                 AND oltp.distinct_orders = dm.distinct_orders
                 AND oltp.distinct_customers = dm.distinct_customers
                 AND oltp.distinct_products = dm.distinct_products
                THEN 'PASS'
                ELSE 'FAIL'
            END AS status
        FROM oltp, dm
        """
    )

    recon_2_sql = text(
        """
        WITH oltp AS (
            SELECT
                COALESCE(SUM(oi.quantity), 0)                                                        AS total_qty,
                COALESCE(SUM(oi.quantity * oi.unit_price), 0)::numeric(14,2)                         AS gross_amount,
                COALESCE(SUM(oi.discount_amount), 0)::numeric(14,2)                                  AS discount_amount,
                COALESCE(SUM(oi.quantity * oi.unit_price - oi.discount_amount), 0)::numeric(14,2)    AS net_revenue,
                COALESCE(SUM(oi.quantity * p.cost_price), 0)::numeric(14,2)                          AS cogs_amount,
                COALESCE(SUM((oi.quantity * oi.unit_price - oi.discount_amount)
                    - (oi.quantity * p.cost_price)), 0)::numeric(14,2)                               AS gross_profit
            FROM core.order_items oi
            JOIN core.products p ON p.product_id = oi.product_id
        ),
        dm AS (
            SELECT
                COALESCE(SUM(quantity), 0)                    AS total_qty,
                COALESCE(SUM(gross_amount), 0)::numeric(14,2) AS gross_amount,
                COALESCE(SUM(discount_amount), 0)::numeric(14,2) AS discount_amount,
                COALESCE(SUM(net_revenue), 0)::numeric(14,2)  AS net_revenue,
                COALESCE(SUM(cogs_amount), 0)::numeric(14,2)  AS cogs_amount,
                COALESCE(SUM(gross_profit), 0)::numeric(14,2) AS gross_profit
            FROM mart.fact_sales
        )
        SELECT
            oltp.net_revenue AS oltp_net_revenue,
            dm.net_revenue   AS mart_net_revenue,
            (dm.net_revenue - oltp.net_revenue) AS diff_net_revenue,
            CASE
                WHEN oltp.total_qty = dm.total_qty
                 AND oltp.gross_amount = dm.gross_amount
                 AND oltp.discount_amount = dm.discount_amount
                 AND oltp.net_revenue = dm.net_revenue
                 AND oltp.cogs_amount = dm.cogs_amount
                 AND oltp.gross_profit = dm.gross_profit
                THEN 'PASS'
                ELSE 'FAIL'
            END AS status
        FROM oltp, dm
        """
    )

    recon_3_sql = text(
        """
        WITH oltp_completed AS (
            SELECT
                COUNT(*)                                     AS completed_orders,
                COALESCE(SUM(order_total), 0)::numeric(14,2) AS completed_revenue
            FROM core.orders
            WHERE status = 'completed'
        ),
        dm_completed AS (
            SELECT
                COUNT(DISTINCT fs.order_id)                       AS completed_orders,
                COALESCE(SUM(fs.net_revenue), 0)::numeric(14,2)   AS completed_revenue
            FROM mart.fact_sales fs
            JOIN mart.dim_order_status dos
              ON dos.order_status_key = fs.order_status_key
            WHERE dos.is_revenue_recognized = TRUE
        )
        SELECT
            oc.completed_orders  AS oltp_completed_orders,
            dc.completed_orders  AS mart_completed_orders,
            oc.completed_revenue AS oltp_order_total_sum,
            dc.completed_revenue AS mart_net_revenue_sum,
            (dc.completed_revenue - oc.completed_revenue) AS diff_revenue,
            CASE
                WHEN oc.completed_orders = dc.completed_orders
                 AND oc.completed_revenue = dc.completed_revenue
                THEN 'PASS'
                ELSE 'FAIL'
            END AS status
        FROM oltp_completed oc, dm_completed dc
        """
    )

    def _query(connection: Connection) -> dict[str, Any]:
        r1 = dict(connection.execute(recon_1_sql).mappings().one())
        r2 = dict(connection.execute(recon_2_sql).mappings().one())
        r3 = dict(connection.execute(recon_3_sql).mappings().one())

        checks = {
            "RECON_1_ROW_AND_ENTITY_COUNTS": {
                "oltp_item_rows": _to_native_number(r1["item_rows"], as_int=True),
                "mart_item_rows": _to_native_number(r1["mart_item_rows"], as_int=True),
                "oltp_orders": _to_native_number(r1["oltp_orders"], as_int=True),
                "mart_orders": _to_native_number(r1["mart_orders"], as_int=True),
                "oltp_customers": _to_native_number(r1["oltp_customers"], as_int=True),
                "mart_customers": _to_native_number(r1["mart_customers"], as_int=True),
                "oltp_products": _to_native_number(r1["oltp_products"], as_int=True),
                "mart_products": _to_native_number(r1["mart_products"], as_int=True),
                "status": r1["status"],
            },
            "RECON_2_TOTAL_FINANCIALS": {
                "oltp_net_revenue": _to_native_number(r2["oltp_net_revenue"]),
                "mart_net_revenue": _to_native_number(r2["mart_net_revenue"]),
                "diff_net_revenue": _to_native_number(r2["diff_net_revenue"]),
                "status": r2["status"],
            },
            "RECON_3_COMPLETED_REVENUE": {
                "oltp_completed_orders": _to_native_number(r3["oltp_completed_orders"], as_int=True),
                "mart_completed_orders": _to_native_number(r3["mart_completed_orders"], as_int=True),
                "oltp_order_total_sum": _to_native_number(r3["oltp_order_total_sum"]),
                "mart_net_revenue_sum": _to_native_number(r3["mart_net_revenue_sum"]),
                "diff_revenue": _to_native_number(r3["diff_revenue"]),
                "status": r3["status"],
            },
        }
        all_passed = all(c["status"] == "PASS" for c in checks.values())
        return {"checks": checks, "all_passed": all_passed}

    if conn is not None:
        return _query(conn)
    with engine.connect() as connection:
        return _query(connection)


def refresh(
    sql_path: Path | str | None = None,
    *,
    conn: Connection | None = None,
    verify_reconciliation: bool = True,
) -> dict[str, Any]:
    """Refresh Data Mart using Session 4 SQL, measuring before/after KPIs and reconciliation."""
    target_sql_path = Path(sql_path) if sql_path is not None else DEFAULT_MART_SQL_PATH
    if not target_sql_path.exists():
        raise FileNotFoundError(f"Data Mart SQL file not found: {target_sql_path}")

    sql_text = target_sql_path.read_text(encoding="utf-8")
    statements = extract_load_statements(sql_text)

    def _run_with_conn(connection: Connection, *, is_external: bool) -> dict[str, Any]:
        mart_counts_before = get_mart_row_counts(conn=connection)
        kpis_before = get_mart_kpis(conn=connection)

        logger.info(
            "Starting Data Mart refresh using %s (%d statements) | counts_before=%s | kpis_before=%s",
            target_sql_path,
            len(statements),
            mart_counts_before,
            kpis_before,
        )

        if is_external:
            for stmt in statements:
                connection.execute(text(stmt))
        else:
            with engine.begin() as tx_conn:
                for stmt in statements:
                    tx_conn.execute(text(stmt))

        mart_counts_after = get_mart_row_counts(conn=connection)
        kpis_after = get_mart_kpis(conn=connection)
        reconciliation = reconcile_core_and_mart(conn=connection)

        logger.info(
            "Completed Data Mart refresh | counts_after=%s | kpis_after=%s | reconciliation_passed=%s",
            mart_counts_after,
            kpis_after,
            reconciliation["all_passed"],
        )

        if verify_reconciliation and not reconciliation["all_passed"]:
            raise RuntimeError(f"CORE <-> MART reconciliation failed: {reconciliation}")

        return {
            "sql_path": str(target_sql_path),
            "statements_executed": len(statements),
            "mart_counts_before": mart_counts_before,
            "mart_counts_after": mart_counts_after,
            "kpis_before": kpis_before,
            "kpis_after": kpis_after,
            "reconciliation": reconciliation,
        }

    if conn is not None:
        return _run_with_conn(conn, is_external=True)

    with engine.connect() as read_conn:
        mart_counts_before = get_mart_row_counts(conn=read_conn)
        kpis_before = get_mart_kpis(conn=read_conn)

    logger.info(
        "Starting Data Mart refresh using %s (%d statements) | counts_before=%s | kpis_before=%s",
        target_sql_path,
        len(statements),
        mart_counts_before,
        kpis_before,
    )

    with engine.begin() as tx_conn:
        for stmt in statements:
            tx_conn.execute(text(stmt))

    with engine.connect() as verify_conn:
        mart_counts_after = get_mart_row_counts(conn=verify_conn)
        kpis_after = get_mart_kpis(conn=verify_conn)
        reconciliation = reconcile_core_and_mart(conn=verify_conn)

    logger.info(
        "Completed Data Mart refresh | counts_after=%s | kpis_after=%s | reconciliation_passed=%s",
        mart_counts_after,
        kpis_after,
        reconciliation["all_passed"],
    )

    if verify_reconciliation and not reconciliation["all_passed"]:
        raise RuntimeError(f"CORE <-> MART reconciliation failed: {reconciliation}")

    return {
        "sql_path": str(target_sql_path),
        "statements_executed": len(statements),
        "mart_counts_before": mart_counts_before,
        "mart_counts_after": mart_counts_after,
        "kpis_before": kpis_before,
        "kpis_after": kpis_after,
        "reconciliation": reconciliation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh Sales Data Mart using Session 4 SQL")
    parser.add_argument(
        "--sql-path",
        default=str(DEFAULT_MART_SQL_PATH),
        help="Path to 04_data_mart.sql",
    )
    parser.add_argument(
        "--skip-reconciliation",
        action="store_true",
        help="Do not fail if reconciliation checks fail",
    )
    args = parser.parse_args()

    result = refresh(
        sql_path=args.sql_path,
        verify_reconciliation=not args.skip_reconciliation,
    )
    print(f"Executed {result['statements_executed']} SQL statements from {result['sql_path']}")
    print("Mart counts before:", result["mart_counts_before"])
    print("Mart counts after :", result["mart_counts_after"])
    print("KPIs before       :", result["kpis_before"])
    print("KPIs after        :", result["kpis_after"])
    for name, check in result["reconciliation"]["checks"].items():
        print(f"Recon {name}: {check['status']} ({check})")


if __name__ == "__main__":
    main()
