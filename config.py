from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent

OUTPUT_COLUMNS = [
    "Company Name",
    "Contact Number",
    "Contact Email",
    "Contact Person Name",
    "Full Address",
    "Website URL",
]

CHECKPOINT_COLUMNS = [
    "Firm Name",
    "Contact Number",
    "Contact Email",
    "Contact Person Name",
    "Address",
    "City",
    "State / Province",
    "Country",
    "Website URL",
    "Category",
    "Search Query",
    "Maps URL",
    "Scraped At",
]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def _env_path(name: str, default: Path) -> Path:
    return Path(os.getenv(name, str(default))).expanduser().resolve()


@dataclass(frozen=True)
class Settings:
    input_file: Path = _env_path(
        "INPUT_FILE", BASE_DIR / "input" / "Google Maps Search Queries.xlsx"
    )
    output_file: Path = _env_path("OUTPUT_FILE", BASE_DIR / "output" / "output.xlsx")
    report_file: Path = _env_path("REPORT_FILE", BASE_DIR / "output" / "report.xlsx")
    checkpoint_file: Path = _env_path(
        "CHECKPOINT_FILE", BASE_DIR / "output" / "checkpoint.csv"
    )
    progress_file: Path = _env_path("PROGRESS_FILE", BASE_DIR / "output" / "progress.json")
    log_file: Path = _env_path("LOG_FILE", BASE_DIR / "logs" / "run.log")
    chrome_profile_dir: Path | None = None

    maps_url: str = os.getenv("MAPS_URL", "https://www.google.com/maps")
    headless: bool = _env_bool("HEADLESS", False)
    wait_timeout: int = _env_int("WAIT_TIMEOUT", 25)
    page_load_timeout: int = _env_int("PAGE_LOAD_TIMEOUT", 60)
    scroll_pause_seconds: float = _env_float("SCROLL_PAUSE_SECONDS", 1.25)
    scroll_idle_rounds: int = _env_int("SCROLL_IDLE_ROUNDS", 6)
    max_results_per_query: int = _env_int("MAX_RESULTS_PER_QUERY", 0)
    start_at_query: int = _env_int("START_AT_QUERY", 0)
    max_queries: int = _env_int("MAX_QUERIES", 0)

    scrape_websites: bool = _env_bool("SCRAPE_WEBSITES", True)
    website_timeout: int = _env_int("WEBSITE_TIMEOUT", 12)
    website_max_pages: int = _env_int("WEBSITE_MAX_PAGES", 6)

    request_delay_seconds: float = _env_float("REQUEST_DELAY_SECONDS", 0.25)
    browser_delay_seconds: float = _env_float("BROWSER_DELAY_SECONDS", 0.35)
