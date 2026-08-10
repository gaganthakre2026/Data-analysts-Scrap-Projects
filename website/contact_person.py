from __future__ import annotations

import json
import re
from typing import Any, Iterable

from bs4 import BeautifulSoup


LEADERSHIP_ROLE_PATTERNS = (
    r"co[-\s]?owner",
    r"owner",
    r"(?:co[-\s]?)?founder",
    r"ceo",
    r"chief\s+executive\s+officer",
    r"president",
    r"proprietor",
    r"principal",
    r"partner",
    r"managing\s+director",
)
ROLE_PATTERN = r"(?:" + "|".join(LEADERSHIP_ROLE_PATTERNS) + r")"
ROLE_RE = re.compile(rf"(?<![A-Za-z]){ROLE_PATTERN}(?![A-Za-z])", re.IGNORECASE)
CO_FOUNDER_RE = re.compile(r"\bco[-\s]?founder\b", re.IGNORECASE)
FOUNDER_RE = re.compile(r"\bfounder\b", re.IGNORECASE)
CEO_RE = re.compile(r"\bceo\b|\bchief\s+executive\s+officer\b", re.IGNORECASE)
NO_ROLE_PRIORITY = 99

JSON_ROLE_FIELDS = ("jobTitle", "title", "roleName", "description")
ContactPersonCandidate = tuple[int, int, str]

BAD_NAME_PHRASES = {
    "contact us",
    "about us",
    "privacy policy",
    "terms conditions",
    "google maps",
    "linkedin",
    "facebook",
    "instagram",
}
BAD_NAME_PARTS = {
    "about",
    "ac",
    "accessible",
    "accountability",
    "affordable",
    "advertising",
    "air",
    "apartment",
    "answered",
    "answers",
    "antonio",
    "association",
    "alike",
    "award",
    "business",
    "careers",
    "building",
    "ceo",
    "chief",
    "chooses",
    "client",
    "clients",
    "club",
    "clubs",
    "cofounder",
    "coowner",
    "company",
    "compliant",
    "compressor",
    "conditioning",
    "contact",
    "cool",
    "cooling",
    "customer",
    "customers",
    "driver",
    "does",
    "downers",
    "el",
    "electrician",
    "energy",
    "executive",
    "experience",
    "faq",
    "facebook",
    "facebookf",
    "form",
    "founder",
    "frequently",
    "general",
    "geothermal",
    "girl",
    "girls",
    "goettl",
    "grove",
    "guide",
    "heat",
    "heating",
    "homeowner",
    "homeowners",
    "how",
    "hvac",
    "indoor",
    "is",
    "instagram",
    "lead",
    "led",
    "las",
    "los",
    "local",
    "management",
    "managing",
    "manager",
    "mechanic",
    "meet",
    "message",
    "metro",
    "new",
    "needs",
    "nyc",
    "operator",
    "operated",
    "often",
    "our",
    "owner",
    "petersburg",
    "plumber",
    "policy",
    "president",
    "presidents",
    "preferred",
    "pricing",
    "process",
    "promise",
    "pro",
    "property",
    "privacy",
    "paso",
    "questions",
    "repair",
    "repairs",
    "reserved",
    "residential",
    "rheem",
    "restaurant",
    "rights",
    "sales",
    "san",
    "schedule",
    "service",
    "services",
    "should",
    "staff",
    "star",
    "st",
    "store",
    "team",
    "technician",
    "tech",
    "thermal",
    "the",
    "terms",
    "testimonial",
    "testimonials",
    "towing",
    "trusted",
    "trane",
    "trust",
    "twitter",
    "vegas",
    "wave",
    "whether",
    "we",
    "west",
    "what",
    "who",
    "why",
    "your",
    "youtube",
    "xtwitter",
    "york",
}
COMPANY_SUFFIX_WORDS = {
    "co",
    "company",
    "corp",
    "corporation",
    "gmbh",
    "inc",
    "incorporated",
    "llc",
    "llp",
    "ltd",
    "limited",
    "plc",
    "sarl",
    "srl",
}

PERSON_NAME_PATTERN = r"[A-Z][a-zA-Z.'-]+(?:\s+[A-Z][a-zA-Z.'-]+){1,3}"
PERSON_NAME_RE = re.compile(rf"\b({PERSON_NAME_PATTERN})\b")
BEFORE_ROLE_RE = re.compile(
    rf"\b({PERSON_NAME_PATTERN})\b\s*(?:,|/|\||-|--|\(|\))?\s*{ROLE_PATTERN}",
    re.IGNORECASE,
)
AFTER_ROLE_RE = re.compile(
    rf"{ROLE_PATTERN}\s*(?:,|:|-|--|\)|of|is|by|at|for)?\s*\b({PERSON_NAME_PATTERN})\b",
    re.IGNORECASE,
)


def extract_contact_person_from_html(html: str, company_name: str = "") -> str:
    return select_contact_person(
        extract_contact_person_candidates_from_html(html, company_name=company_name)
    )


def extract_contact_person_candidates_from_html(
    html: str, company_name: str = ""
) -> list[ContactPersonCandidate]:
    soup = BeautifulSoup(html or "", "lxml")
    candidates = _person_candidates_from_json_ld(soup, company_name)

    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    for element in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "div", "span"]):
        text = _clean_text(element.get_text(" ", strip=True))
        if not text or len(text) > 250:
            continue

        roles = _find_roles(text)
        if not roles:
            continue

        role_priority = _role_priority(text)
        for name in _names_near_roles(text):
            clean_name = clean_contact_person_name(name, company_name)
            if clean_name:
                score = _score_candidate(text, clean_name, len(roles))
                candidates.append((role_priority, score, clean_name))

    return candidates


def select_contact_person(candidates: Iterable[ContactPersonCandidate]) -> str:
    unique_candidates: dict[tuple[int, str], ContactPersonCandidate] = {}
    seen: set[tuple[int, str]] = set()
    for role_priority, score, name in candidates:
        clean_name = _clean_text(name)
        if not clean_name or role_priority >= NO_ROLE_PRIORITY:
            continue
        key = (role_priority, _normalize_for_compare(clean_name))
        if key not in seen or score > unique_candidates[key][1]:
            unique_candidates[key] = (role_priority, score, clean_name)
            seen.add(key)

    if not unique_candidates:
        return ""

    sorted_candidates = sorted(
        unique_candidates.values(), key=lambda item: (item[0], -item[1], item[2])
    )
    return sorted_candidates[0][2]


def clean_contact_person_name(name: str, company_name: str = "") -> str:
    clean = _clean_text(name)
    if _find_roles(clean):
        for candidate in _names_near_roles(clean):
            clean_candidate = _clean_text(candidate)
            if _looks_like_person_name(clean_candidate, company_name):
                return clean_candidate
    if not _looks_like_person_name(clean, company_name):
        return ""
    return clean


def _person_candidates_from_json_ld(
    soup: BeautifulSoup, company_name: str
) -> list[tuple[int, int, str]]:
    candidates: list[tuple[int, int, str]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text(strip=True)
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        _collect_person_candidates_in_json(data, company_name, candidates)
    return candidates


def _collect_person_candidates_in_json(
    data: Any,
    company_name: str,
    candidates: list[tuple[int, int, str]],
    context_priority: int = NO_ROLE_PRIORITY,
) -> None:
    if isinstance(data, list):
        for item in data:
            _collect_person_candidates_in_json(
                item, company_name, candidates, context_priority
            )
        return

    if not isinstance(data, dict):
        return

    if _is_person_type(data):
        role_text = " ".join(_value_to_text(data.get(field)) for field in JSON_ROLE_FIELDS)
        role_priority = min(_role_priority(role_text), context_priority)
        name = str(data.get("name", "")).strip()
        clean_name = clean_contact_person_name(name, company_name)
        if role_priority < NO_ROLE_PRIORITY and clean_name:
            candidates.append((role_priority, 20, clean_name))

    for key, value in data.items():
        key_priority = _role_priority(str(key))
        _collect_person_candidates_in_json(
            value,
            company_name,
            candidates,
            min(context_priority, key_priority),
        )


def _is_person_type(data: dict[str, Any]) -> bool:
    item_type = data.get("@type") or data.get("type")
    item_types = item_type if isinstance(item_type, list) else [item_type]
    for value in item_types:
        normalized = str(value or "").lower().rstrip("/")
        if normalized == "person" or normalized.endswith("/person"):
            return True
    return False


def _value_to_text(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(_value_to_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(_value_to_text(item) for item in value.values())
    return str(value or "")


def _find_roles(text: str) -> list[str]:
    return ROLE_RE.findall(text or "")


def _role_priority(text: str) -> int:
    value = text or ""
    without_cofounder = CO_FOUNDER_RE.sub(" ", value)
    if FOUNDER_RE.search(without_cofounder):
        return 0
    if CEO_RE.search(value):
        return 1
    if CO_FOUNDER_RE.search(value):
        return 2
    if _find_roles(value):
        return 3
    return NO_ROLE_PRIORITY


def _names_near_roles(text: str) -> list[str]:
    names: list[str] = []
    for pattern in (BEFORE_ROLE_RE, AFTER_ROLE_RE):
        for match in pattern.finditer(text):
            names.append(_strip_role_words(match.group(1).strip()))
    return _dedupe_keep_order(names)


def _strip_role_words(value: str) -> str:
    clean = _clean_text(value)
    clean = re.sub(rf"\s+{ROLE_PATTERN}$", "", clean, flags=re.IGNORECASE)
    clean = re.sub(rf"^{ROLE_PATTERN}\s+", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+Co$", "", clean, flags=re.IGNORECASE)
    return _clean_text(clean)


def _looks_like_person_name(name: str, company_name: str = "") -> bool:
    clean = _clean_text(name)
    if not clean or not PERSON_NAME_RE.fullmatch(clean):
        return False
    lowered = clean.lower()
    if lowered in BAD_NAME_PHRASES:
        return False
    if _matches_company_name(clean, company_name):
        return False

    parts = clean.split()
    if len(parts) < 2 or len(parts) > 4:
        return False
    if len(parts) > 2 and not _has_middle_initial(parts):
        return False
    normalized_parts = {_normalize_word(part) for part in parts}
    if normalized_parts & BAD_NAME_PARTS:
        return False
    if normalized_parts & COMPANY_SUFFIX_WORDS:
        return False
    if any(part.lower().endswith("'s") for part in parts):
        return False
    if any(part.endswith(".") and len(_normalize_word(part)) > 1 for part in parts):
        return False
    if any(part.isupper() and len(_normalize_word(part)) > 1 for part in parts):
        return False
    if any(any(char.isdigit() for char in part) for part in parts):
        return False
    return all(part[:1].isupper() for part in parts if part)


def _has_middle_initial(parts: list[str]) -> bool:
    return any(re.fullmatch(r"[A-Z]\.?", part) for part in parts[1:-1])


def _matches_company_name(name: str, company_name: str) -> bool:
    name_key = _normalize_for_compare(name)
    company_key = _normalize_for_compare(company_name)
    if not name_key or not company_key:
        return False
    if name_key == company_key:
        return True

    name_words = name_key.split()
    company_words = company_key.split()
    if len(name_words) >= 2 and len(company_words) >= len(name_words):
        return company_words[: len(name_words)] == name_words
    return False


def _score_candidate(text: str, name: str, role_count: int) -> int:
    score = 10
    lowered = text.lower()
    if any(role in lowered for role in {"owner", "founder", "co-owner", "ceo"}):
        score += 5
    if text.strip().startswith(name):
        score += 2
    if len(text) < 90:
        score += 1
    return score + min(role_count, 3)


def _normalize_word(value: str) -> str:
    return re.sub(r"[^a-z]", "", value.lower())


def _normalize_for_compare(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", (value or "").lower())
    return re.sub(r"\s+", " ", normalized).strip()


def _dedupe_keep_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if value not in seen:
            output.append(value)
            seen.add(value)
    return output


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" -|,")
