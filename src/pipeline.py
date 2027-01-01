"""Buổi 8 - End-to-End Daily Pipeline Orchestration.

Architecture:
FILE/API -> RAW -> NORMALIZE -> VALIDATE -> REJECT/VALID -> UPSERT CORE
-> DQ REPORT -> CHECKPOINT -> REFRESH MART
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

from . import refresh_mart
from .api_client import (
    DATASET_ORDER,
    check_health,
    fetch_all_pages_with_metadata,
    generate_run_id,
)
from .checkpoint import (
    compute_max_updated_at,
    get_dataset_watermark,
    load_pipeline_state,
    save_pipeline_state,
)
from .config import SETTINGS
from .database import ping
from .extract_files import DATASET_FILES, read_dataset
from .load_postgres import (
    PK,
    TABLE_COLUMNS,
    get_core_row_counts,
    upsert_dataframe,
    verify_no_duplicate_pks,
)
from .logger import get_logger
from .quality_report import build_report
from .transform import normalize
from .validators import (
    load_reference_context,
    split_cross_table_invalid,
    split_valid_invalid,
    validate_schema,
)

FILE_DATASETS_IN_BOTH: frozenset[str] = frozenset({"customers", "products"})
API_DATASETS_IN_BOTH: frozenset[str] = frozenset({"orders", "order_items", "payments"})
VALID_SOURCES: frozenset[str] = frozenset({"file", "api", "both"})

logger = get_logger("pipeline")


def resolve_dataset_sources(source: str) -> dict[str, str]:
    """Map each dataset in DATASET_ORDER to 'file' or 'api' based on source mode."""
    mode = str(source).strip().lower()
    if mode not in VALID_SOURCES:
        supported = ", ".join(sorted(VALID_SOURCES))
        raise ValueError(f"Unsupported source '{source}'. Supported: {supported}")

    if mode == "file":
        return {ds: "file" for ds in DATASET_ORDER}
    if mode == "api":
        return {ds: "api" for ds in DATASET_ORDER}
    return {
        ds: ("file" if ds in FILE_DATASETS_IN_BOTH else "api")
        for ds in DATASET_ORDER
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _count_error_codes(reject_df: pd.DataFrame) -> dict[str, int]:
    counts: Counter[str] = Counter()
    if reject_df is None or reject_df.empty or "error_code" not in reject_df.columns:
        return {}
    for raw_code in reject_df["error_code"].dropna():
        for code in str(raw_code).split(";"):
            code = code.strip()
            if code:
                counts[code] += 1
    return dict(sorted(counts.items()))


def _allocate_run_id(source: str, raw_root: Path) -> str:
    base = generate_run_id(f"daily_{source}")
    candidate = base
    suffix = 1
    while (raw_root / candidate).exists():
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _format_rel_path(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return str(path.relative_to(SETTINGS.root))
    except ValueError:
        return str(path)


def run(
    input_dir: Path | str = Path("data/incremental/day_2026-07-01"),
    source: str = "file",
    refresh: bool = False,
    *,
    run_id: str | None = None,
    use_watermark: bool = True,
    updated_after: str | None = None,
    page_size: int = 100,
    timeout: float = 10.0,
    max_retries: int = 3,
    raw_dir: Path | str | None = None,
    reject_dir: Path | str | None = None,
    report_dir: Path | str | None = None,
    metadata_dir: Path | str | None = None,
    upsert: bool = True,
    save_checkpoint: bool = True,
    reference_ids: dict[str, set[str]] | None = None,
    order_dates: dict[str, pd.Timestamp] | None = None,
) -> dict[str, Any]:
    """Run end-to-end daily pipeline across file/api/both with DQ, checkpoint, and optional Mart refresh."""
    dataset_sources = resolve_dataset_sources(source)
    uses_api = any(ds_src == "api" for ds_src in dataset_sources.values())
    needs_db = bool(upsert or refresh or reference_ids is None or order_dates is None)

    required_fields: list[str] = []
    if uses_api:
        required_fields.extend(["api_url", "api_key"])
    if needs_db:
        required_fields.append("database_url")
    if required_fields:
        SETTINGS.validate_required(*required_fields)

    batch_dir = Path(input_dir)
    raw_root = Path(raw_dir) if raw_dir is not None else SETTINGS.raw_dir
    reject_root = Path(reject_dir) if reject_dir is not None else SETTINGS.reject_dir
    out_report_dir = Path(report_dir) if report_dir is not None else SETTINGS.report_dir

    effective_run_id = run_id or _allocate_run_id(source, raw_root)

    logger.info(
        "Starting Session 8 daily pipeline run_id=%s | source=%s | input_dir=%s | refresh=%s | use_watermark=%s | upsert=%s",
        effective_run_id,
        source,
        batch_dir,
        refresh,
        use_watermark,
        upsert,
    )
    logger.info("Loaded config: %s", json.dumps(SETTINGS.safe_summary(), ensure_ascii=False))

    health: dict[str, Any] | None = None
    if uses_api:
        health = check_health(timeout=timeout, max_retries=max_retries)
    if needs_db:
        db_ok = ping()
        logger.info("Database ping succeeded: %s", db_ok)

    previous_state = load_pipeline_state(metadata_dir)

    if reference_ids is None or order_dates is None:
        db_refs, db_order_dates = load_reference_context()
        active_refs = {k: set(v) for k, v in db_refs.items()}
        active_order_dates = dict(db_order_dates)
        if reference_ids is not None:
            for k, v in reference_ids.items():
                active_refs[k] = set(v)
        if order_dates is not None:
            active_order_dates.update(order_dates)
    else:
        active_refs = {k: set(v) for k, v in reference_ids.items()}
        active_order_dates = dict(order_dates)

    counts_before = get_core_row_counts() if upsert else None

    file_datasets = [ds for ds in DATASET_ORDER if dataset_sources[ds] == "file"]
    hashes_before = {
        ds: _sha256_file(batch_dir / DATASET_FILES[ds])
        for ds in file_datasets
        if (batch_dir / DATASET_FILES[ds]).exists()
    }

    dataset_stats: list[dict[str, Any]] = []
    dataset_details: dict[str, dict[str, Any]] = {}
    checkpoint_results: dict[str, dict[str, Any]] = {}

    for dataset in DATASET_ORDER:
        ds_source = dataset_sources[dataset]
        raw_path: Path | None = None
        pages_fetched = 0
        effective_updated_after: str | None = None

        if ds_source == "file":
            endpoint = DATASET_FILES[dataset]
            raw_df = read_dataset(batch_dir / endpoint)
            records_fetched = len(raw_df)
        else:
            effective_updated_after = updated_after
            if effective_updated_after is None and use_watermark:
                effective_updated_after = get_dataset_watermark(previous_state, dataset)

            fetch_meta = fetch_all_pages_with_metadata(
                dataset,
                updated_after=effective_updated_after,
                page_size=page_size,
                timeout=timeout,
                max_retries=max_retries,
                run_id=effective_run_id,
                raw_dir=raw_root,
            )
            raw_records = fetch_meta["records"]
            raw_path = fetch_meta["raw_path"]
            pages_fetched = int(fetch_meta["pages_fetched"])
            records_fetched = len(raw_records)
            endpoint = str(fetch_meta["endpoint"])

            if raw_records:
                raw_df = pd.DataFrame(raw_records)
            else:
                raw_df = pd.DataFrame(columns=list(TABLE_COLUMNS[dataset]))

        input_rows = len(raw_df)

        # 1. Schema validation
        validate_schema(dataset, raw_df)

        # 2. Row-level business rules + conflicting duplicate PK quarantine
        valid_biz_raw, reject_biz = split_valid_invalid(dataset, raw_df)

        # 3. Normalize valid rows in-memory
        valid_biz_norm = (
            normalize(valid_biz_raw) if not valid_biz_raw.empty else valid_biz_raw.copy()
        )

        # 4. Cross-table referential integrity + payment chronology
        valid_final, reject_int = split_cross_table_invalid(
            dataset,
            valid_biz_norm,
            reference_ids=active_refs,
            order_dates=active_order_dates,
        )

        # 5. Quarantine rejected rows (if any)
        reject_frames = [df for df in (reject_biz, reject_int) if not df.empty]
        if reject_frames:
            reject_all = pd.concat(reject_frames, ignore_index=True)
        else:
            reject_all = pd.DataFrame(columns=[*raw_df.columns, "error_code", "error_detail"])

        valid_rows = len(valid_final)
        rejected_rows = len(reject_all)
        if input_rows != valid_rows + rejected_rows:
            raise RuntimeError(
                f"Split invariant failed for '{dataset}': "
                f"{input_rows} != {valid_rows} + {rejected_rows}"
            )

        reject_file: Path | None = None
        if rejected_rows > 0:
            reject_run_dir = reject_root / effective_run_id
            reject_run_dir.mkdir(parents=True, exist_ok=True)
            reject_file = reject_run_dir / f"{dataset}_reject.csv"
            reject_all.to_csv(reject_file, index=False)

        # 6. Extend in-memory references with valid records for downstream tables
        pk_col = PK[dataset]
        if not valid_final.empty:
            active_refs.setdefault(dataset, set()).update(
                str(v).strip() for v in valid_final[pk_col].dropna()
            )
            if dataset == "orders" and "order_date" in valid_final.columns:
                for _, row in valid_final[[pk_col, "order_date"]].iterrows():
                    ts = pd.to_datetime(row["order_date"], errors="coerce", utc=True)
                    if pd.notna(ts):
                        active_order_dates[str(row[pk_col]).strip()] = ts

        # 7. Upsert ONLY valid rows into PostgreSQL core.<dataset>
        upsert_stats = upsert_dataframe(dataset, valid_final) if upsert else None
        max_updated_at = compute_max_updated_at(valid_final)

        error_breakdown = _count_error_codes(reject_all)
        rel_raw = _format_rel_path(raw_path)

        dataset_stats.append(
            {
                "dataset": dataset,
                "source": ds_source,
                "input_rows": input_rows,
                "valid_rows": valid_rows,
                "rejected_rows": rejected_rows,
                "error_breakdown": error_breakdown,
            }
        )
        dataset_details[dataset] = {
            "source": ds_source,
            "endpoint": endpoint,
            "updated_after_used": effective_updated_after,
            "pages_fetched": pages_fetched,
            "records_fetched": records_fetched,
            "input_rows": input_rows,
            "valid_rows": valid_rows,
            "rejected_rows": rejected_rows,
            "business_rejected": len(reject_biz),
            "integrity_rejected": len(reject_int),
            "error_breakdown": error_breakdown,
            "raw_artifact": rel_raw,
            "reject_file": str(reject_file) if reject_file else None,
            "upsert": upsert_stats,
            "max_updated_at": max_updated_at,
        }
        checkpoint_results[dataset] = {
            "source": ds_source,
            "endpoint": endpoint,
            "pk": pk_col,
            "pages_fetched": pages_fetched,
            "records_fetched": records_fetched,
            "valid_rows": valid_rows,
            "rejected_rows": rejected_rows,
            "inserted": upsert_stats["inserted"] if upsert_stats else 0,
            "updated": upsert_stats["updated"] if upsert_stats else 0,
            "max_updated_at": max_updated_at,
            "raw_artifact": rel_raw,
        }
        logger.info(
            "Pipeline '%s' [%s]: input=%d, valid=%d, rejected=%d, inserted=%d, updated=%d, errors=%s",
            dataset,
            ds_source,
            input_rows,
            valid_rows,
            rejected_rows,
            upsert_stats["inserted"] if upsert_stats else 0,
            upsert_stats["updated"] if upsert_stats else 0,
            error_breakdown,
        )

    hashes_after = {
        ds: _sha256_file(batch_dir / DATASET_FILES[ds])
        for ds in file_datasets
        if (batch_dir / DATASET_FILES[ds]).exists()
    }
    raw_unchanged = hashes_before == hashes_after
    if not raw_unchanged:
        raise RuntimeError("RAW file inputs were modified during pipeline execution!")

    counts_after: dict[str, int] | None = None
    pk_verification: dict[str, dict[str, Any]] | None = None
    if upsert:
        counts_after = get_core_row_counts()
        pk_verification = verify_no_duplicate_pks()
        dup_tables = [
            tbl for tbl, info in pk_verification.items() if info["duplicate_pks"] != 0
        ]
        if dup_tables:
            raise RuntimeError(f"Duplicate PKs detected in core tables: {dup_tables}")

    report_path = build_report(
        dataset_stats,
        run_id=effective_run_id,
        out_dir=out_report_dir,
        write_latest_alias=True,
    )
    latest_report_path = out_report_dir / "data_quality_report.csv"

    state_path: Path | None = None
    if save_checkpoint:
        state_path = save_pipeline_state(
            run_id=effective_run_id,
            dataset_results=checkpoint_results,
            status="success",
            metadata_dir=metadata_dir,
            pipeline_name="ecommerce_daily_pipeline",
        )

    mart_refresh_result: dict[str, Any] | None = None
    if refresh:
        mart_refresh_result = refresh_mart.refresh()

    logger.info(
        "Completed Session 8 daily pipeline run_id=%s | report=%s | checkpoint=%s | mart_refreshed=%s",
        effective_run_id,
        report_path,
        state_path,
        refresh,
    )

    return {
        "run_id": effective_run_id,
        "source": source,
        "input_dir": str(batch_dir),
        "health": health,
        "raw_unchanged": raw_unchanged,
        "counts_before": counts_before,
        "counts_after": counts_after,
        "pk_verification": pk_verification,
        "datasets": dataset_details,
        "report_path": str(report_path),
        "latest_report_path": str(latest_report_path),
        "state_path": str(state_path) if state_path else None,
        "mart_refresh": mart_refresh_result,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Session 8 End-to-End Daily Pipeline")
    parser.add_argument(
        "--source",
        choices=sorted(VALID_SOURCES),
        default="file",
        help="Data source mode: file, api, or both (customers/products=file; orders/order_items/payments=api)",
    )
    parser.add_argument(
        "--input-dir",
        default="data/incremental/day_2026-07-01",
        help="Incremental/dirty file batch directory",
    )
    parser.add_argument(
        "--refresh-mart",
        action="store_true",
        help="Refresh Sales Data Mart using sql/student/04_data_mart.sql after CORE load",
    )
    parser.add_argument("--run-id", default=None, help="Explicit run_id")
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Ignore saved API watermarks (updated_after) and fetch all pages",
    )
    parser.add_argument("--updated-after", default=None, help="Explicit ISO 8601 updated_after override")
    parser.add_argument("--page-size", type=int, default=100, help="API pagination page_size (1..500)")
    parser.add_argument(
        "--no-checkpoint",
        action="store_true",
        help="Do not update metadata/pipeline_state.json",
    )
    parser.add_argument(
        "--no-upsert",
        action="store_true",
        help="Run extraction and validation without upserting to PostgreSQL",
    )
    args = parser.parse_args()

    result = run(
        input_dir=args.input_dir,
        source=args.source,
        refresh=args.refresh_mart,
        run_id=args.run_id,
        use_watermark=not args.full_refresh,
        updated_after=args.updated_after,
        page_size=args.page_size,
        upsert=not args.no_upsert,
        save_checkpoint=not args.no_checkpoint,
    )

    print(f"Run ID    : {result['run_id']} (source={result['source']})")
    for dataset, info in result["datasets"].items():
        ups = info["upsert"] or {"inserted": 0, "updated": 0}
        print(
            f"{dataset:12s} | src={info['source']:4s} | in={info['input_rows']:4d} "
            f"| valid={info['valid_rows']:4d} | rej={info['rejected_rows']:3d} "
            f"| ins={ups['inserted']:4d} | upd={ups['updated']:4d} "
            f"| wm={info['max_updated_at']} | raw={info['raw_artifact']}"
        )
    print(f"DQ report : {result['report_path']} (latest: {result['latest_report_path']})")
    print(f"Checkpoint: {result['state_path']}")
    if result["mart_refresh"] is not None:
        mr = result["mart_refresh"]
        print(f"Mart KPIs before: {mr['kpis_before']}")
        print(f"Mart KPIs after : {mr['kpis_after']}")
        recon_summary = {k: v["status"] for k, v in mr["reconciliation"]["checks"].items()}
        print(f"Reconciliation  : {recon_summary}")


if __name__ == "__main__":
    main()
