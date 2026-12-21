import hashlib
import logging
from pathlib import Path
import pandas as pd
import pytest

from src.config import SETTINGS, load_settings
from src.extract_files import (
    DATASET_FILES,
    load_incremental_batch,
    profile,
    read_dataset,
    run_profiling_and_normalize,
)
from src.logger import get_logger
from src.transform import normalize

INCREMENTAL_DIR = Path("data/incremental/day_2026-07-01")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_read_all_five_incremental_datasets():
    datasets = load_incremental_batch(INCREMENTAL_DIR)
    assert set(datasets.keys()) == {"customers", "products", "orders", "order_items", "payments"}
    assert len(datasets["customers"]) == 100
    assert len(datasets["products"]) == 50
    assert len(datasets["orders"]) == 600
    assert len(datasets["order_items"]) == 1533
    assert len(datasets["payments"]) == 536
    # Leading zero in phone must be preserved
    assert datasets["customers"]["phone"].iloc[0].startswith("0")


def test_read_dataset_errors(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        read_dataset(tmp_path / "missing.csv")

    bad_ext = tmp_path / "data.txt"
    bad_ext.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported file format"):
        read_dataset(bad_ext)

    bad_json = tmp_path / "broken.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Failed to parse"):
        read_dataset(bad_json)


def test_profile_counts_missing_and_duplicates():
    df = pd.DataFrame(
        [
            {"id": "1", "email": "a@example.com"},
            {"id": "1", "email": "a@example.com"},
            {"id": "2", "email": None},
        ]
    )
    stats = profile(df, dataset_name="sample")
    assert stats["dataset"] == "sample"
    assert stats["rows"] == 3
    assert stats["column_count"] == 2
    assert stats["columns"] == ["id", "email"]
    assert stats["missing"] == {"id": 0, "email": 1}
    assert stats["total_missing"] == 1
    assert stats["duplicate_rows"] == 1


def test_normalize_transforms_fields_without_mutating_input():
    raw = pd.DataFrame(
        [
            {
                " Full Name ": "  Nguyen   Van A  ",
                "Email": "  User01@Example.COM ",
                "Status": "  ACTIVE ",
                "Payment Method": " Bank Transfer ",
                "Channel": " Mobile App ",
                "Customer Segment": "  gold ",
                "Amount": "150000.50",
                "Quantity": "2",
                "Created At": "2026-07-01T10:00:00+07:00",
            }
        ]
    )
    raw_snapshot = raw.copy(deep=True)

    norm = normalize(raw)

    # Original DataFrame must remain untouched
    pd.testing.assert_frame_equal(raw, raw_snapshot)

    assert list(norm.columns) == [
        "full_name",
        "email",
        "status",
        "payment_method",
        "channel",
        "customer_segment",
        "amount",
        "quantity",
        "created_at",
    ]
    assert norm.loc[0, "full_name"] == "Nguyen Van A"
    assert norm.loc[0, "email"] == "user01@example.com"
    assert norm.loc[0, "status"] == "active"
    assert norm.loc[0, "payment_method"] == "bank_transfer"
    assert norm.loc[0, "channel"] == "mobile_app"
    assert norm.loc[0, "customer_segment"] == "Gold"
    assert norm.loc[0, "amount"] == pytest.approx(150000.50)
    assert norm.loc[0, "quantity"] == 2
    assert str(norm["created_at"].dtype) == "datetime64[ns, Asia/Ho_Chi_Minh]"


def test_normalize_does_not_modify_source_files(tmp_path: Path):
    before_hashes = {
        name: _sha256(INCREMENTAL_DIR / filename)
        for name, filename in DATASET_FILES.items()
    }
    report_file = tmp_path / "profile.json"
    report = run_profiling_and_normalize(INCREMENTAL_DIR, report_path=report_file)

    after_hashes = {
        name: _sha256(INCREMENTAL_DIR / filename)
        for name, filename in DATASET_FILES.items()
    }
    assert before_hashes == after_hashes
    assert report_file.exists()
    assert report["datasets"]["customers"]["normalized_profile"]["rows"] == 100
    assert report["datasets"]["payments"]["normalized_profile"]["total_missing"] == 0


def test_config_reads_env_and_no_hardcoded_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for key in (
        "DATABASE_URL",
        "MOCK_API_URL",
        "MOCK_API_KEY",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
    ):
        monkeypatch.delenv(key, raising=False)

    empty_env = tmp_path / ".env.empty"
    empty_env.write_text("", encoding="utf-8")
    empty_settings = load_settings(env_file=empty_env, override=True)
    assert empty_settings.database_url == ""
    assert empty_settings.api_key == ""

    summary = SETTINGS.safe_summary()
    assert "de_password" not in summary["database_url"]
    if SETTINGS.api_key:
        assert summary["api_key"] == "***"


def test_logger_writes_timestamp_level_and_message(tmp_path: Path):
    logger_name = "test_session_05_logger"
    logger = get_logger(name=logger_name, log_dir=tmp_path, log_file="test_run.log")
    # Calling get_logger again must not duplicate handlers
    same_logger = get_logger(name=logger_name, log_dir=tmp_path, log_file="test_run.log")
    assert len(same_logger.handlers) == 2

    logger.info("Session 5 logging check")
    for handler in logger.handlers:
        handler.flush()

    log_content = (tmp_path / "test_run.log").read_text(encoding="utf-8")
    assert "| INFO     | test_session_05_logger | Session 5 logging check" in log_content
    # Clean up handlers on test logger
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
