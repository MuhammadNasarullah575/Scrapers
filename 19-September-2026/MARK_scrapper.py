# MARK_scrapper.py - Remark Holdings, Inc. (Ticker: MARK) News Scraper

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

# Windows console par UTF-8 ensure karne ke liye
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger("MARK_Scraper")


class MARKScraper:
    SITE_NAME = "Remark Holdings, Inc."
    TICKER = "MARK"
    BASE_URL = "https://www.otcmarkets.com"
    DEFAULT_NEWS_URL = "https://www.otcmarkets.com/stock/MARK/news"
    DEFAULT_IMAGE = ""

    def __init__(
        self,
        target_urls: Optional[Union[str, List[str]]] = None,
        hours_limit: int = 2160,  # ~90 din standard window
        max_articles: int = 10,
    ):
        if target_urls is None:
            self.target_urls = [self.DEFAULT_NEWS_URL]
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
        """PDF files ko null/skip karne ke liye check taaki delay na ho."""
        if not url:
            return False
        clean = url.lower().split("?")[0].split("#")[0]
        return clean.endswith(".pdf")

    # ========================================================
    # METHOD 1: DIRECT WEBPAGE / API SCRAPING (Top Priority)
    # ========================================================
    def scrape_direct_page(self, url: str) -> List[Dict[str, Any]]:
        articles = []
        if self.is_pdf(url):
            logger.info(f"Target URL PDF hai ({url}). Time bachane ke liye drop kiya ja raha hai.")
            return articles

        # Technique 1.1: OTC Markets public news API endpoint check
        match_ticker = re.search(r"/stock/([A-Za-z0-9]+)/news", url, flags=re.I)
        ticker = match_ticker.group(1).upper() if match_ticker else self.TICKER

        api_url = f"https://backend.otcmarkets.com/otcapi/company/dns/news/symbol/{ticker}?page=1&pageSize=20"
        try:
            api_resp = self.session.get(api_url, timeout=10)
            if api_resp.status_code == 200:
                data = api_resp.json()
                records = data.get("records") or data.get("items") or []
                for item in records:
                    raw_link = item.get("link") or item.get("url") or item.get("sourceUrl") or ""
                    if self.is_pdf(raw_link):
                        continue

                    title = self.clean_text(item.get("title") or item.get("headline"))
                    if not title or len(title) < 15:
                        continue

                    date_str = item.get("releaseDate") or item.get("receivedDate") or item.get("publishDate")
                    dt = self.parse_date(date_str) or datetime.now(timezone.utc)
                    summary = self.clean_text(item.get("summary") or item.get("description") or title)

                    full_url = urljoin(self.BASE_URL, raw_link) if raw_link else f"https://www.otcmarkets.com/stock/{ticker}/news/{item.get('id', '')}"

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
                if articles:
                    return articles
        except Exception as api_err:
            logger.debug(f"Direct OTC API call bypassed: {api_err}")

        # Technique 1.2: Direct Webpage HTML Parse
        try:
            resp = self.session.get(url, timeout=12)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                articles = self._parse_soup_elements(soup, url)
        except Exception as e:
            logger.debug(f"Direct HTML request failed for {url}: {e}")
        return articles

    # ========================================================
    # METHOD 2: PLAYWRIGHT STEALTH BROWSER (JS-Rendered Webpage)
    # ========================================================
    def scrape_playwright_page(self, url: str) -> List[Dict[str, Any]]:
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

                if stealth_sync:
                    stealth_sync(page)

                # Route blocking: PDF network calls ko seedhe abort/null karna
                page.route("**/*.pdf*", lambda route: route.abort())

                page.goto(url, timeout=35000, wait_until="domcontentloaded")
                page.wait_for_timeout(3000)

                html_content = page.content()
                soup = BeautifulSoup(html_content, "html.parser")
                articles = self._parse_soup_elements(soup, url)
                browser.close()
        except Exception as e:
            logger.debug(f"Playwright error on {url}: {e}")

        return articles

    # ========================================================
    # HTML DOM PARSER LOGIC
    # ========================================================
    def _parse_soup_elements(self, soup: BeautifulSoup, base_url: str) -> List[Dict[str, Any]]:
        articles = []
        seen = set()

        containers = soup.select(
            "article, .news-item, .news-release, .card, tr, li, div[class*='news'], div[class*='item']"
        )
        if not containers:
            containers = soup.find_all(["article", "li", "tr", "div"])

        for el in containers:
            a_tag = el.find("a", href=True)
            if not a_tag:
                continue

            raw_href = a_tag.get("href", "").strip()
            if not raw_href or raw_href.startswith("#") or raw_href.startswith("javascript:"):
                continue

            # PDF skip check
            if self.is_pdf(raw_href):
                continue

            full_url = urljoin(base_url, raw_href)

            # Title extraction
            title = self.clean_text(a_tag.get_text())
            heading = el.find(["h1", "h2", "h3", "h4", "h5", "span", "p"], class_=lambda c: c and any(k in str(c).lower() for k in ["title", "headline", "name"]))
            if heading and len(self.clean_text(heading.get_text())) > len(title):
                title = self.clean_text(heading.get_text())

            if not title or len(title) < 15 or title in seen:
                continue

            # Skip navigation items
            skip_words = ["privacy policy", "terms of use", "cookie policy", "read more", "view all", "contact us", "subscribe", "overview"]
            if any(term in title.lower() for term in skip_words):
                continue

            # Date search
            dt = None
            date_el = el.find("time") or el.find(class_=lambda c: c and any(w in str(c).lower() for w in ["date", "time", "posted", "meta"]))
            if date_el:
                dt = self.parse_date(date_el.get_text())

            if not dt:
                match = re.search(r"(\b\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}\b|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})", el.get_text())
                if match:
                    dt = self.parse_date(match.group(0))

            dt = dt or datetime.now(timezone.utc)
            seen.add(title)

            # Summary search
            summary_el = el.find(["p", "span", "div"], class_=lambda c: c and any(w in str(c).lower() for w in ["desc", "summary", "text", "body", "snippet"]))
            summary = self.clean_text(summary_el.get_text()) if summary_el else title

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
    # METHOD 3: RSS FALLBACK (Lowest Priority)
    # ========================================================
    def scrape_rss_fallback(self) -> List[Dict[str, Any]]:
        """Web page scraping se data na aane par hi fallback trigger hoga."""
        if not feedparser:
            return []

        articles = []
        rss_endpoints = [
            f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={self.TICKER}",
            "https://news.google.com/rss/search?q=%22Remark+Holdings%22+news&hl=en-US&gl=US&ceid=US:en"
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
                        "_dt": dt
                    })
            except Exception as e:
                logger.debug(f"RSS fallback error: {e}")

        return articles

    # ========================================================
    # MAIN SCRAPPER CONTROLLER: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        raw_candidates = []

        # Target links iterate karein (Multi-URL handling)
        for link in self.target_urls:
            logger.info(f"Targeting URL (Direct Web Page): {link}")
            page_data = self.scrape_direct_page(link)

            if not page_data:
                logger.info(f"Direct requests empty rahe for {link}. Launching Playwright Stealth...")
                page_data = self.scrape_playwright_page(link)

            raw_candidates.extend(page_data)

        # Agar web page scraping se results 10 se kam hon to RSS fallback use karein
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
    # Multi-link list support: Yahan ek ya multiple URLs pass kar sakte hain
    input_links = [
        "https://www.otcmarkets.com/stock/MARK/news"
    ]

    scraper = MARKScraper(target_urls=input_links, max_articles=10)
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