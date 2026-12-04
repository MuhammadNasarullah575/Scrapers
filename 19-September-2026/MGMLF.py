# MGMLF.py - Maple Gold Mines Ltd. (Ticker: MGMLF / TSX-V: MGM) News Releases Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Union
from urllib.parse import urljoin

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

# Windows console UTF-8 fix
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("MGMLF_Scraper")


class MGMLFScraper:
    SITE_NAME = "Maple Gold Mines Ltd."
    TICKER = "MGMLF"
    BASE_URL = "https://www.maplegoldmines.com"

    DEFAULT_URLS = [
        "https://www.maplegoldmines.com/index.php/en/news/news-releases/2026",
        "https://www.maplegoldmines.com/index.php/en/news/news-releases",
        "https://www.maplegoldmines.com/index.php/en/news/news-releases/2025",
    ]

    DEFAULT_IMAGE = ""

    def __init__(
        self,
        target_urls: Optional[Union[str, List[str]]] = None,
        hours_limit: int = 2160,  # ~90 din window
        max_articles: int = 10,
    ):
        if target_urls is None:
            self.target_urls = self.DEFAULT_URLS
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
            "Accept-Language": "en-US,en;q=0.9",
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
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
                "CST": -21600,
                "CDT": -18000,
                "UTC": 0,
            }
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def is_pdf(self, url: str) -> bool:
        """PDF files ko null/skip karta hai taaki unnecessary download time na lage."""
        if not url:
            return False
        clean = url.lower().split("?")[0].split("#")[0]
        return clean.endswith(".pdf")

    # ========================================================
    # METHOD 1: DIRECT WEBPAGE SCRAPING (Top Priority)
    # ========================================================
    def scrape_direct_page(self, url: str) -> List[Dict[str, Any]]:
        articles = []
        if self.is_pdf(url):
            logger.info(f"Target URL PDF hai ({url}). Nullifying...")
            return articles

        try:
            resp = self.session.get(url, timeout=12)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                articles = self._parse_soup_elements(soup, url)
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {url}: {e}")
        return articles

    # ========================================================
    # METHOD 2: PLAYWRIGHT STEALTH BROWSER (Fast Direct Stealth)
    # ========================================================
    def scrape_playwright_stealth(self, url: str) -> List[Dict[str, Any]]:
        if not sync_playwright:
            logger.warning("Playwright installed nahi hai. Skipping browser render.")
            return []

        articles = []
        if self.is_pdf(url):
            return articles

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

                # Fast direct stealth mode
                if stealth_sync:
                    stealth_sync(page)

                # Route blocking: PDF network calls ko drop/null karna
                page.route("**/*.pdf*", lambda route: route.abort())

                page.goto(url, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(2500)

                html_content = page.content()
                soup = BeautifulSoup(html_content, "html.parser")
                articles = self._parse_soup_elements(soup, url)
                browser.close()
        except Exception as e:
            logger.debug(f"Playwright Stealth error for {url}: {e}")

        return articles

    # ========================================================
    # HTML DOM PARSER LOGIC (Optimized for Joomla Category Tables)
    # ========================================================
    def _parse_soup_elements(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, Any]]:
        articles = []
        seen = set()

        # Strategy 1: Joomla Category Table Rows
        rows = soup.select("table.category tr, table.table-striped tr, table tr")
        for row in rows:
            # Skip header rows
            if row.find("th"):
                continue

            a_tag = row.find("a", href=True)
            if not a_tag:
                continue

            raw_href = a_tag.get("href", "").strip()
            if not raw_href or raw_href.startswith("#") or "javascript:" in raw_href.lower():
                continue

            # PDF link detection: instant skip
            if self.is_pdf(raw_href):
                continue

            # Filter unwanted pagination or utility links
            if any(nav in raw_href.lower() for nav in ["privacy", "terms", "contact", "disclaimer"]):
                continue

            full_url = urljoin(base_url, raw_href)
            title = self.clean_text(a_tag.get_text())

            if not title or len(title) < 15 or title in seen:
                continue

            # Skip table header titles
            if title.lower() in ["title", "date", "filter", "display #"]:
                continue

            # Date extraction from sibling td/column
            dt = None
            date_td = row.find(class_=lambda c: c and any(w in str(c).lower() for w in ["list-date", "date", "created"]))
            if date_td:
                dt = self.parse_date(date_td.get_text())

            if not dt:
                match = re.search(r"(\b\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}|\b[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})", row.get_text())
                if match:
                    dt = self.parse_date(match.group(0))

            dt = dt or datetime.now(timezone.utc)
            seen.add(title)

            articles.append({
                "url": full_url,
                "title": title,
                "summary": f"{self.SITE_NAME}: {title}",
                "image_url": self.DEFAULT_IMAGE,
                "date": dt.isoformat(),
                "source": self.TICKER,
                "language": "en",
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt,
            })

        # Strategy 2: Fallback container blocks agar category table na mile
        if not articles:
            containers = soup.select(".news-item, .post, article, li:has(a)")
            for el in containers:
                a_tag = el.find("a", href=True)
                if not a_tag:
                    continue

                raw_href = a_tag.get("href", "").strip()
                if not raw_href or self.is_pdf(raw_href):
                    continue

                title = self.clean_text(a_tag.get_text())
                if not title or len(title) < 15 or title in seen:
                    continue

                dt = None
                date_el = el.find("time") or el.find(class_=lambda c: c and "date" in str(c).lower())
                if date_el:
                    dt = self.parse_date(date_el.get_text())

                dt = dt or datetime.now(timezone.utc)
                seen.add(title)

                articles.append({
                    "url": urljoin(base_url, raw_href),
                    "title": title,
                    "summary": f"{self.SITE_NAME}: {title}",
                    "image_url": self.DEFAULT_IMAGE,
                    "date": dt.isoformat(),
                    "source": self.TICKER,
                    "language": "en",
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                    "_dt": dt,
                })

        return articles

    # ========================================================
    # METHOD 3: RSS FALLBACK (Lowest Priority)
    # ========================================================
    def scrape_rss_fallback(self) -> List[Dict[str, Any]]:
        """Web page scraping se data na aane par aakhri backup."""
        if not feedparser:
            return []

        articles = []
        rss_endpoints = [
            f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={self.TICKER}",
            "https://news.google.com/rss/search?q=%22Maple+Gold+Mines%22+news&hl=en-CA&gl=CA&ceid=CA:en",
        ]

        for feed_url in rss_endpoints:
            try:
                parsed = feedparser.parse(feed_url)
                for entry in parsed.entries:
                    link = getattr(entry, "link", "").strip()
                    title = self.clean_text(getattr(entry, "title", ""))

                    if not link or not title or self.is_pdf(link):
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
                        "_dt": dt,
                    })
            except Exception as e:
                logger.debug(f"RSS fallback error: {e}")

        return articles

    # ========================================================
    # MAIN SCRAPPER CONTROLLER: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        # Target links iterate karein
        for link in self.target_urls:
            logger.info(f"Targeting URL (Direct Web Page): {link}")
            page_data = self.scrape_direct_page(link)

            # Direct requests empty rahne par direct Playwright Stealth chalayein
            if not page_data:
                logger.info(f"Direct requests empty rahe for {link}. Launching Playwright Stealth directly...")
                page_data = self.scrape_playwright_stealth(link)

            raw_candidates.extend(page_data)

            # Agar 10 ya zyada articles mil chuke hain toh further link loading skip karein
            if len(raw_candidates) >= self.max_articles:
                break

        # Agar web page scraping se results 10 se kam hon toh RSS fallback use karein
        if len(raw_candidates) < self.max_articles:
            logger.info("Page scraping yielded less than target count. Supplementing via fallback...")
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

        # Standard 8-Field Output Formatting
        final_output = []
        for item in unique[: self.max_articles]:
            final_output.append({
                "url": item.get("url", ""),
                "title": item.get("title", ""),
                "summary": item.get("summary", ""),
                "image_url": item.get("image_url", ""),
                "date": item.get("date", ""),
                "source": self.TICKER,
                "language": item.get("language", "en"),
                "scraped_at": item.get("scraped_at", datetime.now(timezone.utc).isoformat()),
            })

        return final_output


if __name__ == "__main__":
    scraper = MGMLFScraper(max_articles=10)
    results = scraper.scrape_headlines()

    print(f"\n================ TOTAL RESULTS ({len(results)}) ================")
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