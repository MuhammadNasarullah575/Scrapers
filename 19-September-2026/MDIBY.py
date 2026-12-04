# MDIBY.py - Mediobanca S.p.A. (Ticker: MDIBY) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Union
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

try:
    from playwright_stealth import stealth_sync
except ImportError:
    stealth_sync = None

# Windows console UTF-8 support
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger("MDIBY_Scraper")


class MDIBYScraper:
    SITE_NAME = "Mediobanca S.p.A."
    TICKER = "MDIBY"
    BASE_URL = "https://www.mediobanca.com"
    DEFAULT_NEWS_HUB = "https://www.mediobanca.com/en/media-relations/press-releases.html"
    DEFAULT_IMAGE = ""

    def __init__(
        self,
        target_urls: Optional[Union[str, List[str]]] = None,
        hours_limit: int = 2160,
        max_articles: int = 10,
    ):
        if target_urls is None:
            self.target_urls = [self.DEFAULT_NEWS_HUB]
        elif isinstance(target_urls, str):
            self.target_urls = [target_urls]
        else:
            self.target_urls = target_urls

        self.hours_limit = hours_limit
        self.max_articles = max_articles

        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,it;q=0.8",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        text = str(text)
        if "<" in text and ">" in text:
            try:
                text = BeautifulSoup(text, "html.parser").get_text(separator=" ", strip=True)
            except Exception:
                text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("\xa0", " ").replace("&nbsp;", " ")
        return re.sub(r"\s+", " ", text).strip()

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            tzinfos = {
                "CET": 3600,
                "CEST": 7200,
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
            }
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def is_pdf(self, url: str) -> bool:
        """PDF detection method - returns True to skip deep PDF loading."""
        if not url:
            return False
        clean = url.lower().split("?")[0].split("#")[0]
        return clean.endswith(".pdf")

    def _normalize_scrape_url(self, target_url: str) -> str:
        """Agar input direct PDF link ho, toh time bachane ke liye main press hub link use karega."""
        if self.is_pdf(target_url):
            logger.info(f"Target link is a direct PDF ({target_url}). Redirecting extraction to HTML press hub.")
            return self.DEFAULT_NEWS_HUB
        return target_url

    # ========================================================
    # METHOD 1: PAGE SCRAPING VIA BEAUTIFULSOUP (Top Priority)
    # ========================================================
    def scrape_direct_page(self, url: str) -> List[Dict[str, Any]]:
        articles = []
        target = self._normalize_scrape_url(url)

        try:
            resp = self.session.get(target, timeout=12)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                articles = self._parse_soup_elements(soup, target)
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {target}: {e}")
        return articles

    # ========================================================
    # METHOD 2: PLAYWRIGHT STEALTH (JS-Rendered Page)
    # ========================================================
    def scrape_playwright_page(self, url: str) -> List[Dict[str, Any]]:
        if not sync_playwright:
            logger.warning("Playwright is not installed. Skipping browser automation.")
            return []

        articles = []
        target = self._normalize_scrape_url(url)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"]
                )
                context = browser.new_context(
                    user_agent=self.headers["User-Agent"],
                    viewport={"width": 1280, "height": 800}
                )
                page = context.new_page()

                if stealth_sync:
                    stealth_sync(page)

                # PDF file download/network transfer ko null/abort karna taaki time na lage
                page.route("**/*.pdf*", lambda route: route.abort())

                page.goto(target, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)

                html_content = page.content()
                soup = BeautifulSoup(html_content, "html.parser")
                articles = self._parse_soup_elements(soup, target)
                browser.close()
        except Exception as e:
            logger.debug(f"Playwright error for {target}: {e}")

        return articles

    # ========================================================
    # DOM PARSER LOGIC
    # ========================================================
    def _parse_soup_elements(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, Any]]:
        articles = []
        seen = set()

        containers = soup.select(
            "article, .card, .press-releases-list__item, .item, .news-item, li, tr"
        )
        if not containers:
            containers = soup.find_all(["div", "li"])

        for el in containers:
            a_tag = el.find("a", href=True)
            if not a_tag:
                continue

            raw_href = a_tag.get("href", "").strip()
            if not raw_href or raw_href.startswith("#") or raw_href.startswith("javascript:"):
                continue

            full_url = urljoin(base_url, raw_href)

            # Title extraction
            title = self.clean_text(a_tag.get_text())
            heading = el.find(["h1", "h2", "h3", "h4", "h5"])
            if heading and (len(self.clean_text(heading.get_text())) > len(title)):
                title = self.clean_text(heading.get_text())

            if not title or len(title) < 15 or title in seen:
                continue

            # Filtering navigation elements
            bad_words = ["privacy policy", "cookie policy", "terms of use", "read more", "download", "about us"]
            if any(w in title.lower() for w in bad_words):
                continue

            # PDF link detection: content scraping nullify karke URL ko direct headline item assign karna
            if self.is_pdf(full_url):
                summary = f"{self.SITE_NAME} published official statement: {title}"
            else:
                summary_el = el.find(["p", "span"], class_=lambda c: c and any(k in str(c).lower() for k in ["desc", "summary", "text", "subtitle"]))
                summary = self.clean_text(summary_el.get_text()) if summary_el else title

            # Date search
            dt = None
            date_el = el.find("time") or el.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "giorno"]))
            if date_el:
                dt = self.parse_date(date_el.get_text())

            if not dt:
                match = re.search(r"(\b\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}\b|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})", el.get_text())
                if match:
                    dt = self.parse_date(match.group(0))

            dt = dt or datetime.now(timezone.utc)
            seen.add(title)

            articles.append({
                "url": full_url,
                "title": title,
                "summary": summary if summary else title,
                "image_url": self.DEFAULT_IMAGE,
                "date": dt.isoformat(),
                "source": self.TICKER,
                "language": "en",
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt
            })

        return articles

    # ========================================================
    # METHOD 3: RSS / FALLBACK (Lowest Priority)
    # ========================================================
    def scrape_rss_fallback(self) -> List[Dict[str, Any]]:
        """Web page scraping fail hone ki surat me RSS fallback activate hoga."""
        if not feedparser:
            return []

        articles = []
        rss_endpoints = [
            f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={self.TICKER}",
            "https://news.google.com/rss/search?q=Mediobanca+news&hl=en-US&gl=US&ceid=US:en"
        ]

        for feed in rss_endpoints:
            try:
                parsed = feedparser.parse(feed)
                for entry in parsed.entries:
                    link = getattr(entry, "link", "").strip()
                    title = self.clean_text(getattr(entry, "title", ""))

                    if not link or not title:
                        continue

                    # Direct PDF load cancel/skip
                    if self.is_pdf(link):
                        continue

                    pub_date = getattr(entry, "published", None) or getattr(entry, "updated", None)
                    dt = self.parse_date(pub_date) or datetime.now(timezone.utc)

                    articles.append({
                        "url": link,
                        "title": title,
                        "summary": self.clean_text(getattr(entry, "summary", title)),
                        "image_url": self.DEFAULT_IMAGE,
                        "date": dt.isoformat(),
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt
                    })
            except Exception as e:
                logger.debug(f"RSS error: {e}")

        return articles

    # ========================================================
    # MAIN SCRAPPER CONTROLLER
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        # Target links processing (Multiple links support)
        for link in self.target_urls:
            logger.info(f"Scraping Webpage Target: {link}")
            page_data = self.scrape_direct_page(link)

            if not page_data:
                logger.info("Direct requests yielded 0 entries. Running Playwright Stealth...")
                page_data = self.scrape_playwright_page(link)

            raw_candidates.extend(page_data)

        # Lowest Priority RSS check
        if not raw_candidates:
            logger.warning("Page scraping returned 0 results. Falling back to RSS Feeds...")
            raw_candidates.extend(self.scrape_rss_fallback())

        # Deduplication
        unique = []
        seen_urls = set()
        seen_titles = set()

        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_clean = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_clean or title_clean in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_clean)
            unique.append(art)

        # Sort Newest First
        unique.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Exact schema formation (Max 10 required)
        output = []
        for item in unique[: self.max_articles]:
            output.append({
                "url": item.get("url", ""),
                "title": item.get("title", ""),
                "summary": item.get("summary", ""),
                "image_url": item.get("image_url", ""),
                "date": item.get("date", ""),
                "source": self.TICKER,
                "language": item.get("language", "en"),
                "scraped_at": item.get("scraped_at", datetime.now(timezone.utc).isoformat()),
            })

        return output


if __name__ == "__main__":
    # Multi-link list: Aap aik ya multiple links de sakte hain
    input_links = [
        "https://www.mediobanca.com/static/upload_new/pre/press-release_results-1h-fy-2026-as-at-30-june-2026.pdf",
        "https://www.mediobanca.com/en/media-relations/press-releases.html"
    ]

    scraper = MDIBYScraper(target_urls=input_links, max_articles=10)
    results = scraper.scrape_headlines()

    print(f"\n================ TOTAL SCRAPED RESULTS ({len(results)}) ================")
    for i, article in enumerate(results, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url", ""))
        print("TITLE      :", article.get("title", ""))
        print("SUMMARY    :", article.get("summary", ""))
        print("IMAGE_URL  :", article.get("image_url", ""))
        print("DATE       :", article.get("date", ""))
        print("SOURCE     :", article.get("source", ""))
        print("LANGUAGE   :", article.get("language", ""))
        print("SCRAPED_AT :", article.get("scraped_at", ""))