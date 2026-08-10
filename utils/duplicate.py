from __future__ import annotations

import re
from urllib.parse import urlparse

from scraper.extract_business import BusinessRecord


def remove_duplicates(records: list[BusinessRecord]) -> list[BusinessRecord]:
    unique: list[BusinessRecord] = []
    seen_websites: set[str] = set()
    seen_name_phone: set[tuple[str, str]] = set()
    seen_name_address: set[tuple[str, str]] = set()
    seen_exact: set[tuple[str, str, str, str, str]] = set()

    for record in records:
        name = _normalize_text(record.firm_name)
        phone = _normalize_phone(record.contact_number)
        email = _normalize_text(record.contact_email)
        website = _normalize_website(record.website_url)
        address = _normalize_text(record.address)

        exact_key = (name, phone, email, website, address)
        duplicate = bool(exact_key in seen_exact and any(exact_key))

        if website and website in seen_websites:
            duplicate = True
        if name and phone and (name, phone) in seen_name_phone:
            duplicate = True
        if name and address and (name, address) in seen_name_address:
            duplicate = True

        if duplicate:
            continue

        unique.append(record)
        if any(exact_key):
            seen_exact.add(exact_key)
        if website:
            seen_websites.add(website)
        if name and phone:
            seen_name_phone.add((name, phone))
        if name and address:
            seen_name_address.add((name, address))

    return unique


def _normalize_text(value: str) -> str:
    return re.sub(r"\W+", "", (value or "").lower())


def _normalize_phone(value: str) -> str:
    return re.sub(r"\D+", "", value or "")


def _normalize_website(value: str) -> str:
    text = (value or "").strip().lower()
    if not text:
        return ""
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = parsed.netloc.removeprefix("www.")
    path = parsed.path.rstrip("/")
    return f"{host}{path}"
