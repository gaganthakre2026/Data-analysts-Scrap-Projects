from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement


PHONE_RE = re.compile(r"(\+?\d[\d\s().-]{6,}\d)")


@dataclass
class BusinessRecord:
    firm_name: str = ""
    contact_number: str = ""
    contact_email: str = ""
    contact_person_name: str = ""
    address: str = ""
    website_url: str = ""
    category: str = ""
    city: str = ""
    state_province: str = ""
    country: str = ""
    search_query: str = ""
    maps_url: str = ""
    scraped_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def to_output_dict(self, serial_number: int | None = None) -> dict[str, str | int]:
        return {
            "Company Name": self.firm_name,
            "Contact Number": self.contact_number,
            "Contact Email": self.contact_email,
            "Contact Person Name": self.contact_person_name,
            "Full Address": self.address,
            "Website URL": self.website_url,
        }

    def to_checkpoint_dict(self) -> dict[str, str]:
        return {
            "Firm Name": self.firm_name,
            "Contact Number": self.contact_number,
            "Contact Email": self.contact_email,
            "Contact Person Name": self.contact_person_name,
            "Address": self.address,
            "City": self.city,
            "State / Province": self.state_province,
            "Country": self.country,
            "Website URL": self.website_url,
            "Category": self.category,
            "Search Query": self.search_query,
            "Maps URL": self.maps_url,
            "Scraped At": self.scraped_at,
        }

    @classmethod
    def from_dict(cls, row: dict[str, object]) -> "BusinessRecord":
        return cls(
            firm_name=str(row.get("Firm Name", "") or "").strip(),
            contact_number=str(row.get("Contact Number", "") or "").strip(),
            contact_email=str(row.get("Contact Email", "") or "").strip(),
            contact_person_name=str(row.get("Contact Person Name", "") or "").strip(),
            address=str(row.get("Address", "") or "").strip(),
            website_url=str(row.get("Website URL", "") or "").strip(),
            category=str(row.get("Category", "") or "").strip(),
            city=str(row.get("City", "") or "").strip(),
            state_province=str(row.get("State / Province", "") or "").strip(),
            country=str(row.get("Country", "") or "").strip(),
            search_query=str(row.get("Search Query", "") or "").strip(),
            maps_url=str(row.get("Maps URL", "") or "").strip(),
            scraped_at=str(row.get("Scraped At", "") or "").strip(),
        )


def extract_current_place(driver: WebDriver) -> BusinessRecord:
    name = _first_text(
        driver,
        [
            "h1.DUwDvf",
            "h1[aria-level='1']",
            "h1",
        ],
    )
    address = _extract_labeled_value(
        driver,
        [
            "button[data-item-id='address']",
            "button[aria-label^='Address:']",
            "button[data-tooltip='Copy address']",
        ],
        ["Address:"],
    )
    phone = _extract_labeled_value(
        driver,
        [
            "button[data-item-id^='phone:tel:']",
            "button[aria-label^='Phone:']",
            "button[data-tooltip='Copy phone number']",
        ],
        ["Phone:"],
    )
    website = _first_href(
        driver,
        [
            "a[data-item-id='authority']",
            "a[aria-label^='Website:']",
            "a[data-tooltip='Open website']",
            "a[href^='http']:has(span)",
        ],
    )

    if not phone:
        phone = _extract_phone_from_visible_text(driver)

    return BusinessRecord(
        firm_name=clean_text(name),
        contact_number=normalize_phone(phone),
        address=clean_text(address),
        website_url=normalize_website(website),
        maps_url=driver.current_url,
    )


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def normalize_phone(value: str | None) -> str:
    text = clean_text(value)
    if not text:
        return ""
    match = PHONE_RE.search(text)
    if match:
        text = match.group(1)
    text = re.sub(r"\s+", " ", text).strip(" .,-")
    return text


def normalize_website(value: str | None) -> str:
    text = clean_text(value)
    if not text:
        return ""
    if text.startswith("//"):
        text = f"https:{text}"
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = f"https://{text}"
    parsed = urlparse(text)
    if not parsed.netloc:
        return ""
    return parsed._replace(fragment="").geturl().rstrip("/")


def _first_text(driver: WebDriver, selectors: list[str]) -> str:
    for selector in selectors:
        try:
            elements = driver.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            continue
        for element in elements:
            text = clean_text(element.text)
            if text:
                return text
    return ""


def _first_href(driver: WebDriver, selectors: list[str]) -> str:
    for selector in selectors:
        try:
            elements = driver.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            continue
        for element in elements:
            href = clean_text(element.get_attribute("href"))
            if href and _looks_like_external_website(href):
                return href
    return ""


def _extract_labeled_value(
    driver: WebDriver, selectors: list[str], aria_prefixes: list[str]
) -> str:
    for selector in selectors:
        try:
            elements = driver.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            continue
        for element in elements:
            value = _value_from_element(element, aria_prefixes)
            if value:
                return value
    return ""


def _value_from_element(element: WebElement, aria_prefixes: list[str]) -> str:
    label = clean_text(element.get_attribute("aria-label"))
    for prefix in aria_prefixes:
        if label.lower().startswith(prefix.lower()):
            return clean_text(label[len(prefix) :])

    text = clean_text(element.text)
    for prefix in aria_prefixes:
        if text.lower().startswith(prefix.lower()):
            return clean_text(text[len(prefix) :])
    return text


def _extract_phone_from_visible_text(driver: WebDriver) -> str:
    try:
        text = driver.find_element(By.TAG_NAME, "body").text
    except Exception:
        return ""
    match = PHONE_RE.search(text)
    return match.group(1) if match else ""


def _looks_like_external_website(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if not parsed.scheme.startswith("http"):
        return False
    if "google." in host or "gstatic." in host:
        return False
    return True
