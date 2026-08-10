from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd
from openpyxl import load_workbook


SERIAL_COLUMN_NAMES = {
    "sl",
    "sl.",
    "s.l.",
    "sno",
    "s.no",
    "s.no.",
    "serial",
    "serial no",
    "serial no.",
    "sr",
    "sr.",
    "sr no",
    "sr no.",
    "#",
}

CATEGORY_COLUMN_HINTS = {
    "category",
    "categories",
    "keyword",
    "keywords",
    "service",
    "services",
    "business category",
    "search category",
    "search query",
    "query",
}

COUNTRY_NAME_FIXES = {
    "dubai": "Dubai/UAE",
    "uae": "Dubai/UAE",
    "swithzerland": "Switzerland",
    "switzerland": "Switzerland",
}
STATUS_MATRIX_CONTROL_COLUMNS = {
    "category",
    "city",
    "country",
    "status",
}
PENDING_STATUS_VALUES = {
    "",
    "pending",
    "todo",
    "to do",
    "not done",
    "remaining",
}
COMPLETED_STATUS_VALUE = "Done"


@dataclass(frozen=True)
class SearchQuery:
    index: int
    category: str
    country: str
    city: str
    text: str
    status_row: int = 0
    status_column: str = ""

    @property
    def key(self) -> str:
        return f"{self.index}|{self.category}|{self.country}|{self.city}|{self.text}"


def read_search_queries(
    input_file: str | Path,
    sheet_name: str | int | None = 0,
    start_at: int = 0,
    max_queries: int = 0,
    countries: Iterable[str] | None = None,
    category_priority: Iterable[str] | None = None,
    country_priority: Iterable[str] | None = None,
) -> list[SearchQuery]:
    path = _resolve_input_file(Path(input_file))
    if not path.exists():
        raise FileNotFoundError(
            f"Input workbook not found: {path}. Put your Excel file in input/ "
            f"or pass --input \"C:\\path\\to\\file.xlsx\"."
        )

    df = pd.read_excel(path, sheet_name=sheet_name, dtype=str)
    if isinstance(df, dict):
        first_sheet = next(iter(df))
        df = df[first_sheet]

    df = _clean_frame(df)
    if df.empty:
        return []

    if _uses_status_matrix_layout(df):
        queries = _build_status_matrix_queries(df)
    else:
        category_col = _detect_category_column(df)
        city_columns = [
            col
            for col in df.columns
            if col != category_col and not _is_serial_column(col) and not df[col].isna().all()
        ]
        if not city_columns:
            raise ValueError("No country/city columns found in the input workbook.")

        if _uses_cartesian_layout(df, category_col, city_columns):
            queries = _build_cartesian_queries(df, category_col, city_columns)
        else:
            queries = _build_rowwise_queries(df, category_col, city_columns)

    queries = _filter_queries_by_country(queries, countries)
    queries = _prioritize_queries(queries, category_priority, country_priority)

    if start_at > 0:
        queries = [query for query in queries if query.index >= start_at]
    if max_queries > 0:
        queries = queries[:max_queries]
    return queries


def mark_query_status_completed(
    input_file: str | Path,
    sheet_name: str | int | None,
    query: SearchQuery,
) -> bool:
    if not query.status_row or not query.status_column:
        return False

    path = _resolve_input_file(Path(input_file))
    workbook = load_workbook(path)
    worksheet = _resolve_workbook_sheet(workbook, sheet_name)
    status_col = _find_header_column(worksheet, query.status_column)
    if not status_col:
        return False

    current_value = _clean_cell(worksheet.cell(query.status_row, status_col).value)
    if _is_completed_status(current_value):
        return True

    worksheet.cell(query.status_row, status_col).value = COMPLETED_STATUS_VALUE
    workbook.save(path)
    return True


def _uses_status_matrix_layout(df: pd.DataFrame) -> bool:
    columns = {_normalize_header(col) for col in df.columns}
    if "country" not in columns or "city" not in columns:
        return False
    return bool(_status_matrix_category_columns(df))


def _build_status_matrix_queries(df: pd.DataFrame) -> list[SearchQuery]:
    country_col = _find_column_by_normalized_name(df, "country")
    city_col = _find_column_by_normalized_name(df, "city")
    if not country_col or not city_col:
        return []

    category_columns = _status_matrix_category_columns(df)
    queries: list[SearchQuery] = []
    query_index = 0

    for row_index, row in df.iterrows():
        country = _normalize_country_name(row.get(country_col))
        city = _clean_cell(row.get(city_col))
        if not country or not city:
            continue

        for category_col in category_columns:
            category = _clean_cell(category_col)
            status = _clean_cell(row.get(category_col))
            excel_row = int(row_index) + 2
            if _is_pending_status(status):
                queries.append(
                    SearchQuery(
                        index=query_index,
                        category=category,
                        country=country,
                        city=city,
                        text=_build_query_text(category, city, country),
                        status_row=excel_row,
                        status_column=category_col,
                    )
                )
            query_index += 1

    return queries


def _status_matrix_category_columns(df: pd.DataFrame) -> list[str]:
    columns: list[str] = []
    for col in df.columns:
        normalized = _normalize_header(col)
        if _is_serial_column(col) or normalized in STATUS_MATRIX_CONTROL_COLUMNS:
            continue
        values = [_clean_cell(value) for value in df[col]]
        if any(_looks_like_status_value(value) for value in values):
            columns.append(col)
    return columns


def _find_column_by_normalized_name(df: pd.DataFrame, target: str) -> str:
    for col in df.columns:
        if _normalize_header(col) == target:
            return col
    return ""


def _resolve_workbook_sheet(workbook, sheet_name: str | int | None):
    if sheet_name is None:
        return workbook.worksheets[0]
    if isinstance(sheet_name, int):
        return workbook.worksheets[sheet_name]
    return workbook[sheet_name]


def _find_header_column(worksheet, header: str) -> int:
    for cell in worksheet[1]:
        if _clean_cell(cell.value) == header:
            return int(cell.column)
    return 0


def _looks_like_status_value(value: object) -> bool:
    status = _normalize_status(value)
    return not status or status in PENDING_STATUS_VALUES or _is_completed_status(status)


def _is_pending_status(value: object) -> bool:
    return _normalize_status(value) in PENDING_STATUS_VALUES


def _is_completed_status(value: object) -> bool:
    return _normalize_status(value) in {"done", "complete", "completed"}


def _normalize_status(value: object) -> str:
    return _normalize_header(_clean_cell(value))


def _build_cartesian_queries(
    df: pd.DataFrame, category_col: str, city_columns: list[str]
) -> list[SearchQuery]:
    categories = _dedupe_keep_order(
        _clean_cell(value) for value in df[category_col] if _clean_cell(value)
    )
    city_map = {
        _normalize_country_name(country_col): _dedupe_keep_order(
            city
            for value in df[country_col]
            for city in _split_city_cell(value)
            if city
        )
        for country_col in city_columns
    }

    queries: list[SearchQuery] = []
    query_index = 0
    for category in categories:
        for country, cities in city_map.items():
            for city in cities:
                queries.append(
                    SearchQuery(
                        index=query_index,
                        category=category,
                        country=country,
                        city=city,
                        text=_build_query_text(category, city, country),
                    )
                )
                query_index += 1
    return queries


def _build_rowwise_queries(
    df: pd.DataFrame, category_col: str, city_columns: list[str]
) -> list[SearchQuery]:
    queries: list[SearchQuery] = []
    query_index = 0
    for _, row in df.iterrows():
        category = _clean_cell(row.get(category_col))
        if not category:
            continue
        for country_col in city_columns:
            country = _normalize_country_name(country_col)
            for city in _split_city_cell(row.get(country_col)):
                queries.append(
                    SearchQuery(
                        index=query_index,
                        category=category,
                        country=country,
                        city=city,
                        text=_build_query_text(category, city, country),
                    )
                )
                query_index += 1
    return queries


def _uses_cartesian_layout(
    df: pd.DataFrame, category_col: str, city_columns: list[str]
) -> bool:
    category_values = [_clean_cell(value) for value in df[category_col]]
    category_count = sum(1 for value in category_values if value)
    if category_count == 0:
        return False

    rows_with_blank_category_and_city = 0
    for _, row in df.iterrows():
        if _clean_cell(row.get(category_col)):
            continue
        if any(_split_city_cell(row.get(city_col)) for city_col in city_columns):
            rows_with_blank_category_and_city += 1

    return rows_with_blank_category_and_city > 0


def _resolve_input_file(path: Path) -> Path:
    if path.exists():
        return path

    input_dir = path.parent
    if not input_dir.exists():
        return path

    excel_files = sorted(
        file
        for pattern in ("*.xlsx", "*.xls", "*.xlsm")
        for file in input_dir.glob(pattern)
        if not file.name.startswith("~$")
    )
    if len(excel_files) == 1:
        return excel_files[0]
    if len(excel_files) > 1:
        found = "\n".join(f"  - {file}" for file in excel_files)
        raise FileNotFoundError(
            f"Input workbook not found: {path}\n\nMultiple Excel files found in {input_dir}:\n"
            f"{found}\n\nRun again with --input \"path\\to\\the\\correct-file.xlsx\"."
        )
    return path


def _clean_frame(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df = df.dropna(how="all")
    cleaned_columns = []
    for col in df.columns:
        if isinstance(col, str) and col.startswith("Unnamed:"):
            cleaned_columns.append("")
        else:
            cleaned_columns.append(str(col).strip())
    df.columns = cleaned_columns
    df = df.loc[:, [bool(str(col).strip()) for col in df.columns]]
    for col in df.columns:
        df[col] = df[col].map(_clean_cell)
    return df.dropna(how="all")


def _detect_category_column(df: pd.DataFrame) -> str:
    normalized = {_normalize_header(col): col for col in df.columns}
    for hint in CATEGORY_COLUMN_HINTS:
        if hint in normalized:
            return normalized[hint]

    for col in df.columns:
        lowered = _normalize_header(col)
        if any(hint in lowered for hint in CATEGORY_COLUMN_HINTS):
            return col

    non_serial = [col for col in df.columns if not _is_serial_column(col)]
    if not non_serial:
        raise ValueError("Could not detect a category column in the input workbook.")

    first = non_serial[0]
    if _looks_numeric_series(df[first]) and len(non_serial) > 1:
        return non_serial[1]
    return first


def _split_city_cell(value: object) -> Iterable[str]:
    text = _clean_cell(value)
    if not text:
        return []
    pieces = re.split(r"[\n;|]+", text)
    return [piece.strip() for piece in pieces if piece.strip()]


def _clean_cell(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return re.sub(r"\s+", " ", text)


def _normalize_header(value: object) -> str:
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _normalize_country_name(value: object) -> str:
    country = str(value).strip()
    return COUNTRY_NAME_FIXES.get(_normalize_header(country), country)


def _filter_queries_by_country(
    queries: list[SearchQuery], countries: Iterable[str] | None
) -> list[SearchQuery]:
    country_values = [str(country) for country in countries or []]
    requested = [_country_filter_key(country) for country in country_values]
    requested = [country for country in requested if country]
    if not requested:
        return queries

    requested_set = set(requested)
    filtered = [
        query for query in queries if _country_filter_key(query.country) in requested_set
    ]
    if not filtered:
        available = ", ".join(_dedupe_keep_order(query.country for query in queries))
        requested_text = ", ".join(country_values)
        raise ValueError(
            f"No queries matched countries: {requested_text}. "
            f"Available countries: {available}"
        )
    return filtered


def _prioritize_queries(
    queries: list[SearchQuery],
    category_priority: Iterable[str] | None,
    country_priority: Iterable[str] | None,
) -> list[SearchQuery]:
    category_values = [str(category) for category in category_priority or []]
    category_keys = [_category_filter_key(category) for category in category_values]
    category_keys = [category for category in category_keys if category]

    country_values = [str(country) for country in country_priority or []]
    country_keys = [_country_filter_key(country) for country in country_values]
    country_keys = [country for country in country_keys if country]

    if not category_keys and not country_keys:
        return queries

    category_ranks = {
        category: index for index, category in enumerate(category_keys)
    }
    country_ranks = {country: index for index, country in enumerate(country_keys)}
    category_fallback_rank = len(category_ranks)
    country_fallback_rank = len(country_ranks)

    return [
        query
        for _, query in sorted(
            enumerate(queries),
            key=lambda item: (
                category_ranks.get(
                    _category_filter_key(item[1].category),
                    category_fallback_rank,
                ),
                country_ranks.get(
                    _country_filter_key(item[1].country),
                    country_fallback_rank,
                ),
                item[0],
            ),
        )
    ]


def _country_filter_key(value: object) -> str:
    country = _normalize_header(value).replace(".", "")
    aliases = {
        "holland": "netherlands",
        "netherland": "netherlands",
        "netherlands": "netherlands",
        "nl": "netherlands",
        "u s": "united states",
        "us": "united states",
        "usa": "united states",
        "u s a": "united states",
        "united states": "united states",
        "united states of america": "united states",
    }
    return aliases.get(country, country)


def _category_filter_key(value: object) -> str:
    return _normalize_header(value)


def _build_query_text(category: str, city: str, country: str) -> str:
    country_for_query = {
        "USA": "United States",
        "UK": "United Kingdom",
        "Dubai/UAE": "United Arab Emirates",
    }.get(country, country)
    return f"{category} in {city}, {country_for_query}"


def _dedupe_keep_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        clean = _clean_cell(value)
        if clean and clean not in seen:
            output.append(clean)
            seen.add(clean)
    return output


def _is_serial_column(column: object) -> bool:
    header = _normalize_header(column).replace("_", " ")
    return header in SERIAL_COLUMN_NAMES


def _looks_numeric_series(series: pd.Series) -> bool:
    non_empty = [value for value in series if str(value).strip()]
    if not non_empty:
        return False
    numeric_count = sum(1 for value in non_empty if str(value).strip().isdigit())
    return numeric_count / len(non_empty) >= 0.85
