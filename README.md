# Google Maps Business Data Scraper

This project reads an Excel workbook of `Category x Country/City` searches, opens Google Maps with Selenium, collects business result links, extracts business details, optionally visits each business website for emails/contact-person hints, deduplicates records for export, creates category/country/city Excel deliverables, and writes a summary report.

## Folder Layout

```text
GoogleMapsProject/
|-- input/
|   `-- Google Maps Search Queries.xlsx
|-- output/
|   |-- output.xlsx
|   |-- report.xlsx
|   |-- checkpoint.csv
|   `-- progress.json
|-- scraper/
|-- website/
|-- utils/
|-- config.py
|-- main.py
|-- read_excel.py
|-- requirements.txt
`-- README.md
```

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Install Google Chrome before running. The project uses `webdriver-manager` to download the matching ChromeDriver automatically.

## Input Format

Put the workbook here:

```text
input/Google Maps Search Queries.xlsx
```

The reader supports two layouts:

- Row-wise: each category row has one city per country column.
- Cartesian: category names are listed in the `Category` column and each country column contains an independent city list. This matches the supplied workbook; every category is searched against every city in every country column.

Example:

| Category | USA | UK | France |
|---|---|---|---|
| AC Technician | New York | London | Paris |
| Dentist | Chicago | Manchester | Lyon |

Searches include the country for better Google Maps location accuracy:

```text
AC Technician in New York, United States
Dentist in Manchester, United Kingdom
```

## Run

Small test run first:

```powershell
python main.py --max-queries 2 --max-results-per-query 5
```

Full run:

```powershell
python main.py
```

By default, the full run is continuous, not random. It processes categories in
this order:

```text
AC Technician
Electrician
Driver
Motor Mechanic
Plumber
```

Inside each category, the United States is processed first, then Netherlands,
then the remaining countries. To run only the United States and Netherlands:

```powershell
python main.py --countries USA Netherlands
```

Headless Chrome:

```powershell
python main.py --headless
```

Skip website email/contact-person scraping:

```powershell
python main.py --skip-websites
```

Create category/country/city Excel deliverables from the saved checkpoint without scraping:

```powershell
python main.py --export-only
```

Clean saved contact emails/contact-person values in the checkpoint and existing output files:

```powershell
python main.py --clean-existing-data
```

Clean old data first, then regenerate deliverables from the checkpoint:

```powershell
python main.py --clean-existing-data --export-only
```

Start over and overwrite progress files:

```powershell
python main.py --fresh
```

Resume is automatic. If the browser crashes or Google blocks the session, rerun:

```powershell
python main.py
```

## Output

`output/` contains one folder per service category. The standard category folders
and the `USA`, `Canada`, and `Australia` country folders are created automatically:

```text
output/
|-- AC Technician/
|   |-- USA/
|   |   `-- AC Technician in Aurora.xlsx
|   |-- Canada/
|   `-- Australia/
|-- Electrician/
|   |-- USA/
|   |-- Canada/
|   `-- Australia/
|-- Driver/
|   |-- USA/
|   |-- Canada/
|   `-- Australia/
|-- Motor Mechanic/
|   |-- USA/
|   |-- Canada/
|   `-- Australia/
`-- Plumber/
    |-- USA/
    |-- Canada/
    `-- Australia/
```

Inside each category folder, each country has its own folder. Inside each country
folder, every city with exported records has its own workbook:

```text
<Category Name> in <City Name>.xlsx
```

Examples:

```text
AC Technician in Aurora.xlsx
Electrician in Chicago.xlsx
Driver in Dallas.xlsx
Motor Mechanic in Toronto.xlsx
Plumber in Sydney.xlsx
```

Older converted files under `output/output/` are left in place for reference.

All final deliverables use exactly these columns:

```text
Company Name
Contact Number
Contact Email
Contact Person Name
Full Address
Website URL
```

`output/report.xlsx` contains:

- Total records
- Records with phone/email/website/contact person
- Country-wise count
- Category-wise count
- City-wise count
- Category x Country x City count

`output/checkpoint.csv` is written after each extracted business so long runs can resume safely. Final export reads from this checkpoint but does not rewrite it; do not use `--fresh` unless you intentionally want to reset progress and start over.

## Contact Rules

Website scraping ranks contact-person candidates in this order:

```text
Founder
CEO / Chief Executive Officer
Co-founder
Other leadership roles
```

Emails are only taken from website HTML or `mailto:` links. Placeholder,
generated-looking, script-artifact, and unrelated emails are filtered out before
they are saved or exported.

## Practical Notes

Google Maps can show CAPTCHA or unusual-traffic pages during large automated runs. If that happens, wait, lower the speed, run smaller batches, or continue later with the default resume behavior.

Useful environment variables:

```powershell
$env:MAX_RESULTS_PER_QUERY="100"
$env:SCROLL_PAUSE_SECONDS="2"
$env:WEBSITE_MAX_PAGES="4"
$env:SCRAPE_WEBSITES="false"
```
