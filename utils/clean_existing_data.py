from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from openpyxl import load_workbook

from config import Settings
from website.contact_person import clean_contact_person_name
from website.email_scraper import is_valid_business_email


EMAIL_COLUMN = "Contact Email"
PERSON_COLUMN = "Contact Person Name"
WEBSITE_COLUMN = "Website URL"
COMPANY_COLUMNS = ("Company Name", "Firm Name")
DATA_EXTENSIONS = {".csv", ".json", ".xlsx"}


@dataclass
class CleanStats:
    files_seen: int = 0
    files_changed: int = 0
    rows_seen: int = 0
    emails_changed: int = 0
    contact_people_changed: int = 0

    def add(self, other: "CleanStats") -> None:
        self.files_seen += other.files_seen
        self.files_changed += other.files_changed
        self.rows_seen += other.rows_seen
        self.emails_changed += other.emails_changed
        self.contact_people_changed += other.contact_people_changed


def clean_output_tree(output_dir: str | Path, checkpoint_file: str | Path = "") -> CleanStats:
    base_dir = Path(output_dir)
    stats = CleanStats()
    processed: set[Path] = set()

    checkpoint = Path(checkpoint_file) if checkpoint_file else None
    if checkpoint and checkpoint.exists():
        checkpoint_stats = clean_csv_file(checkpoint)
        stats.add(checkpoint_stats)
        processed.add(checkpoint.resolve())

    if not base_dir.exists():
        return stats

    for path in sorted(base_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in DATA_EXTENSIONS:
            continue
        if path.name.startswith("~$"):
            continue
        resolved = path.resolve()
        if resolved in processed:
            continue

        if path.suffix.lower() == ".xlsx":
            file_stats = clean_excel_file(path)
        elif path.suffix.lower() == ".csv":
            file_stats = clean_csv_file(path)
        else:
            file_stats = clean_json_file(path)
        stats.add(file_stats)

    return stats


def clean_csv_file(path: str | Path) -> CleanStats:
    csv_path = Path(path)
    stats = CleanStats(files_seen=1)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if not _has_cleanable_columns(fieldnames):
            return stats
        rows = list(reader)

    changed = False
    for row in rows:
        stats.rows_seen += 1
        changed = _clean_mapping_row(row, stats) or changed

    if changed:
        with NamedTemporaryFile(
            "w",
            delete=False,
            dir=csv_path.parent,
            suffix=".csv",
            encoding="utf-8-sig",
            newline="",
        ) as temp_file:
            temp_path = Path(temp_file.name)
            writer = csv.DictWriter(temp_file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        temp_path.replace(csv_path)
        stats.files_changed = 1

    return stats


def clean_excel_file(path: str | Path) -> CleanStats:
    workbook_path = Path(path)
    stats = CleanStats(files_seen=1)
    workbook = load_workbook(workbook_path)
    changed = False

    for sheet in workbook.worksheets:
        header_map = _excel_header_map(sheet)
        if not _has_cleanable_columns(header_map.keys()):
            continue

        email_col = header_map.get(EMAIL_COLUMN)
        person_col = header_map.get(PERSON_COLUMN)
        website_col = header_map.get(WEBSITE_COLUMN)
        company_col = next(
            (header_map[column] for column in COMPANY_COLUMNS if column in header_map),
            None,
        )

        for row_index in range(2, sheet.max_row + 1):
            stats.rows_seen += 1
            company_name = _cell_text(sheet, row_index, company_col)
            website_url = _cell_text(sheet, row_index, website_col)

            if email_col:
                old_email = _cell_text(sheet, row_index, email_col)
                new_email = _clean_email(old_email, website_url, company_name)
                if old_email != new_email:
                    sheet.cell(row=row_index, column=email_col).value = new_email
                    stats.emails_changed += 1
                    changed = True

            if person_col:
                old_person = _cell_text(sheet, row_index, person_col)
                new_person = clean_contact_person_name(old_person, company_name)
                if old_person != new_person:
                    sheet.cell(row=row_index, column=person_col).value = new_person
                    stats.contact_people_changed += 1
                    changed = True

    if changed:
        workbook.save(workbook_path)
        stats.files_changed = 1

    return stats


def clean_json_file(path: str | Path) -> CleanStats:
    json_path = Path(path)
    stats = CleanStats(files_seen=1)
    try:
        with json_path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return stats

    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        return stats
    if not any(_has_cleanable_columns(item.keys()) for item in data):
        return stats

    changed = False
    for row in data:
        stats.rows_seen += 1
        changed = _clean_mapping_row(row, stats) or changed

    if changed:
        with NamedTemporaryFile(
            "w",
            delete=False,
            dir=json_path.parent,
            suffix=".json",
            encoding="utf-8",
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(data, temp_file, ensure_ascii=False, indent=2)
            temp_file.write("\n")
        temp_path.replace(json_path)
        stats.files_changed = 1

    return stats


def _clean_mapping_row(row: dict[str, Any], stats: CleanStats) -> bool:
    changed = False
    company_name = _company_name(row)
    website_url = _text(row.get(WEBSITE_COLUMN, ""))

    if EMAIL_COLUMN in row:
        old_email = _text(row.get(EMAIL_COLUMN, ""))
        new_email = _clean_email(old_email, website_url, company_name)
        if old_email != new_email:
            row[EMAIL_COLUMN] = new_email
            stats.emails_changed += 1
            changed = True

    if PERSON_COLUMN in row:
        old_person = _text(row.get(PERSON_COLUMN, ""))
        new_person = clean_contact_person_name(old_person, company_name)
        if old_person != new_person:
            row[PERSON_COLUMN] = new_person
            stats.contact_people_changed += 1
            changed = True

    return changed


def _clean_email(email: str, website_url: str, company_name: str) -> str:
    return (
        email
        if is_valid_business_email(
            email,
            source_url=website_url,
            company_name=company_name,
        )
        else ""
    )


def _excel_header_map(sheet: Any) -> dict[str, int]:
    headers: dict[str, int] = {}
    for cell in sheet[1]:
        header = _text(cell.value)
        if header:
            headers[header] = int(cell.column)
    return headers


def _has_cleanable_columns(columns: Any) -> bool:
    column_set = set(columns)
    return EMAIL_COLUMN in column_set or PERSON_COLUMN in column_set


def _cell_text(sheet: Any, row: int, column: int | None) -> str:
    if not column:
        return ""
    return _text(sheet.cell(row=row, column=column).value)


def _company_name(row: dict[str, Any]) -> str:
    for column in COMPANY_COLUMNS:
        value = _text(row.get(column, ""))
        if value:
            return value
    return ""


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def parse_args() -> argparse.Namespace:
    defaults = Settings()
    parser = argparse.ArgumentParser(
        description="Clean existing output/checkpoint contact email and contact person fields."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=defaults.output_file.parent,
        help="Output directory containing generated data files.",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=defaults.checkpoint_file,
        help="Checkpoint CSV to clean before scanning the output directory.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    stats = clean_output_tree(args.output_dir, args.checkpoint)
    print(
        "Cleaned existing data: "
        f"{stats.files_changed}/{stats.files_seen} files changed, "
        f"{stats.rows_seen} rows checked, "
        f"{stats.emails_changed} emails changed, "
        f"{stats.contact_people_changed} contact people changed."
    )


if __name__ == "__main__":
    main()
