from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd
from tqdm import tqdm

from config import Settings
from read_excel import SearchQuery, mark_query_status_completed, read_search_queries
from scraper.extract_business import BusinessRecord
from scraper.google_maps import GoogleMapsScraper
from scraper.scroll import normalize_maps_url
from utils.duplicate import remove_duplicates
from utils.progress import ProgressStore
from utils.report import generate_report
from utils.save_excel import (
    append_record_output,
    append_checkpoint,
    load_checkpoint,
    overwrite_checkpoint,
    save_output,
)
from utils.clean_existing_data import clean_output_tree
from website.email_scraper import scrape_website


LOGGER = logging.getLogger(__name__)
DEFAULT_CATEGORY_PRIORITY = (
    "AC Technician",
    "Electrician",
    "Driver",
    "Motor Mechanic",
    "Plumber",
)
DEFAULT_COUNTRY_PRIORITY = ("USA", "Netherlands")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape Google Maps business data for every Category x City query."
    )
    parser.add_argument("--input", type=Path, default=None, help="Input Excel workbook.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output location. Category folders are created in this directory, or beside this file path.",
    )
    parser.add_argument("--report", type=Path, default=None, help="Summary report Excel file.")
    parser.add_argument("--checkpoint", type=Path, default=None, help="Checkpoint CSV file.")
    parser.add_argument("--progress", type=Path, default=None, help="Progress JSON file.")
    parser.add_argument("--sheet", default=0, help="Excel sheet name or zero-based sheet index.")
    parser.add_argument("--headless", action="store_true", help="Run Chrome in headless mode.")
    parser.add_argument("--profile-dir", type=Path, default=None, help="Chrome user profile directory.")
    parser.add_argument("--max-results-per-query", type=int, default=None)
    parser.add_argument("--start-at-query", type=int, default=None)
    parser.add_argument("--max-queries", type=int, default=None)
    parser.add_argument(
        "--countries",
        nargs="+",
        default=None,
        help='Only run these countries, e.g. --countries USA Netherlands or --countries "USA,Netherlands".',
    )
    parser.add_argument("--skip-websites", action="store_true", help="Skip website email/person scraping.")
    parser.add_argument("--fresh", action="store_true", help="Start fresh and overwrite progress files.")
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Create Excel/CSV/JSON deliverables from the checkpoint without opening Google Maps.",
    )
    parser.add_argument(
        "--clean-existing-data",
        action="store_true",
        help="Clean saved contact emails/contact-person values in checkpoint and output files.",
    )
    parser.add_argument(
        "--create-template",
        action="store_true",
        help="Create a blank sample input workbook and exit.",
    )
    return parser.parse_args()


def build_settings(args: argparse.Namespace) -> Settings:
    defaults = Settings()
    return Settings(
        input_file=(args.input or defaults.input_file).resolve(),
        output_file=(args.output or defaults.output_file).resolve(),
        report_file=(args.report or defaults.report_file).resolve(),
        checkpoint_file=(args.checkpoint or defaults.checkpoint_file).resolve(),
        progress_file=(args.progress or defaults.progress_file).resolve(),
        log_file=defaults.log_file,
        chrome_profile_dir=args.profile_dir.resolve() if args.profile_dir else defaults.chrome_profile_dir,
        maps_url=defaults.maps_url,
        headless=args.headless or defaults.headless,
        wait_timeout=defaults.wait_timeout,
        page_load_timeout=defaults.page_load_timeout,
        scroll_pause_seconds=defaults.scroll_pause_seconds,
        scroll_idle_rounds=defaults.scroll_idle_rounds,
        max_results_per_query=(
            args.max_results_per_query
            if args.max_results_per_query is not None
            else defaults.max_results_per_query
        ),
        start_at_query=(
            args.start_at_query if args.start_at_query is not None else defaults.start_at_query
        ),
        max_queries=args.max_queries if args.max_queries is not None else defaults.max_queries,
        scrape_websites=defaults.scrape_websites and not args.skip_websites,
        website_timeout=defaults.website_timeout,
        website_max_pages=defaults.website_max_pages,
        request_delay_seconds=defaults.request_delay_seconds,
        browser_delay_seconds=defaults.browser_delay_seconds,
    )


def configure_logging(settings: Settings) -> None:
    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(settings.log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def main() -> None:
    args = parse_args()
    settings = build_settings(args)
    configure_logging(settings)

    if args.create_template:
        create_input_template(settings.input_file)
        LOGGER.info("Created input template: %s", settings.input_file)
        return

    if args.clean_existing_data:
        clean_stats = clean_output_tree(settings.output_file.parent, settings.checkpoint_file)
        LOGGER.info(
            "Cleaned existing data: %s/%s files changed, %s rows checked, "
            "%s emails changed, %s contact people changed",
            clean_stats.files_changed,
            clean_stats.files_seen,
            clean_stats.rows_seen,
            clean_stats.emails_changed,
            clean_stats.contact_people_changed,
        )
        if not args.export_only:
            return

    if args.export_only:
        records = load_checkpoint(settings.checkpoint_file)
        save_final_outputs(records, settings)
        return

    sheet = _parse_sheet(args.sheet)
    queries = read_search_queries(
        settings.input_file,
        sheet_name=sheet,
        start_at=settings.start_at_query,
        max_queries=settings.max_queries,
        countries=_parse_country_filters(args.countries),
        category_priority=DEFAULT_CATEGORY_PRIORITY,
        country_priority=DEFAULT_COUNTRY_PRIORITY,
    )
    LOGGER.info("Loaded %s search queries from %s", len(queries), settings.input_file)
    LOGGER.info(
        "Category priority for this run: %s",
        ", ".join(DEFAULT_CATEGORY_PRIORITY),
    )
    LOGGER.info(
        "Country priority for this run: %s",
        ", ".join(DEFAULT_COUNTRY_PRIORITY),
    )

    progress = ProgressStore.load(settings.progress_file)
    records: list[BusinessRecord] = []
    if args.fresh:
        progress.reset()
        overwrite_checkpoint([], settings.checkpoint_file)
    else:
        records = load_checkpoint(settings.checkpoint_file)
        progress.processed_maps_urls.update(
            normalize_maps_url(record.maps_url) for record in records if record.maps_url
        )
        LOGGER.info("Loaded %s checkpoint records", len(records))

    with GoogleMapsScraper(settings) as maps:
        for query in tqdm(queries, desc="Search queries", unit="query"):
            if query.key in progress.completed_queries:
                mark_input_status_done(query, settings, sheet, progress)
                continue
            try:
                links = search_and_collect_with_retry(maps, query, progress)
            except Exception as exc:
                LOGGER.exception("Search failed for %s", query.text)
                progress.record_error("search", query.key, exc)
                continue

            for link in tqdm(links, desc=query.text[:40], unit="business", leave=False):
                normalized_link = normalize_maps_url(link)
                if normalized_link in progress.processed_maps_urls:
                    continue
                try:
                    record = extract_business_with_retry(maps, normalized_link, query, progress)
                    if not record.firm_name:
                        progress.mark_business_processed(normalized_link)
                        continue
                    enrich_from_website(record, settings)
                    records.append(record)
                    append_checkpoint(record, settings.checkpoint_file)
                    write_live_output(record, settings, progress)
                    progress.mark_business_processed(normalized_link)
                except Exception as exc:
                    LOGGER.exception("Business extraction failed for %s", normalized_link)
                    progress.record_error("business", normalized_link, exc)
                    continue

            progress.mark_query_completed(query.key)
            mark_input_status_done(query, settings, sheet, progress)

    save_final_outputs(records, settings)


def save_final_outputs(records: list[BusinessRecord], settings: Settings) -> None:
    unique_records = remove_duplicates(records)
    output_paths = save_output(unique_records, settings.output_file)
    generate_report(unique_records, settings.report_file)

    LOGGER.info("Done. Saved %s unique records", len(unique_records))
    LOGGER.info("Category Excel folders saved to %s", output_paths.base_dir)
    LOGGER.info("Report saved to %s", settings.report_file)
    LOGGER.info("Checkpoint kept unchanged at %s", settings.checkpoint_file)


def write_live_output(
    record: BusinessRecord, settings: Settings, progress: ProgressStore
) -> None:
    try:
        path = append_record_output(record, settings.output_file)
    except Exception as exc:
        LOGGER.exception("Live Excel export failed for %s", record.search_query)
        progress.record_error("live_export", record.search_query or record.maps_url, exc)
        return
    if path:
        LOGGER.debug("Updated live Excel output: %s", path)


def mark_input_status_done(
    query: SearchQuery,
    settings: Settings,
    sheet: str | int | None,
    progress: ProgressStore,
) -> None:
    try:
        updated = mark_query_status_completed(settings.input_file, sheet, query)
    except Exception as exc:
        LOGGER.exception("Input status update failed for %s", query.text)
        progress.record_error("status_update", query.key, exc)
        return

    if updated:
        LOGGER.debug("Marked input status Done for %s", query.text)


def search_and_collect_with_retry(
    maps: GoogleMapsScraper, query: SearchQuery, progress: ProgressStore
) -> list[str]:
    for attempt in range(2):
        try:
            return maps.search_and_collect(query)
        except Exception as exc:
            if attempt == 0 and _looks_like_lost_browser_session(exc):
                LOGGER.warning("Chrome session was lost. Restarting and retrying %s", query.text)
                progress.record_error("browser_restart", query.key, exc)
                maps.restart()
                continue
            raise
    return []


def extract_business_with_retry(
    maps: GoogleMapsScraper,
    maps_url: str,
    query: SearchQuery,
    progress: ProgressStore,
) -> BusinessRecord:
    for attempt in range(2):
        try:
            return maps.extract_business(maps_url, query)
        except Exception as exc:
            if attempt == 0 and _looks_like_lost_browser_session(exc):
                LOGGER.warning("Chrome session was lost. Restarting and retrying %s", maps_url)
                progress.record_error("browser_restart", maps_url, exc)
                maps.restart()
                continue
            raise
    return BusinessRecord()


def _looks_like_lost_browser_session(error: Exception) -> bool:
    text = str(error).lower()
    markers = [
        "invalid session id",
        "chrome not reachable",
        "disconnected",
        "no such window",
        "target window already closed",
        "web view not found",
    ]
    return any(marker in text for marker in markers)


def enrich_from_website(record: BusinessRecord, settings: Settings) -> None:
    if not settings.scrape_websites or not record.website_url:
        return
    result = scrape_website(
        record.website_url,
        company_name=record.firm_name,
        timeout=settings.website_timeout,
        max_pages=settings.website_max_pages,
        delay_seconds=settings.request_delay_seconds,
    )
    if result.primary_email and not record.contact_email:
        record.contact_email = result.primary_email
    if result.contact_person and not record.contact_person_name:
        record.contact_person_name = result.contact_person


def _parse_sheet(value: str) -> str | int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _parse_country_filters(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    countries: list[str] = []
    for value in values:
        countries.extend(country.strip() for country in value.split(",") if country.strip())
    return countries or None


def create_input_template(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "Category",
        "USA",
        "Dubai/UAE",
        "Italy",
        "France",
        "Netherlands",
        "Switzerland",
        "Spain",
        "Canada",
        "UK",
        "Australia",
        "Germany",
    ]
    sample = pd.DataFrame(
        [
            {
                "Category": "AC Technician",
                "USA": "New York",
                "Dubai/UAE": "Dubai",
                "Italy": "Rome",
                "France": "Paris",
                "Netherlands": "Amsterdam",
                "Switzerland": "Zurich",
                "Spain": "Madrid",
                "Canada": "Toronto",
                "UK": "London",
                "Australia": "Sydney",
                "Germany": "Berlin",
            }
        ],
        columns=columns,
    )
    sample.to_excel(path, index=False)


if __name__ == "__main__":
    main()
