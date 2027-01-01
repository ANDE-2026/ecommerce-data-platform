from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .config import SETTINGS
from .logger import get_logger

DEFAULT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
STATE_FILENAME = "pipeline_state.json"

logger = get_logger("pipeline")


def get_state_path(metadata_dir: Path | str | None = None) -> Path:
    base_dir = Path(metadata_dir) if metadata_dir is not None else SETTINGS.metadata_dir
    return base_dir / STATE_FILENAME


def load_pipeline_state(metadata_dir: Path | str | None = None) -> dict[str, Any]:
    """Load watermark/checkpoint state from metadata/pipeline_state.json."""
    state_path = get_state_path(metadata_dir)
    if not state_path.exists():
        return {
            "schema_version": 1,
            "pipeline_name": "ecommerce_api_ingestion",
            "watermark_field": "updated_at",
            "last_run_id": None,
            "last_run_status": None,
            "last_run_at": None,
            "datasets": {},
        }
    return json.loads(state_path.read_text(encoding="utf-8"))


def get_dataset_watermark(
    state: dict[str, Any],
    dataset: str,
) -> str | None:
    """Return the saved updated_at watermark ISO string for a dataset, if any."""
    entry = state.get("datasets", {}).get(dataset)
    if not isinstance(entry, dict):
        return None
    return entry.get("watermark_updated_at")


def compute_max_updated_at(df: pd.DataFrame) -> str | None:
    """Compute the maximum updated_at timestamp in ISO 8601 (+07:00) from a DataFrame."""
    if df is None or df.empty or "updated_at" not in df.columns:
        return None
    series = pd.to_datetime(df["updated_at"], errors="coerce", utc=True).dropna()
    if series.empty:
        return None
    max_ts = series.max().tz_convert(DEFAULT_TIMEZONE)
    return max_ts.isoformat(timespec="seconds")


def _pick_latest_watermark(previous: str | None, candidate: str | None) -> str | None:
    if not candidate:
        return previous
    if not previous:
        return candidate
    prev_dt = datetime.fromisoformat(previous.replace("Z", "+00:00"))
    cand_dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    return candidate if cand_dt >= prev_dt else previous


def save_pipeline_state(
    *,
    run_id: str,
    dataset_results: dict[str, dict[str, Any]],
    status: str = "success",
    metadata_dir: Path | str | None = None,
    pipeline_name: str = "ecommerce_api_ingestion",
) -> Path:
    """Atomically persist updated_at watermarks to metadata/pipeline_state.json.

    Watermarks only advance when status == 'success' and monotonically move forward.
    """
    state_path = get_state_path(metadata_dir)
    state_path.parent.mkdir(parents=True, exist_ok=True)

    current = load_pipeline_state(metadata_dir)
    datasets = dict(current.get("datasets", {}))
    now_iso = datetime.now(DEFAULT_TIMEZONE).isoformat(timespec="seconds")

    for dataset, info in dataset_results.items():
        prev_entry = datasets.get(dataset, {})
        prev_watermark = prev_entry.get("watermark_updated_at")
        candidate_watermark = info.get("max_updated_at")
        effective_watermark = (
            _pick_latest_watermark(prev_watermark, candidate_watermark)
            if status == "success"
            else prev_watermark
        )
        raw_artifact = info.get("raw_artifact")
        if raw_artifact is None:
            raw_artifact = prev_entry.get("raw_artifact")

        entry: dict[str, Any] = {
            "resource": info.get("endpoint", f"/{dataset}"),
            "pk": info.get("pk"),
            "watermark_updated_at": effective_watermark,
            "last_run_id": run_id,
            "last_run_at": now_iso,
            "pages_fetched": info.get("pages_fetched", 0),
            "records_fetched": info.get("records_fetched", 0),
            "inserted": info.get("inserted", 0),
            "updated": info.get("updated", 0),
            "raw_artifact": raw_artifact,
        }
        if "source" in info and info["source"] is not None:
            entry["source"] = info["source"]
        if "valid_rows" in info and info["valid_rows"] is not None:
            entry["valid_rows"] = info["valid_rows"]
        if "rejected_rows" in info and info["rejected_rows"] is not None:
            entry["rejected_rows"] = info["rejected_rows"]
        datasets[dataset] = entry

    new_state = {
        "schema_version": 1,
        "pipeline_name": pipeline_name,
        "watermark_field": "updated_at",
        "last_run_id": run_id,
        "last_run_status": status,
        "last_run_at": now_iso,
        "datasets": datasets,
        "notes": (
            "Per-dataset watermark tracks the highest updated_at loaded into core.*. "
            "Incremental runs pass updated_after=<watermark_updated_at> to the API and "
            "only advance the watermark after a successful upsert (orchestration finalized in Session 08)."
        ),
    }

    tmp_path = state_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(new_state, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, state_path)
    logger.info("Saved checkpoint state to %s (run_id=%s, status=%s)", state_path, run_id, status)
    return state_path
