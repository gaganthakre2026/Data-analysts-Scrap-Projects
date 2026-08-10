from __future__ import annotations

import csv
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from config import CHECKPOINT_COLUMNS, OUTPUT_COLUMNS
from scraper.extract_business import BusinessRecord
from website.contact_person import clean_contact_person_name
from website.email_scraper import is_valid_business_email


CATEGORY_FOLDERS = (
    "AC Technician",
    "Electrician",
    "Driver",
    "Motor Mechanic",
    "Plumber",
)
COUNTRY_FOLDERS = ("USA", "Canada", "Australia")
ROUTING_COLUMNS = ["Category", "Country", "City"]
WORKBOOK_SHEET_NAME = "Businesses"
PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,}$")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

COUNTRY_DISPLAY_FIXES = {
    "dubai": "United Arab Emirates",
    "dubai/uae": "United Arab Emirates",
    "uae": "United Arab Emirates",
    "united arab emirates": "United Arab Emirates",
    "usa": "USA",
    "us": "USA",
    "united states": "USA",
    "united states of america": "USA",
    "uk": "United Kingdom",
    "united kingdom": "United Kingdom",
    "swithzerland": "Switzerland",
    "switzerland": "Switzerland",
}


@dataclass(frozen=True)
class OutputPaths:
    base_dir: Path
    category_dirs: tuple[Path, ...]


def load_checkpoint(path: str | Path) -> list[BusinessRecord]:
    checkpoint = Path(path)
    if not checkpoint.exists():
        return []
    with checkpoint.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return [BusinessRecord.from_dict(row) for row in reader]


def append_checkpoint(record: BusinessRecord, path: str | Path) -> None:
    checkpoint = Path(path)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    exists = checkpoint.exists()
    with checkpoint.open("a", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECKPOINT_COLUMNS)
        if not exists:
            writer.writeheader()
        writer.writerow(record.to_checkpoint_dict())


def overwrite_checkpoint(records: list[BusinessRecord], path: str | Path) -> None:
    checkpoint = Path(path)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECKPOINT_COLUMNS)
        writer.writeheader()
        for record in records:
            writer.writerow(record.to_checkpoint_dict())


def save_output(records: list[BusinessRecord], output_file: str | Path) -> OutputPaths:
    output_path = Path(output_file)
    base_dir = output_path.parent if output_path.suffix else output_path

    base_dir.mkdir(parents=True, exist_ok=True)
    category_dirs = _ensure_category_country_dirs(base_dir)

    rows = [_record_to_output_row(record) for record in records]
    rows = [row for row in rows if any(row.values()) and row["Company Name"]]
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=[*ROUTING_COLUMNS, *OUTPUT_COLUMNS], keep="first")

    _write_city_workbooks(df, base_dir)

    return OutputPaths(
        base_dir=base_dir,
        category_dirs=category_dirs,
    )


def append_record_output(record: BusinessRecord, output_file: str | Path) -> Path | None:
    output_path = Path(output_file)
    base_dir = output_path.parent if output_path.suffix else output_path

    row = _record_to_output_row(record)
    if not row["Company Name"] or not row["Category"] or not row["Country"] or not row["City"]:
        return None

    workbook_path = (
        base_dir
        / _safe_filename(row["Category"])
        / _safe_filename(row["Country"])
        / _city_workbook_name(row["Category"], row["City"])
    )
    output_df = _merge_existing_output_rows(
        workbook_path,
        pd.DataFrame([row], columns=[*ROUTING_COLUMNS, *OUTPUT_COLUMNS])[OUTPUT_COLUMNS],
    )
    _write_workbook_safely(output_df, workbook_path)
    return workbook_path


def _record_to_output_row(record: BusinessRecord) -> dict[str, str]:
    country = _normalize_country_for_output(record.country)
    return {
        "Category": _clean_output_text(record.category) or "Uncategorized",
        "Country": country,
        "City": _clean_output_text(record.city),
        "Company Name": _clean_output_text(record.firm_name),
        "Contact Number": _valid_phone_or_blank(record.contact_number),
        "Contact Email": _valid_email_or_blank(
            record.contact_email,
            source_url=record.website_url,
            company_name=record.firm_name,
        ),
        "Contact Person Name": clean_contact_person_name(
            _clean_output_text(record.contact_person_name),
            _clean_output_text(record.firm_name),
        ),
        "Full Address": _clean_output_text(record.address),
        "Website URL": _valid_url_or_blank(record.website_url),
    }


def _ensure_category_country_dirs(base_dir: Path) -> tuple[Path, ...]:
    category_dirs: list[Path] = []
    for category in CATEGORY_FOLDERS:
        category_dir = base_dir / _safe_filename(category)
        category_dir.mkdir(parents=True, exist_ok=True)
        category_dirs.append(category_dir)
        for country in COUNTRY_FOLDERS:
            (category_dir / _safe_filename(country)).mkdir(parents=True, exist_ok=True)
    return tuple(category_dirs)


def _write_city_workbooks(df: pd.DataFrame, base_dir: Path) -> None:
    if df.empty:
        return

    excel_df = df[(df["Category"] != "") & (df["Country"] != "") & (df["City"] != "")]
    for category, category_df in excel_df.groupby("Category", sort=True, dropna=False):
        category_dir = base_dir / _safe_filename(category)
        category_dir.mkdir(parents=True, exist_ok=True)
        for country, country_df in category_df.groupby("Country", sort=True, dropna=False):
            country_dir = category_dir / _safe_filename(country)
            country_dir.mkdir(parents=True, exist_ok=True)
            for city, city_df in country_df.groupby("City", sort=True, dropna=False):
                workbook_path = country_dir / _city_workbook_name(category, city)
                output_df = _merge_existing_output_rows(workbook_path, city_df[OUTPUT_COLUMNS])
                _write_workbook_safely(output_df, workbook_path)


def _city_workbook_name(category: object, city: object) -> str:
    return f"{_safe_filename(category)} in {_safe_filename(city)}.xlsx"


def _merge_existing_output_rows(path: Path, new_rows: pd.DataFrame) -> pd.DataFrame:
    frames = []
    if path.exists():
        existing_rows = pd.read_excel(path, dtype=str).fillna("")
        frames.append(_output_columns_only(existing_rows))
    frames.append(_output_columns_only(new_rows))
    merged = pd.concat(frames, ignore_index=True)
    merged = merged[merged["Company Name"].astype(str).str.strip() != ""]
    return merged.drop_duplicates(subset=OUTPUT_COLUMNS, keep="first")


def _output_columns_only(df: pd.DataFrame) -> pd.DataFrame:
    output_df = df.copy()
    for column in OUTPUT_COLUMNS:
        if column not in output_df.columns:
            output_df[column] = ""
    output_df = output_df[OUTPUT_COLUMNS].fillna("")
    for column in OUTPUT_COLUMNS:
        output_df[column] = output_df[column].map(_clean_output_text)
    output_df["Contact Email"] = [
        _valid_email_or_blank(email, source_url=website, company_name=company_name)
        for email, website, company_name in zip(
            output_df["Contact Email"],
            output_df["Website URL"],
            output_df["Company Name"],
        )
    ]
    output_df["Contact Person Name"] = [
        clean_contact_person_name(person_name, company_name)
        for person_name, company_name in zip(
            output_df["Contact Person Name"],
            output_df["Company Name"],
        )
    ]
    return output_df


def _write_workbook_safely(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(delete=False, dir=path.parent, suffix=".xlsx") as temp_file:
        temp_path = Path(temp_file.name)

    try:
        with pd.ExcelWriter(temp_path, engine="openpyxl") as writer:
            df[OUTPUT_COLUMNS].to_excel(writer, index=False, sheet_name=WORKBOOK_SHEET_NAME)
        _format_workbook(temp_path)
        temp_path.replace(path)
    except Exception:
        with suppress(FileNotFoundError):
            temp_path.unlink()
        raise


def _format_workbook(path: Path) -> None:
    workbook = load_workbook(path)
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)

    widths = {
        "A": 34,
        "B": 20,
        "C": 34,
        "D": 28,
        "E": 55,
        "F": 42,
    }
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
        for column, width in widths.items():
            sheet.column_dimensions[column].width = width
    workbook.save(path)


def _clean_output_text(value: object) -> str:
    text = "" if value is None else str(value)
    text = CONTROL_CHARS_RE.sub("", text)
    return text.strip()


def _normalize_country_for_output(value: object) -> str:
    country = _clean_output_text(value)
    normalized = re.sub(r"\s+", " ", country.lower())
    return COUNTRY_DISPLAY_FIXES.get(normalized, country)


def _valid_email_or_blank(
    value: object, source_url: object = "", company_name: object = ""
) -> str:
    email = _clean_output_text(value)
    return (
        email
        if is_valid_business_email(
            email,
            source_url=_clean_output_text(source_url),
            company_name=_clean_output_text(company_name),
        )
        else ""
    )


def _valid_phone_or_blank(value: object) -> str:
    phone = _clean_output_text(value)
    if not phone or not PHONE_RE.fullmatch(phone):
        return ""
    digits = re.sub(r"\D+", "", phone)
    if len(digits) < 7 or len(digits) > 16:
        return ""
    return phone


def _valid_url_or_blank(value: object) -> str:
    url = _clean_output_text(value)
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    if "." not in parsed.netloc:
        return ""
    return url


def _safe_filename(value: object) -> str:
    name = INVALID_FILENAME_CHARS_RE.sub(" ", _clean_output_text(value))
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:150]
