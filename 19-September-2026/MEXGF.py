# MEXGF.py - Platauro Metals Inc. (Ticker: MEXGF / MEX) News Scraper

import re
import sys
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    import feedparser
except ImportError:
    feedparser = None

# Windows terminal UTF-8 encoding safeguard
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class MEXGFScraper:
    SITE_NAME = "Platauro Metals Inc."
    TICKER = "MEXGF"
    BASE_URL = "https://www.plataurometals.com"
    NEWS_URL = "https://www.plataurometals.com/news/"
    DEFAULT_IMAGE = ""

    # RSS feeds reserved purely as a fallback
    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22Platauro+Metals%22+OR+%22MEXGF%22&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=MEXGF",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 50):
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
            tzinfos = {"ET": -18000, "EDT": -14400, "EST": -18000, "CST": -21600, "CDT": -18000}
            dt = date_parser.parse(val, tzinfos=tzinfos, fuzzy=True)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def is_recent(self, dt: Optional[datetime]) -> bool:
        if not dt:
            return True
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.hours_limit)
        return dt >= cutoff

    # ========================================================
    # METHOD 1: TARGET URLS & DIRECT PAGE SCRAPING (Priority 1)
    # ========================================================
    def scrape_from_urls(self, urls: List[str]) -> List[Dict[str, Any]]:
        """Processes one or more direct URLs (HTML pages or fast PDF bypass)."""
        articles = []
        for url in urls:
            url_clean = url.strip()
            if not url_clean:
                continue

            # Requirement 3: Skip downloading heavy PDFs, extract metadata directly
            if url_clean.lower().endswith(".pdf"):
                logger.info(f"PDF detected: {url_clean}. Nulling file download to optimize performance.")
                raw_name = url_clean.split("/")[-1].replace(".pdf", "")
                
                # Check for date in filename pattern (e.g., 20260720)
                date_match = re.search(r"(\d{4})(\d{2})(\d{2})", raw_name)
                dt = None
                if date_match:
                    try:
                        y, m, d = date_match.groups()
                        dt = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
                    except Exception:
                        dt = None

                title_parts = re.sub(r"^\d+_", "", raw_name).replace("_", " ")
                title = f"{self.SITE_NAME} - {title_parts.strip()}"

                articles.append({
                    "url": url_clean,
                    "title": title,
                    "summary": None,  # PDF body parsing nulled to save time
                    "image_url": "",
                    "date": dt.isoformat() if dt else datetime.now(timezone.utc).isoformat(),
                    "source": self.TICKER,
                    "language": "en",
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                    "_dt": dt or datetime.now(timezone.utc),
                })
                continue

            # Standard HTML page scraping
            try:
                resp = self.session.get(url_clean, timeout=10)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    page_articles = self._parse_html_nodes(soup, url_clean)
                    articles.extend(page_articles)
            except Exception as e:
                logger.error(f"Error scraping URL {url_clean}: {e}")

        return articles

    def _parse_html_nodes(self, soup: BeautifulSoup, base_page_url: str) -> List[Dict[str, Any]]:
        items = []
        seen_titles = set()
        containers = soup.select("article, .news-item, .press-release, .post, .card, tr, li")

        for c in containers:
            link = c.find("a", href=True)
            if not link:
                continue

            title = self.clean_text(link.get_text(strip=True))
            href = link.get("href", "").strip()

            if not title or len(title) < 15 or title in seen_titles:
                continue

            if href.startswith("#") or any(skip in href.lower() for skip in ["contact", "privacy", "terms", "about"]):
                continue

            full_url = urljoin(base_page_url, href)

            # Date identification
            date_el = c.find("time") or c.find(class_=lambda val: val and "date" in str(val).lower())
            date_str = date_el.get_text(strip=True) if date_el else ""
            dt = self.parse_date(date_str)

            # Fast bypass if the news target points to a PDF
            summary = None if full_url.lower().endswith(".pdf") else f"{self.SITE_NAME}: {title}"

            seen_titles.add(title)
            items.append({
                "url": full_url,
                "title": title,
                "summary": summary,
                "image_url": self.DEFAULT_IMAGE,
                "date": dt.isoformat() if dt else datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": "en",
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
            })

        return items

    # ========================================================
    # METHOD 2: RSS FALLBACK (Only executes if Page yields 0)
    # ========================================================
    def scrape_rss_fallback(self) -> List[Dict[str, Any]]:
        if not feedparser:
            return []

        articles = []
        for feed_url in self.RSS_URLS:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    title = self.clean_text(getattr(entry, "title", ""))
                    link = getattr(entry, "link", "").strip()
                    if not title or not link:
                        continue

                    lower_title = title.lower()
                    if not any(k in lower_title for k in ["platauro", "mexgf", "mex"]):
                        continue

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
                    pub_date = getattr(entry, "published", None) or getattr(entry, "pubDate", None)
                    dt = self.parse_date(pub_date)

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": title_clean,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": dt.isoformat() if dt else datetime.now(timezone.utc).isoformat(),
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.error(f"Fallback RSS failed for {feed_url}: {e}")

        return articles

    # ========================================================
    # MAIN PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self, input_urls: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """
        Executes priority scraping:
        1. User-provided links (multi-link support) or default NEWS_URL
        2. RSS Fallback (only if page scraping yields 0 items)
        """
        target_urls = input_urls if input_urls else [self.NEWS_URL]
        raw_candidates = []

        logger.info("Executing Priority 1: Direct Web Page Scraping...")
        try:
            page_articles = self.scrape_from_urls(target_urls)
            if page_articles:
                raw_candidates.extend(page_articles)
                logger.info(f"Priority 1 Succeeded: Found {len(page_articles)} items.")
        except Exception as e:
            logger.error(f"Web Page Scraping failed: {e}")

        # Fallback to RSS only if zero results found
        if not raw_candidates:
            logger.warning("Priority 1 returned 0 items. Falling back to RSS Feeds...")
            raw_candidates.extend(self.scrape_rss_fallback())

        # Deduplication
        seen_urls = set()
        seen_titles = set()
        unique_articles = []

        for art in raw_candidates:
            url_key = art.get("url", "").strip().lower()
            title_key = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())

            if not url_key or url_key in seen_urls:
                continue
            if not title_key or title_key in seen_titles:
                continue

            seen_urls.add(url_key)
            seen_titles.add(title_key)
            unique_articles.append(art)

        # Sort newest first
        unique_articles.sort(
            key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True
        )

        # Standard 8-field payload mapping
        output = []
        for a in unique_articles[: self.max_articles]:
            output.append({
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary"),
                "image_url": a.get("image_url") or "",
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            })

        return output


if __name__ == "__main__":
    # Test links (Supports multiple links passed in a list)
    target_links = [
        "https://www.plataurometals.com/pdfs/20260720_MEX_NR_Alcon_Closing_Press_Release.pdf",
        "https://www.plataurometals.com/news/"
    ]

    scraper = MEXGFScraper(hours_limit=720, max_articles=10)
    results = scraper.scrape_headlines(input_urls=target_links)

    # Terminal output display
    print("=" * 70)
    print(f"TERMINAL RESULTS - TOTAL ITEMS: {len(results)}")
    print("=" * 70)
    for i, item in enumerate(results, 1):
        print(f"\n[{i}]")
        print(f"URL        : {item['url']}")
        print(f"TITLE      : {item['title']}")
        print(f"SUMMARY    : {item['summary']}")
        print(f"IMAGE_URL  : {item['image_url']}")
        print(f"DATE       : {item['date']}")
        print(f"SOURCE     : {item['source']}")
        print(f"LANGUAGE   : {item['language']}")
        print(f"SCRAPED_AT : {item['scraped_at']}")