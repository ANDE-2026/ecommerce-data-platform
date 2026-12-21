from dataclasses import dataclass
from pathlib import Path
import os
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]


def _mask_database_url(url: str) -> str:
    """Mask password in database URL for safe logging."""
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    host_port = parts.hostname or ""
    if parts.port:
        host_port = f"{host_port}:{parts.port}"
    user = parts.username or ""
    netloc = f"{user}:***@{host_port}" if user else f"***@{host_port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _build_database_url_from_parts() -> str:
    db = os.getenv("POSTGRES_DB", "")
    user = os.getenv("POSTGRES_USER", "")
    password = os.getenv("POSTGRES_PASSWORD", "")
    host = os.getenv("POSTGRES_HOST", "")
    port = os.getenv("POSTGRES_PORT", "5432")
    if all([db, user, password, host]):
        return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"
    return ""


@dataclass(frozen=True)
class Settings:
    root: Path
    database_url: str
    api_url: str
    api_key: str
    raw_dir: Path
    reject_dir: Path
    metadata_dir: Path
    report_dir: Path
    log_dir: Path
    incremental_dir: Path

    def validate_required(self, *fields: str) -> None:
        missing = [field for field in fields if not getattr(self, field, None)]
        if missing:
            raise ValueError(
                f"Missing required configuration values (check .env): {', '.join(missing)}"
            )

    def safe_summary(self) -> dict[str, str]:
        return {
            "root": str(self.root),
            "database_url": _mask_database_url(self.database_url),
            "api_url": self.api_url,
            "api_key": "***" if self.api_key else "",
            "raw_dir": str(self.raw_dir),
            "reject_dir": str(self.reject_dir),
            "metadata_dir": str(self.metadata_dir),
            "report_dir": str(self.report_dir),
            "log_dir": str(self.log_dir),
        }


def load_settings(env_file: Path | None = None, override: bool = False) -> Settings:
    dotenv_path = env_file if env_file is not None else ROOT_DIR / ".env"
    load_dotenv(dotenv_path=dotenv_path, override=override)

    database_url = os.getenv("DATABASE_URL") or _build_database_url_from_parts()
    api_url = os.getenv("MOCK_API_URL", "")
    api_key = os.getenv("MOCK_API_KEY", "")

    return Settings(
        root=ROOT_DIR,
        database_url=database_url,
        api_url=api_url,
        api_key=api_key,
        raw_dir=ROOT_DIR / "data" / "raw",
        reject_dir=ROOT_DIR / "data" / "reject",
        metadata_dir=ROOT_DIR / "metadata",
        report_dir=ROOT_DIR / "reports",
        log_dir=ROOT_DIR / "logs",
        incremental_dir=ROOT_DIR / "data" / "incremental",
    )


SETTINGS = load_settings()
