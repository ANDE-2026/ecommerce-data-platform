from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .logger import get_logger

DEFAULT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
logger = get_logger("pipeline")


def _extract_count(entry: Mapping[str, Any], primary: str, fallback: str) -> int:
    if primary in entry:
        raw = entry[primary]
    elif fallback in entry:
        raw = entry[fallback]
    else:
        raise ValueError(f"Missing count field '{primary}' (or '{fallback}') in stats entry: {entry}")
    val = int(raw)
    if val < 0:
        raise ValueError(f"Negative count {primary}={val} in stats entry: {entry}")
    return val


def _format_error_breakdown(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        parts = [f"{k}:{v}" for k, v in sorted(value.items())]
        return "; ".join(parts)
    return json.dumps(value, ensure_ascii=False)


def _normalize_stats_rows(
    stats: Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
    effective_run_id: str,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if isinstance(stats, Mapping):
        for dataset, info in stats.items():
            row = dict(info)
            row.setdefault("dataset", dataset)
            entries.append(row)
    else:
        entries = [dict(item) for item in stats]

    if not entries:
        raise ValueError("stats must contain at least one dataset entry")

    include_source = any("source" in entry and entry.get("source") is not None for entry in entries)

    rows: list[dict[str, Any]] = []
    for entry in entries:
        dataset = str(entry.get("dataset", "")).strip()
        if not dataset:
            raise ValueError(f"Missing 'dataset' name in stats entry: {entry}")

        input_rows = _extract_count(entry, "input_rows", "input")
        valid_rows = _extract_count(entry, "valid_rows", "valid")
        rejected_rows = _extract_count(entry, "rejected_rows", "rejected")

        if input_rows != valid_rows + rejected_rows:
            raise ValueError(
                f"DQ invariant violated for dataset '{dataset}': "
                f"Input ({input_rows}) != Valid ({valid_rows}) + Rejected ({rejected_rows})"
            )

        reject_rate = round(rejected_rows / input_rows, 6) if input_rows > 0 else 0.0
        row_dict: dict[str, Any] = {
            "run_id": effective_run_id,
            "dataset": dataset,
        }
        if include_source:
            row_dict["source"] = str(entry.get("source", ""))
        row_dict.update(
            {
                "input_rows": input_rows,
                "valid_rows": valid_rows,
                "rejected_rows": rejected_rows,
                "reject_rate": reject_rate,
                "invariant_ok": True,
                "error_breakdown": _format_error_breakdown(entry.get("error_breakdown")),
            }
        )
        rows.append(row_dict)
    return rows


def build_report(
    stats: Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
    run_id: str | None = None,
    out_dir: Path | str = "reports",
    *,
    filename: str | None = None,
    write_latest_alias: bool = False,
) -> Path:
    """Save a dataset-level Data Quality CSV report and enforce `Input = Valid + Rejected`."""
    effective_run_id = run_id or datetime.now(DEFAULT_TIMEZONE).strftime("dq_%Y%m%d_%H%M%S")
    rows = _normalize_stats_rows(stats, effective_run_id)

    report_df = pd.DataFrame(rows)
    out_path_dir = Path(out_dir)
    out_path_dir.mkdir(parents=True, exist_ok=True)
    target_name = filename if filename else (f"dq_report_{run_id}.csv" if run_id else "dq_report.csv")
    report_path = out_path_dir / target_name
    report_df.to_csv(report_path, index=False)

    if write_latest_alias:
        alias_path = out_path_dir / "data_quality_report.csv"
        if alias_path != report_path:
            report_df.to_csv(alias_path, index=False)
        logger.info("Updated latest DQ report alias at %s", alias_path)

    total_in = int(report_df["input_rows"].sum())
    total_valid = int(report_df["valid_rows"].sum())
    total_rej = int(report_df["rejected_rows"].sum())
    logger.info(
        "Saved DQ report to %s (run_id=%s, total_input=%d, total_valid=%d, total_rejected=%d)",
        report_path,
        effective_run_id,
        total_in,
        total_valid,
        total_rej,
    )
    return report_path
