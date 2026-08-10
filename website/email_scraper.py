from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import unquote, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

from website.contact_person import (
    ContactPersonCandidate,
    extract_contact_person_candidates_from_html,
    select_contact_person,
)


LOGGER = logging.getLogger(__name__)

EMAIL_RE = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,24}\b",
    re.IGNORECASE,
)

PAGE_HINTS = (
    "contact",
    "about",
    "team",
    "staff",
    "leadership",
    "management",
    "owner",
    "impressum",
    "imprint",
)

BLOCKED_EMAIL_DOMAIN_SUFFIXES = (
    "sentry.io",
    "wixpress.com",
    "emailaddress.com",
    "example.com",
    "example.org",
    "example.net",
    "domain.com",
    "email.com",
    "mailservice.com",
    "mybusiness.com",
    "test.com",
    "localhost",
)
PUBLIC_EMAIL_DOMAIN_SUFFIXES = (
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.uk",
    "hotmail.com",
    "outlook.com",
    "live.com",
    "msn.com",
    "aol.com",
    "icloud.com",
    "me.com",
    "mac.com",
    "proton.me",
    "protonmail.com",
    "zoho.com",
    "mail.com",
    "yandex.com",
)
GENERIC_BUSINESS_LOCAL_PARTS = {
    "billing",
    "bookings",
    "careers",
    "contact",
    "customerservice",
    "enquiries",
    "enquiry",
    "hello",
    "help",
    "hire",
    "info",
    "inquiries",
    "inquiry",
    "jobs",
    "office",
    "sales",
    "service",
    "services",
    "support",
    "team",
}
BLOCKED_LOCAL_PARTS = {
    "abuse",
    "admin@example",
    "donotreply",
    "do-not-reply",
    "example",
    "nobody",
    "no-reply",
    "noreply",
    "null",
    "postmaster",
    "root",
    "test",
    "user",
    "webmaster",
    "yourname",
}
CODE_ARTIFACT_WORDS = {
    "addeventlistener",
    "appendchild",
    "createelement",
    "getattribute",
    "href",
    "innerhtml",
    "javascript",
    "location",
    "onclick",
    "pathname",
    "prototype",
    "queryselector",
    "setattribute",
    "undefined",
    "window",
}
COMPANY_TOKEN_STOPWORDS = {
    "and",
    "company",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "llc",
    "ltd",
    "limited",
    "services",
    "service",
    "the",
}


@dataclass
class WebsiteResult:
    emails: list[str] = field(default_factory=list)
    contact_person: str = ""
    pages_visited: list[str] = field(default_factory=list)

    @property
    def primary_email(self) -> str:
        return self.emails[0] if self.emails else ""


def scrape_website(
    website_url: str,
    company_name: str = "",
    timeout: int = 12,
    max_pages: int = 6,
    delay_seconds: float = 0.25,
) -> WebsiteResult:
    start_url = normalize_url(website_url)
    if not start_url:
        return WebsiteResult()

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )

    queue = [start_url]
    seen: set[str] = set()
    emails: set[str] = set()
    contact_candidates: list[ContactPersonCandidate] = []
    pages_visited: list[str] = []

    while queue and len(pages_visited) < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)

        try:
            response = session.get(url, timeout=timeout, allow_redirects=True)
        except requests.RequestException as exc:
            LOGGER.debug("Website request failed for %s: %s", url, exc)
            continue

        content_type = response.headers.get("content-type", "").lower()
        if response.status_code >= 400 or "text/html" not in content_type:
            continue

        final_url = normalize_url(response.url)
        pages_visited.append(final_url)
        html = response.text
        emails.update(extract_emails(html, source_url=final_url, company_name=company_name))

        contact_candidates.extend(
            extract_contact_person_candidates_from_html(html, company_name=company_name)
        )

        if len(pages_visited) == 1:
            for link in discover_contact_pages(html, final_url):
                if link not in seen and link not in queue:
                    queue.append(link)

        time.sleep(delay_seconds)

    return WebsiteResult(
        emails=sorted(emails, key=_email_priority),
        contact_person=select_contact_person(contact_candidates),
        pages_visited=pages_visited,
    )


def extract_emails(html: str, source_url: str = "", company_name: str = "") -> list[str]:
    text = _deobfuscate_email_text(html or "")
    soup = BeautifulSoup(text, "lxml")

    found: set[str] = set()
    for link in soup.select("a[href^='mailto:']"):
        href = link.get("href", "")
        mailto_value = unquote(href.split(":", 1)[-1].split("?", 1)[0])
        for email in EMAIL_RE.findall(mailto_value):
            if is_valid_business_email(
                email, source_url=source_url, company_name=company_name
            ):
                found.add(email.lower())

    _remove_non_visible_elements(soup)

    visible_text = soup.get_text(" ", strip=True)
    for match in EMAIL_RE.findall(visible_text):
        if is_valid_business_email(
            match, source_url=source_url, company_name=company_name
        ):
            found.add(match.lower())
    return sorted(found, key=_email_priority)


def discover_contact_pages(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
    base_host = urlparse(base_url).netloc.lower().removeprefix("www.")
    links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        label = anchor.get_text(" ", strip=True).lower()
        target = normalize_url(urljoin(base_url, href))
        if not target or not _same_site(base_host, target):
            continue
        lowered = f"{href} {label}".lower()
        if any(hint in lowered for hint in PAGE_HINTS) and _is_html_like_url(target):
            links.append(target)

    return _dedupe_keep_order(links)


def normalize_url(url: str) -> str:
    text = (url or "").strip()
    if not text:
        return ""
    if text.startswith("//"):
        text = f"https:{text}"
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = f"https://{text}"
    parsed = urlparse(text)
    if not parsed.netloc:
        return ""
    path = parsed.path or "/"
    clean = parsed._replace(path=path, params="", query="", fragment="")
    return urlunparse(clean).rstrip("/")


def _deobfuscate_email_text(text: str) -> str:
    value = text
    replacements = [
        (r"\s*\[\s*at\s*\]\s*", "@"),
        (r"\s*\(\s*at\s*\)\s*", "@"),
        (r"\s+at\s+", "@"),
        (r"\s*\[\s*dot\s*\]\s*", "."),
        (r"\s*\(\s*dot\s*\)\s*", "."),
        (r"\s+dot\s+", "."),
    ]
    for pattern, repl in replacements:
        value = re.sub(pattern, repl, value, flags=re.IGNORECASE)
    return value


def is_valid_business_email(
    email: str, source_url: str = "", company_name: str = ""
) -> bool:
    value = (email or "").strip().lower()
    if not EMAIL_RE.fullmatch(value):
        return False
    local, domain = value.rsplit("@", 1)
    if len(local) < 2 or len(local) > 64 or len(domain) > 253:
        return False
    if ".." in local or ".." in domain:
        return False
    if not _has_valid_domain_shape(domain):
        return False
    if _is_blocked_local_part(local) or _looks_generated_local_part(local):
        return False
    if _is_blocked_email_domain(domain):
        return False
    if _looks_like_code_artifact(local, domain):
        return False
    blocked_fragments = [
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        "example.com",
        "domain.com",
        "email.com",
        "yourname@",
        "name@",
    ]
    if any(fragment in value for fragment in blocked_fragments):
        return False
    if source_url and not _matches_authentic_source(value, source_url, company_name):
        return False
    return True


def _remove_non_visible_elements(soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()


def _is_blocked_local_part(local: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "-", local.lower()).strip("-")
    return normalized in BLOCKED_LOCAL_PARTS


def _looks_generated_local_part(local: str) -> bool:
    compact = re.sub(r"[^a-z0-9]+", "", local.lower())
    if re.fullmatch(r"\d{5,}", compact):
        return True
    if re.fullmatch(r"[a-f0-9]{7,}", compact):
        return True
    return bool(re.search(r"[a-f0-9]{16,}", compact))


def _is_blocked_email_domain(domain: str) -> bool:
    normalized = domain.lower().strip(".")
    return any(
        normalized == blocked or normalized.endswith(f".{blocked}")
        for blocked in BLOCKED_EMAIL_DOMAIN_SUFFIXES
    )


def _has_valid_domain_shape(domain: str) -> bool:
    labels = domain.lower().strip(".").split(".")
    if len(labels) < 2:
        return False
    for label in labels:
        if not label or len(label) > 63:
            return False
        if label.startswith("-") or label.endswith("-"):
            return False
    return labels[-1].isalpha()


def _looks_like_code_artifact(local: str, domain: str) -> bool:
    parts = re.split(r"[^a-z0-9]+", f"{local} {domain}".lower())
    if any(part in CODE_ARTIFACT_WORDS for part in parts):
        return True
    tld = domain.rsplit(".", 1)[-1].lower()
    return tld in CODE_ARTIFACT_WORDS


def _matches_authentic_source(email: str, source_url: str, company_name: str) -> bool:
    local, email_domain = email.rsplit("@", 1)
    if _is_public_email_domain(email_domain):
        return True
    if _is_generic_business_local_part(local):
        return True

    source_host = urlparse(source_url).netloc.lower().split(":", 1)[0].removeprefix("www.")
    if not source_host:
        return True

    source_domain = _base_domain(source_host)
    email_base_domain = _base_domain(email_domain)
    if source_host == email_domain or source_domain == email_base_domain:
        return True
    if source_host.endswith(f".{email_domain}") or email_domain.endswith(f".{source_host}"):
        return True

    source_name = _domain_name(source_domain)
    email_name = _domain_name(email_base_domain)
    if source_name and email_name and (source_name in email_name or email_name in source_name):
        return True

    compact_email_name = re.sub(r"[^a-z0-9]+", "", email_name)
    return any(token in compact_email_name for token in _company_tokens(company_name))


def _is_public_email_domain(domain: str) -> bool:
    normalized = domain.lower().strip(".")
    return any(
        normalized == public or normalized.endswith(f".{public}")
        for public in PUBLIC_EMAIL_DOMAIN_SUFFIXES
    )


def _is_generic_business_local_part(local: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "", local.lower())
    return normalized in GENERIC_BUSINESS_LOCAL_PARTS


def _base_domain(host: str) -> str:
    labels = host.lower().strip(".").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    if len(labels[-1]) == 2 and labels[-2] in {"co", "com", "net", "org"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _domain_name(domain: str) -> str:
    labels = domain.lower().split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "net", "org"}:
        return labels[-3]
    return labels[-2] if len(labels) >= 2 else labels[0]


def _company_tokens(company_name: str) -> set[str]:
    tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", (company_name or "").lower())
        if len(token) >= 4 and token not in COMPANY_TOKEN_STOPWORDS
    }
    return tokens


def _email_priority(email: str) -> tuple[int, str]:
    local = email.split("@", 1)[0].lower()
    priority = 10
    for index, prefix in enumerate(
        ["info", "contact", "sales", "hello", "support", "office", "service"]
    ):
        if local == prefix or local.startswith(f"{prefix}."):
            priority = index
            break
    return priority, email


def _same_site(base_host: str, url: str) -> bool:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return host == base_host


def _is_html_like_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    blocked_ext = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".zip", ".doc", ".docx")
    return not path.endswith(blocked_ext)


def _dedupe_keep_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if value not in seen:
            output.append(value)
            seen.add(value)
    return output
