from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .config import SETTINGS
from .database import ping
from .extract_files import DATASET_FILES, load_incremental_batch, profile
from .load_postgres import PK, get_core_row_counts, upsert_dataframe
from .logger import get_logger
from .quality_report import build_report
from .transform import normalize
from .validators import (
    load_reference_context,
    split_cross_table_invalid,
    split_valid_invalid,
    validate_schema,
)

DATASET_ORDER: tuple[str, ...] = (
    "customers",
    "products",
    "orders",
    "order_items",
    "payments",
)
DEFAULT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
logger = get_logger("pipeline")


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


def _generate_run_id(prefix: str = "dq") -> str:
    return datetime.now(DEFAULT_TIMEZONE).strftime(f"{prefix}_%Y%m%d_%H%M%S")


def run_dq_batch(
    input_dir: Path | str = Path("data/dirty/day_2026-07-02"),
    *,
    run_id: str | None = None,
    reject_base_dir: Path | str | None = None,
    report_dir: Path | str | None = None,
    reference_ids: dict[str, set[str]] | None = None,
    order_dates: dict[str, pd.Timestamp] | None = None,
    upsert: bool = True,
    save_profile: bool = True,
) -> dict[str, Any]:
    """Run Session 7 Data Quality validation, quarantine, DQ reporting, and optional safe upsert.

    Source files in `input_dir` are never modified (verified by SHA-256 before/after).
    """
    batch_dir = Path(input_dir)
    effective_run_id = run_id or _generate_run_id("session07")
    reject_root = Path(reject_base_dir) if reject_base_dir is not None else SETTINGS.reject_dir
    reject_run_dir = reject_root / effective_run_id
    out_report_dir = Path(report_dir) if report_dir is not None else SETTINGS.report_dir

    logger.info(
        "Starting Session 7 DQ run_id=%s on input_dir=%s (upsert=%s)",
        effective_run_id,
        batch_dir,
        upsert,
    )

    hashes_before = {
        name: _sha256_file(batch_dir / filename)
        for name, filename in DATASET_FILES.items()
        if (batch_dir / filename).exists()
    }

    raw_datasets = load_incremental_batch(batch_dir)

    profile_path: Path | None = None
    if save_profile:
        profile_payload = {
            "run_id": effective_run_id,
            "input_dir": str(batch_dir),
            "datasets": {
                name: {
                    "source_file": DATASET_FILES[name],
                    "raw_profile": profile(raw_datasets[name], dataset_name=name),
                }
                for name in DATASET_ORDER
            },
        }
        out_report_dir.mkdir(parents=True, exist_ok=True)
        profile_path = out_report_dir / f"{batch_dir.name}_profile.json"
        profile_path.write_text(
            json.dumps(profile_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        logger.info("Saved blind profiling report to %s", profile_path)

    counts_before: dict[str, int] | None = None
    counts_after: dict[str, int] | None = None
    if reference_ids is None or order_dates is None:
        ping()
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

    if upsert:
        counts_before = get_core_row_counts()

    reject_run_dir.mkdir(parents=True, exist_ok=True)

    dataset_stats: list[dict[str, Any]] = []
    dataset_details: dict[str, dict[str, Any]] = {}

    for dataset in DATASET_ORDER:
        raw_df = raw_datasets[dataset]
        input_rows = len(raw_df)

        # 1. Schema validation
        validate_schema(dataset, raw_df)

        # 2. Row-level business rules + ambiguous duplicate PK quarantine
        valid_biz_raw, reject_biz = split_valid_invalid(dataset, raw_df)

        # 3. Normalize business-valid rows before cross-table check & DB upsert
        valid_biz_norm = normalize(valid_biz_raw) if not valid_biz_raw.empty else valid_biz_raw.copy()

        # 4. Cross-table referential integrity + payment chronology
        valid_final, reject_int = split_cross_table_invalid(
            dataset,
            valid_biz_norm,
            reference_ids=active_refs,
            order_dates=active_order_dates,
        )

        # 5. Combine rejects and persist quarantine file
        reject_frames = [df for df in (reject_biz, reject_int) if not df.empty]
        if reject_frames:
            reject_all = pd.concat(reject_frames, ignore_index=True)
        else:
            reject_all = pd.DataFrame(columns=[*raw_df.columns, "error_code", "error_detail"])

        valid_rows = len(valid_final)
        rejected_rows = len(reject_all)
        if input_rows != valid_rows + rejected_rows:
            raise RuntimeError(
                f"Internal split invariant failed for '{dataset}': "
                f"{input_rows} != {valid_rows} + {rejected_rows}"
            )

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

        # 7. Optional safe upsert of ONLY valid rows into core.<dataset>
        upsert_stats = None
        if upsert:
            upsert_stats = upsert_dataframe(dataset, valid_final)

        error_breakdown = _count_error_codes(reject_all)
        dataset_stats.append(
            {
                "dataset": dataset,
                "input_rows": input_rows,
                "valid_rows": valid_rows,
                "rejected_rows": rejected_rows,
                "error_breakdown": error_breakdown,
            }
        )
        dataset_details[dataset] = {
            "input_rows": input_rows,
            "valid_rows": valid_rows,
            "rejected_rows": rejected_rows,
            "business_rejected": len(reject_biz),
            "integrity_rejected": len(reject_int),
            "error_breakdown": error_breakdown,
            "reject_file": str(reject_file),
            "upsert": upsert_stats,
        }
        logger.info(
            "DQ '%s': input=%d, valid=%d, rejected=%d (business=%d, integrity=%d) | errors=%s",
            dataset,
            input_rows,
            valid_rows,
            rejected_rows,
            len(reject_biz),
            len(reject_int),
            error_breakdown,
        )

    if upsert:
        counts_after = get_core_row_counts()

    report_path = build_report(dataset_stats, run_id=effective_run_id, out_dir=out_report_dir)

    hashes_after = {
        name: _sha256_file(batch_dir / filename)
        for name, filename in DATASET_FILES.items()
        if (batch_dir / filename).exists()
    }
    raw_unchanged = hashes_before == hashes_after
    if not raw_unchanged:
        raise RuntimeError("RAW input files were modified during DQ execution!")

    logger.info(
        "Completed Session 7 DQ run_id=%s | report=%s | reject_dir=%s | raw_unchanged=%s",
        effective_run_id,
        report_path,
        reject_run_dir,
        raw_unchanged,
    )

    return {
        "run_id": effective_run_id,
        "input_dir": str(batch_dir),
        "profile_path": str(profile_path) if profile_path else None,
        "report_path": str(report_path),
        "reject_dir": str(reject_run_dir),
        "raw_unchanged": raw_unchanged,
        "counts_before": counts_before,
        "counts_after": counts_after,
        "datasets": dataset_details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Session 7 Data Quality validation & quarantine")
    parser.add_argument(
        "--input-dir",
        default="data/dirty/day_2026-07-02",
        help="Input batch directory to validate",
    )
    parser.add_argument("--run-id", default="session07_day_2026-07-02", help="Run identifier")
    parser.add_argument(
        "--no-upsert",
        action="store_true",
        help="Validate and quarantine only without upserting valid rows to PostgreSQL",
    )
    args = parser.parse_args()

    result = run_dq_batch(
        args.input_dir,
        run_id=args.run_id,
        upsert=not args.no_upsert,
    )
    for dataset, info in result["datasets"].items():
        print(
            f"{dataset:12s} | input={info['input_rows']:4d} | valid={info['valid_rows']:4d} "
            f"| rejected={info['rejected_rows']:3d} | errors={info['error_breakdown']}"
        )
    print(f"DQ report : {result['report_path']}")
    print(f"Reject dir: {result['reject_dir']}")
    print(f"RAW intact: {result['raw_unchanged']}")


if __name__ == "__main__":
    main()
