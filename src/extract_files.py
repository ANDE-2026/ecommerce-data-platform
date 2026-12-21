import json
from pathlib import Path
import pandas as pd

from src.config import SETTINGS
from src.logger import get_logger
from src.transform import normalize

DATASET_FILES: dict[str, str] = {
    "customers": "customers_daily.csv",
    "products": "products_daily.csv",
    "orders": "orders_daily.csv",
    "order_items": "order_items_daily.csv",
    "payments": "payments_daily.json",
}

logger = get_logger("pipeline")


def read_dataset(path: Path | str) -> pd.DataFrame:
    """Read a CSV or JSON file and return a DataFrame without modifying the source file."""
    file_path = Path(path)
    if not file_path.exists():
        logger.error("Dataset file not found: %s", file_path)
        raise FileNotFoundError(f"Dataset file not found: {file_path}")

    suffix = file_path.suffix.lower()
    try:
        if suffix == ".csv":
            df = pd.read_csv(file_path, dtype=str, keep_default_na=True)
        elif suffix == ".json":
            with file_path.open("r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if isinstance(payload, list):
                df = pd.DataFrame(payload)
            elif isinstance(payload, dict):
                records = payload.get("data") or payload.get("items") or [payload]
                df = pd.DataFrame(records)
            else:
                raise ValueError(f"Unsupported JSON structure in {file_path}")
        else:
            raise ValueError(
                f"Unsupported file format '{suffix}' for {file_path}. Expected .csv or .json."
            )
    except (json.JSONDecodeError, pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        logger.exception("Failed to parse dataset file: %s", file_path)
        raise ValueError(f"Failed to parse dataset file {file_path}: {exc}") from exc

    logger.info("Read %s: %d rows, %d columns", file_path.name, len(df), len(df.columns))
    return df


def profile(df: pd.DataFrame, dataset_name: str | None = None) -> dict:
    """Return profiling metrics: rows, columns, missing per column, duplicate rows."""
    missing_by_col = {col: int(count) for col, count in df.isna().sum().items()}
    result = {
        "rows": int(len(df)),
        "columns": list(df.columns),
        "column_count": int(len(df.columns)),
        "missing": missing_by_col,
        "total_missing": int(sum(missing_by_col.values())),
        "duplicate_rows": int(df.duplicated().sum()),
        "dtypes": {col: str(dtype) for col, dtype in df.dtypes.items()},
    }
    if dataset_name is not None:
        result["dataset"] = dataset_name
    return result


def load_incremental_batch(input_dir: Path | str) -> dict[str, pd.DataFrame]:
    """Read all 5 expected datasets from an incremental batch directory."""
    batch_dir = Path(input_dir)
    if not batch_dir.exists():
        logger.error("Incremental directory not found: %s", batch_dir)
        raise FileNotFoundError(f"Incremental directory not found: {batch_dir}")

    datasets: dict[str, pd.DataFrame] = {}
    for name, filename in DATASET_FILES.items():
        datasets[name] = read_dataset(batch_dir / filename)
    return datasets


def run_profiling_and_normalize(
    input_dir: Path | str = Path("data/incremental/day_2026-07-01"),
    report_path: Path | str | None = None,
) -> dict[str, dict]:
    """Read, profile, and normalize all datasets in input_dir, saving a JSON report."""
    batch_dir = Path(input_dir)
    logger.info("Starting Session 5 ingestion & profiling for %s", batch_dir)
    logger.info("Loaded config: %s", json.dumps(SETTINGS.safe_summary(), ensure_ascii=False))

    raw_datasets = load_incremental_batch(batch_dir)
    report: dict[str, dict] = {
        "input_dir": str(batch_dir),
        "datasets": {},
    }

    for name, raw_df in raw_datasets.items():
        raw_profile = profile(raw_df, dataset_name=name)
        norm_df = normalize(raw_df)
        norm_profile = profile(norm_df, dataset_name=name)

        report["datasets"][name] = {
            "source_file": DATASET_FILES[name],
            "raw_profile": raw_profile,
            "normalized_profile": norm_profile,
        }
        logger.info(
            "Dataset '%s' profiled & normalized: rows=%d, cols=%d, missing_raw=%d, missing_norm=%d, dup_raw=%d, dup_norm=%d",
            name,
            raw_profile["rows"],
            raw_profile["column_count"],
            raw_profile["total_missing"],
            norm_profile["total_missing"],
            raw_profile["duplicate_rows"],
            norm_profile["duplicate_rows"],
        )

    out_path = (
        Path(report_path)
        if report_path is not None
        else SETTINGS.report_dir / f"{batch_dir.name}_profile.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
    logger.info("Saved profiling report to %s", out_path)
    return report


if __name__ == "__main__":
    run_profiling_and_normalize()
