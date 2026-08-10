from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from scraper.extract_business import BusinessRecord


def generate_report(records: list[BusinessRecord], report_file: str | Path) -> None:
    report_path = Path(report_file)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame([record.to_checkpoint_dict() for record in records])

    summary = pd.DataFrame(
        [
            {"Metric": "Total Records", "Value": len(df)},
            {"Metric": "With Phone", "Value": int(df.get("Contact Number", pd.Series()).ne("").sum())},
            {"Metric": "With Email", "Value": int(df.get("Contact Email", pd.Series()).ne("").sum())},
            {"Metric": "With Website", "Value": int(df.get("Website URL", pd.Series()).ne("").sum())},
            {
                "Metric": "With Contact Person",
                "Value": int(df.get("Contact Person Name", pd.Series()).ne("").sum()),
            },
        ]
    )

    with pd.ExcelWriter(report_path, engine="openpyxl") as writer:
        summary.to_excel(writer, index=False, sheet_name="Summary")
        _count_sheet(df, ["Country"]).to_excel(writer, index=False, sheet_name="Country Count")
        _count_sheet(df, ["Category"]).to_excel(writer, index=False, sheet_name="Category Count")
        _count_sheet(df, ["Country", "City"]).to_excel(writer, index=False, sheet_name="City Count")
        _count_sheet(df, ["Category", "Country", "City"]).to_excel(
            writer, index=False, sheet_name="Query Count"
        )
    _format_report(report_path)


def _count_sheet(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if df.empty or any(column not in df.columns for column in columns):
        return pd.DataFrame(columns=columns + ["Total Records"])
    return (
        df.groupby(columns, dropna=False)
        .size()
        .reset_index(name="Total Records")
        .sort_values("Total Records", ascending=False)
    )


def _format_report(path: Path) -> None:
    workbook = load_workbook(path)
    header_fill = PatternFill("solid", fgColor="385723")
    header_font = Font(color="FFFFFF", bold=True)
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
        for column_cells in sheet.columns:
            max_len = max(len(str(cell.value or "")) for cell in column_cells)
            sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 14), 55)
    workbook.save(path)

