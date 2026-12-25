from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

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
from .load_postgres import PK, get_core_row_counts, upsert_dataframe
from .logger import get_logger
from .transform import normalize

logger = get_logger("pipeline")


def ingest_from_api(
    *,
    resources: tuple[str, ...] = DATASET_ORDER,
    page_size: int = 100,
    timeout: float = 10,
    max_retries: int = 3,
    run_id: str | None = None,
    use_watermark: bool = False,
    updated_after: str | None = None,
    save_checkpoint: bool = True,
    raw_dir: Path | str | None = None,
    metadata_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run Session 6 API ingestion: health -> RAW capture -> normalize -> upsert -> checkpoint."""
    SETTINGS.validate_required("api_url", "api_key", "database_url")
    effective_run_id = run_id or generate_run_id("api")

    logger.info("Starting Session 6 API ingestion run_id=%s", effective_run_id)
    logger.info("Loaded config: %s", SETTINGS.safe_summary())

    health = check_health(timeout=timeout, max_retries=max_retries)
    db_ok = ping()
    logger.info("Preflight checks passed: api_health=%s, db_ping=%s", health, db_ok)

    previous_state = load_pipeline_state(metadata_dir) if use_watermark else {}
    counts_before = get_core_row_counts()

    dataset_results: dict[str, dict[str, Any]] = {}
    for dataset in resources:
        effective_updated_after = updated_after
        if effective_updated_after is None and use_watermark:
            effective_updated_after = get_dataset_watermark(previous_state, dataset)

        # 1. Fetch all pages & save RAW JSON artifact BEFORE any normalization
        fetch_meta = fetch_all_pages_with_metadata(
            dataset,
            updated_after=effective_updated_after,
            page_size=page_size,
            timeout=timeout,
            max_retries=max_retries,
            run_id=effective_run_id,
            raw_dir=raw_dir,
        )
        raw_records = fetch_meta["records"]
        raw_path: Path | None = fetch_meta["raw_path"]

        # 2. Normalize in-memory DataFrame (never modifies RAW artifact)
        if raw_records:
            raw_df = pd.DataFrame(raw_records)
            norm_df = normalize(raw_df)
        else:
            norm_df = pd.DataFrame()

        # 3. Upsert into PostgreSQL core.<dataset>
        upsert_stats = upsert_dataframe(dataset, norm_df)
        max_updated_at = compute_max_updated_at(norm_df)

        rel_raw = None
        if raw_path is not None:
            try:
                rel_raw = str(raw_path.relative_to(SETTINGS.root))
            except ValueError:
                rel_raw = str(raw_path)

        dataset_results[dataset] = {
            "endpoint": fetch_meta["endpoint"],
            "pk": PK[dataset],
            "updated_after_used": effective_updated_after,
            "pages_fetched": fetch_meta["pages_fetched"],
            "records_fetched": len(raw_records),
            "inserted": upsert_stats["inserted"],
            "updated": upsert_stats["updated"],
            "max_updated_at": max_updated_at,
            "raw_artifact": rel_raw,
        }

    counts_after = get_core_row_counts()

    state_path: Path | None = None
    if save_checkpoint:
        state_path = save_pipeline_state(
            run_id=effective_run_id,
            dataset_results=dataset_results,
            status="success",
            metadata_dir=metadata_dir,
        )

    logger.info(
        "Completed Session 6 API ingestion run_id=%s | counts_before=%s | counts_after=%s",
        effective_run_id,
        counts_before,
        counts_after,
    )
    return {
        "run_id": effective_run_id,
        "health": health,
        "counts_before": counts_before,
        "counts_after": counts_after,
        "datasets": dataset_results,
        "state_path": str(state_path) if state_path else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Session 6 REST API ingestion into PostgreSQL core.*")
    parser.add_argument("--run-id", default=None, help="Explicit run_id for data/raw/<run_id>/")
    parser.add_argument("--page-size", type=int, default=100, help="Pagination page_size (1..500)")
    parser.add_argument("--updated-after", default=None, help="Optional ISO 8601 updated_after filter")
    parser.add_argument(
        "--incremental",
        action="store_true",
        help="Read per-dataset updated_at watermark from metadata/pipeline_state.json",
    )
    parser.add_argument(
        "--no-checkpoint",
        action="store_true",
        help="Do not update metadata/pipeline_state.json after this run",
    )
    args = parser.parse_args()

    result = ingest_from_api(
        page_size=args.page_size,
        run_id=args.run_id,
        use_watermark=args.incremental,
        updated_after=args.updated_after,
        save_checkpoint=not args.no_checkpoint,
    )
    for dataset, info in result["datasets"].items():
        print(
            f"{dataset:12s} | pages={info['pages_fetched']:2d} | fetched={info['records_fetched']:4d} "
            f"| inserted={info['inserted']:4d} | updated={info['updated']:4d} "
            f"| watermark={info['max_updated_at']} | raw={info['raw_artifact']}"
        )


if __name__ == "__main__":
    main()
