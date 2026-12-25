from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

import requests

from .config import SETTINGS
from .logger import get_logger

DEFAULT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")

# Canonical dataset name -> API URL path segment
RESOURCE_ENDPOINTS: dict[str, str] = {
    "customers": "customers",
    "products": "products",
    "orders": "orders",
    "order_items": "order-items",
    "order-items": "order-items",
    "payments": "payments",
}

ENDPOINT_TO_DATASET: dict[str, str] = {
    "customers": "customers",
    "products": "products",
    "orders": "orders",
    "order-items": "order_items",
    "order_items": "order_items",
    "payments": "payments",
}

DATASET_ORDER: tuple[str, ...] = (
    "customers",
    "products",
    "orders",
    "order_items",
    "payments",
)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})

logger = get_logger("pipeline")


class ApiClientError(RuntimeError):
    """Base exception for Mock API client failures."""


class ApiAuthError(ApiClientError):
    """Raised when the API rejects authentication (HTTP 401/403)."""

    def __init__(self, message: str, status_code: int = 401, detail: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class ApiBadRequestError(ApiClientError):
    """Raised on non-retryable 4xx client errors (e.g., invalid query params)."""

    def __init__(self, message: str, status_code: int = 400, detail: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class ApiRequestError(ApiClientError):
    """Raised when a request fails after exhausting bounded retries."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        attempts: int = 0,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.attempts = attempts


def resolve_resource(resource: str) -> tuple[str, str]:
    """Resolve a dataset or endpoint name into (dataset_name, api_endpoint)."""
    key = resource.strip().lower().lstrip("/")
    if key not in RESOURCE_ENDPOINTS:
        supported = ", ".join(DATASET_ORDER)
        raise ValueError(f"Unsupported API resource '{resource}'. Supported: {supported}")
    return ENDPOINT_TO_DATASET[key], RESOURCE_ENDPOINTS[key]


def _extract_error_detail(response: requests.Response | None) -> str:
    if response is None:
        return "no response body"
    try:
        payload = response.json()
        if isinstance(payload, dict) and "detail" in payload:
            return str(payload["detail"])
    except ValueError:
        pass
    text = (response.text or "").strip()
    return text[:200] if text else f"HTTP {response.status_code}"


def _request_json_with_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 10,
    max_retries: int = 3,
    backoff_factor: float = 0.5,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute GET request with timeout, raise_for_status(), and bounded retry."""
    if timeout <= 0:
        raise ValueError("timeout must be greater than 0")
    if max_retries < 1:
        raise ValueError("max_retries must be at least 1")

    client = session if session is not None else requests
    last_status: int | None = None
    last_error: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            response = client.get(
                url,
                headers=headers,
                params=params,
                timeout=timeout,
            )
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                raise ApiRequestError(
                    f"Invalid JSON response from {url}: {exc}",
                    status_code=response.status_code,
                    attempts=attempt,
                ) from exc
            if not isinstance(payload, dict):
                raise ApiRequestError(
                    f"Unexpected JSON payload type from {url}: {type(payload).__name__}",
                    status_code=response.status_code,
                    attempts=attempt,
                )
            return payload

        except requests.HTTPError as exc:
            response = exc.response
            status_code = response.status_code if response is not None else None
            detail = _extract_error_detail(response)
            last_status = status_code
            last_error = exc

            if status_code in (401, 403):
                logger.error(
                    "API authentication failed for %s (HTTP %s): %s",
                    url,
                    status_code,
                    detail,
                )
                raise ApiAuthError(
                    f"API authentication failed (HTTP {status_code}): {detail}",
                    status_code=status_code,
                    detail=detail,
                ) from exc

            if status_code is not None and 400 <= status_code < 500 and status_code not in RETRYABLE_STATUS_CODES:
                logger.error(
                    "API client error for %s (HTTP %s, params=%s): %s",
                    url,
                    status_code,
                    params,
                    detail,
                )
                raise ApiBadRequestError(
                    f"API request rejected (HTTP {status_code}): {detail}",
                    status_code=status_code,
                    detail=detail,
                ) from exc

            if attempt < max_retries and (status_code is None or status_code in RETRYABLE_STATUS_CODES):
                delay = backoff_factor * (2 ** (attempt - 1))
                logger.warning(
                    "Retryable API HTTP error for %s (HTTP %s, attempt %d/%d): %s; retrying in %.2fs",
                    url,
                    status_code,
                    attempt,
                    max_retries,
                    detail,
                    delay,
                )
                if delay > 0:
                    sleep_fn(delay)
                continue

            logger.error(
                "API request failed after %d/%d attempts for %s (HTTP %s): %s",
                attempt,
                max_retries,
                url,
                status_code,
                detail,
            )
            raise ApiRequestError(
                f"API request failed after {attempt} attempts (HTTP {status_code}): {detail}",
                status_code=status_code,
                attempts=attempt,
            ) from exc

        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt < max_retries:
                delay = backoff_factor * (2 ** (attempt - 1))
                logger.warning(
                    "Transient network error for %s (attempt %d/%d): %s; retrying in %.2fs",
                    url,
                    attempt,
                    max_retries,
                    exc,
                    delay,
                )
                if delay > 0:
                    sleep_fn(delay)
                continue

            logger.error(
                "API request failed after %d/%d attempts for %s: %s",
                attempt,
                max_retries,
                url,
                exc,
            )
            raise ApiRequestError(
                f"API request failed after {attempt} attempts due to network error: {exc}",
                status_code=last_status,
                attempts=attempt,
            ) from exc

        except requests.RequestException as exc:
            logger.error("Unexpected requests error for %s: %s", url, exc)
            raise ApiRequestError(
                f"Unexpected API request error: {exc}",
                status_code=last_status,
                attempts=attempt,
            ) from exc

    raise ApiRequestError(
        f"API request failed after {max_retries} attempts: {last_error}",
        status_code=last_status,
        attempts=max_retries,
    )


def check_health(
    api_url: str | None = None,
    timeout: float = 10,
    max_retries: int = 3,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Verify that the Mock API /health endpoint responds with status=ok."""
    base_url = (api_url or SETTINGS.api_url).rstrip("/")
    if not base_url:
        raise ValueError("Missing MOCK_API_URL configuration (check .env)")
    payload = _request_json_with_retry(
        f"{base_url}/health",
        timeout=timeout,
        max_retries=max_retries,
        session=session,
    )
    logger.info("API health check succeeded: %s", payload)
    return payload


def save_raw_pages(
    resource: str,
    pages: list[dict[str, Any]],
    run_id: str,
    *,
    raw_dir: Path | str | None = None,
    updated_after: str | None = None,
    page_size: int | None = None,
) -> Path:
    """Persist verbatim raw API page payloads under data/raw/<run_id>/<dataset>.json."""
    dataset_name, endpoint = resolve_resource(resource)
    base_raw_dir = Path(raw_dir) if raw_dir is not None else SETTINGS.raw_dir
    run_dir = base_raw_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    total_records = sum(len(page.get("data", [])) for page in pages)
    artifact = {
        "run_id": run_id,
        "dataset": dataset_name,
        "endpoint": f"/{endpoint}",
        "fetched_at": datetime.now(DEFAULT_TIMEZONE).isoformat(timespec="seconds"),
        "updated_after": updated_after,
        "page_size": page_size,
        "pages_fetched": len(pages),
        "total_records": total_records,
        "pages": pages,
    }

    output_path = run_dir / f"{dataset_name}.json"
    output_path.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    logger.info(
        "Saved RAW API artifact for '%s': %s (%d pages, %d records)",
        dataset_name,
        output_path,
        len(pages),
        total_records,
    )
    return output_path


def load_raw_records(raw_file: Path | str) -> list[dict[str, Any]]:
    """Load flattened records back from a saved RAW API JSON artifact."""
    payload = json.loads(Path(raw_file).read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = []
    for page in payload.get("pages", []):
        records.extend(page.get("data", []))
    return records


def fetch_all_pages_with_metadata(
    resource: str,
    updated_after: str | None = None,
    page_size: int = 100,
    timeout: float = 10,
    max_retries: int = 3,
    *,
    api_url: str | None = None,
    api_key: str | None = None,
    run_id: str | None = None,
    raw_dir: Path | str | None = None,
    backoff_factor: float = 0.5,
    max_pages: int = 10_000,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch all pages until has_next=False, optionally capturing RAW JSON first."""
    dataset_name, endpoint = resolve_resource(resource)
    if page_size < 1:
        raise ValueError("page_size must be at least 1")

    base_url = (api_url if api_url is not None else SETTINGS.api_url).rstrip("/")
    effective_key = api_key if api_key is not None else SETTINGS.api_key
    if not base_url:
        raise ValueError("Missing MOCK_API_URL configuration (check .env)")
    if not effective_key:
        raise ValueError("Missing MOCK_API_KEY configuration (check .env)")

    url = f"{base_url}/{endpoint}"
    headers = {"X-API-Key": effective_key}

    own_session = session is None
    active_session = session if session is not None else requests.Session()

    pages: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    page = 1
    reported_total: int | None = None

    try:
        while True:
            if page > max_pages:
                raise ApiRequestError(
                    f"Pagination safety limit exceeded ({max_pages} pages) for /{endpoint}",
                    attempts=page,
                )

            params: dict[str, Any] = {"page": page, "page_size": page_size}
            if updated_after:
                params["updated_after"] = updated_after

            payload = _request_json_with_retry(
                url,
                headers=headers,
                params=params,
                timeout=timeout,
                max_retries=max_retries,
                backoff_factor=backoff_factor,
                session=active_session,
                sleep_fn=sleep_fn,
            )

            page_rows = payload.get("data")
            if not isinstance(page_rows, list):
                raise ApiRequestError(
                    f"Missing or invalid 'data' list on page {page} for /{endpoint}"
                )

            pages.append(payload)
            records.extend(page_rows)
            reported_total = payload.get("total", reported_total)
            has_next = bool(payload.get("has_next", False))

            if not has_next:
                break
            if len(page_rows) == 0:
                logger.warning(
                    "Stopping pagination for /%s on page %d because data is empty while has_next=True",
                    endpoint,
                    page,
                )
                break
            page += 1
    finally:
        if own_session:
            active_session.close()

    raw_path: Path | None = None
    if run_id is not None:
        raw_path = save_raw_pages(
            dataset_name,
            pages,
            run_id=run_id,
            raw_dir=raw_dir,
            updated_after=updated_after,
            page_size=page_size,
        )

    if reported_total is not None and len(records) != reported_total:
        logger.warning(
            "Fetched record count (%d) differs from API reported total (%d) for '%s'",
            len(records),
            reported_total,
            dataset_name,
        )

    logger.info(
        "Fetched '%s' (/%s): %d records across %d page(s) (updated_after=%s)",
        dataset_name,
        endpoint,
        len(records),
        len(pages),
        updated_after,
    )

    return {
        "dataset": dataset_name,
        "endpoint": f"/{endpoint}",
        "pages_fetched": len(pages),
        "reported_total": reported_total,
        "records": records,
        "pages": pages,
        "raw_path": raw_path,
    }


def fetch_all_pages(
    resource: str,
    updated_after: str | None = None,
    page_size: int = 100,
    timeout: float = 10,
    max_retries: int = 3,
    *,
    api_url: str | None = None,
    api_key: str | None = None,
    run_id: str | None = None,
    raw_dir: Path | str | None = None,
    backoff_factor: float = 0.5,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Fetch all paginated records for a resource with timeout, retry, and optional RAW capture."""
    result = fetch_all_pages_with_metadata(
        resource=resource,
        updated_after=updated_after,
        page_size=page_size,
        timeout=timeout,
        max_retries=max_retries,
        api_url=api_url,
        api_key=api_key,
        run_id=run_id,
        raw_dir=raw_dir,
        backoff_factor=backoff_factor,
        session=session,
        sleep_fn=sleep_fn,
    )
    return result["records"]


def generate_run_id(prefix: str = "api") -> str:
    """Create a timestamped run_id in Asia/Ho_Chi_Minh timezone."""
    ts = datetime.now(DEFAULT_TIMEZONE).strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{ts}"
