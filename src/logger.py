import logging
from pathlib import Path
import sys

from src.config import SETTINGS

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def get_logger(
    name: str = "pipeline",
    log_dir: Path | str | None = None,
    log_file: str | None = None,
    level: int = logging.INFO,
) -> logging.Logger:
    """Create or return a configured logger with console and file handlers."""
    target_dir = Path(log_dir) if log_dir is not None else SETTINGS.log_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)

    file_name = log_file if log_file else f"{name}.log"
    file_handler = logging.FileHandler(target_dir / file_name, encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger
