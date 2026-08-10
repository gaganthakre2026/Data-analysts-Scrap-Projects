from __future__ import annotations

import logging
import time
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

from config import Settings
from read_excel import SearchQuery
from scraper.extract_business import BusinessRecord, extract_current_place
from scraper.scroll import collect_place_links, scroll_results_until_end


LOGGER = logging.getLogger(__name__)


class GoogleMapsScraper:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.driver: WebDriver | None = None

    def __enter__(self) -> "GoogleMapsScraper":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        options = Options()
        options.add_argument("--lang=en-US")
        options.add_argument("--disable-notifications")
        options.add_argument("--disable-popup-blocking")
        options.add_argument("--start-maximized")
        if self.settings.headless:
            options.add_argument("--headless=new")
            options.add_argument("--window-size=1920,1080")
        if self.settings.chrome_profile_dir:
            profile_dir = Path(self.settings.chrome_profile_dir)
            profile_dir.mkdir(parents=True, exist_ok=True)
            options.add_argument(f"--user-data-dir={profile_dir}")

        service = Service(ChromeDriverManager().install())
        self.driver = webdriver.Chrome(service=service, options=options)
        self.driver.set_page_load_timeout(self.settings.page_load_timeout)

    def close(self) -> None:
        if self.driver is not None:
            self.driver.quit()
            self.driver = None

    def restart(self) -> None:
        self.close()
        self.start()

    def search_and_collect(self, query: SearchQuery) -> list[str]:
        driver = self._require_driver()
        LOGGER.info("Searching Google Maps: %s", query.text)
        driver.get(self.settings.maps_url)
        self._accept_google_consent()
        search_box = WebDriverWait(driver, self.settings.wait_timeout).until(
            lambda d: self._find_search_box(d)
        )
        search_box.clear()
        search_box.send_keys(query.text)
        search_box.send_keys(Keys.ENTER)
        self._wait_for_results()
        self._raise_if_blocked()
        time.sleep(self.settings.browser_delay_seconds)
        links = scroll_results_until_end(
            driver,
            max_results=self.settings.max_results_per_query,
            pause_seconds=self.settings.scroll_pause_seconds,
            idle_rounds=self.settings.scroll_idle_rounds,
        )
        LOGGER.info("Collected %s business links for %s", len(links), query.text)
        return links

    def extract_business(self, maps_url: str, query: SearchQuery) -> BusinessRecord:
        driver = self._require_driver()
        LOGGER.debug("Opening business: %s", maps_url)
        driver.get(maps_url)
        self._wait_for_place()
        self._raise_if_blocked()
        time.sleep(self.settings.browser_delay_seconds)
        record = extract_current_place(driver)
        record.category = query.category
        record.country = query.country
        record.city = query.city
        record.search_query = query.text
        if not record.maps_url:
            record.maps_url = driver.current_url
        return record

    def _wait_for_results(self) -> None:
        driver = self._require_driver()
        try:
            WebDriverWait(driver, self.settings.wait_timeout).until(
                lambda d: d.find_elements(By.CSS_SELECTOR, "div[role='feed']")
                or d.find_elements(By.CSS_SELECTOR, "h1")
                or collect_place_links(d)
                or _body_contains(d, "No results found")
            )
        except TimeoutException:
            LOGGER.warning("Timed out waiting for Maps results.")

    def _wait_for_place(self) -> None:
        driver = self._require_driver()
        WebDriverWait(driver, self.settings.wait_timeout).until(
            lambda d: d.find_elements(By.CSS_SELECTOR, "h1")
            or d.find_elements(By.CSS_SELECTOR, "button[data-item-id='address']")
            or d.find_elements(By.CSS_SELECTOR, "a[data-item-id='authority']")
        )

    def _accept_google_consent(self) -> None:
        driver = self._require_driver()
        button_texts = ["Accept all", "I agree", "Reject all"]
        for text in button_texts:
            try:
                buttons = driver.find_elements(
                    By.XPATH,
                    f"//button[.//span[contains(normalize-space(), '{text}')] "
                    f"or contains(normalize-space(), '{text}')]",
                )
            except Exception:
                continue
            for button in buttons:
                try:
                    if button.is_displayed() and button.is_enabled():
                        button.click()
                        time.sleep(1)
                        return
                except Exception:
                    continue

    def _find_search_box(self, driver: WebDriver):
        selectors = [
            "input#searchboxinput",
            "input[name='q'][aria-label*='Search']",
            "input[aria-label*='Search Google Maps']",
            "input[role='combobox'][aria-label*='Search']",
            "input[placeholder*='Search']",
            "input[name='q']",
        ]
        for selector in selectors:
            try:
                elements = driver.find_elements(By.CSS_SELECTOR, selector)
            except Exception:
                continue
            for element in elements:
                try:
                    if element.is_displayed() and element.is_enabled():
                        return element
                except Exception:
                    continue
        return False

    def _raise_if_blocked(self) -> None:
        driver = self._require_driver()
        url = driver.current_url.lower()
        body = ""
        try:
            body = driver.find_element(By.TAG_NAME, "body").text.lower()
        except Exception:
            pass
        blocked_markers = [
            "unusual traffic",
            "our systems have detected",
            "captcha",
            "sorry/index",
        ]
        if "sorry/index" in url or any(marker in body for marker in blocked_markers):
            raise RuntimeError(
                "Google blocked the browser session with a CAPTCHA or unusual-traffic page. "
                "Wait, lower the scrape speed, or continue later with --resume."
            )

    def _require_driver(self) -> WebDriver:
        if self.driver is None:
            raise WebDriverException("Chrome driver has not been started.")
        return self.driver


def _body_contains(driver: WebDriver, text: str) -> bool:
    try:
        return text.lower() in driver.find_element(By.TAG_NAME, "body").text.lower()
    except Exception:
        return False
