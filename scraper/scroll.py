from __future__ import annotations

import time
from urllib.parse import urlsplit, urlunsplit

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement


PLACE_URL_MARKERS = ("/maps/place/", "google.com/maps?cid=", "google.com/maps/place")


def scroll_results_until_end(
    driver: WebDriver,
    max_results: int = 0,
    pause_seconds: float = 1.25,
    idle_rounds: int = 6,
) -> list[str]:
    feed = find_results_feed(driver)
    if feed is None:
        return collect_place_links(driver) or _single_place_url(driver)

    previous_count = 0
    previous_height = -1
    idle_count = 0

    while True:
        links = collect_place_links(feed)
        if max_results and len(links) >= max_results:
            return links[:max_results]

        height = _scroll_height(driver, feed)
        _scroll_to_bottom(driver, feed)
        time.sleep(pause_seconds)

        end_visible = _end_of_list_visible(driver)
        new_count = len(collect_place_links(feed))
        new_height = _scroll_height(driver, feed)

        if end_visible:
            break

        if new_count <= previous_count and new_height == previous_height:
            idle_count += 1
        else:
            idle_count = 0

        previous_count = new_count
        previous_height = new_height or height

        if idle_count >= idle_rounds:
            break

    links = collect_place_links(feed)
    return links[:max_results] if max_results else links


def find_results_feed(driver: WebDriver) -> WebElement | None:
    selectors = [
        "div[role='feed']",
        "div.m6QErb[aria-label][tabindex='-1']",
        "div[aria-label*='Results for']",
    ]
    for selector in selectors:
        try:
            elements = driver.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            continue
        for element in elements:
            if element.is_displayed():
                return element
    return None


def collect_place_links(root: WebDriver | WebElement) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    selectors = [
        "a[href*='/maps/place/']",
        "a[href*='google.com/maps?cid=']",
    ]
    for selector in selectors:
        try:
            anchors = root.find_elements(By.CSS_SELECTOR, selector)
        except Exception:
            continue
        for anchor in anchors:
            href = anchor.get_attribute("href") or ""
            if not _is_place_url(href):
                continue
            normalized = normalize_maps_url(href)
            if normalized and normalized not in seen:
                links.append(normalized)
                seen.add(normalized)
    return links


def normalize_maps_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    split = urlsplit(url)
    if not split.scheme:
        return ""
    clean = split._replace(fragment="")
    return urlunsplit(clean)


def _single_place_url(driver: WebDriver) -> list[str]:
    url = normalize_maps_url(driver.current_url)
    return [url] if _is_place_url(url) else []


def _is_place_url(url: str) -> bool:
    lowered = (url or "").lower()
    return any(marker in lowered for marker in PLACE_URL_MARKERS)


def _scroll_to_bottom(driver: WebDriver, element: WebElement) -> None:
    driver.execute_script("arguments[0].scrollTop = arguments[0].scrollHeight", element)


def _scroll_height(driver: WebDriver, element: WebElement) -> int:
    try:
        return int(driver.execute_script("return arguments[0].scrollHeight", element) or 0)
    except Exception:
        return 0


def _end_of_list_visible(driver: WebDriver) -> bool:
    try:
        body_text = driver.find_element(By.TAG_NAME, "body").text.lower()
    except Exception:
        return False
    return (
        "you've reached the end of the list" in body_text
        or "you have reached the end of the list" in body_text
    )
