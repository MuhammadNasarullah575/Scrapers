# MSEX.py - Middlesex Water Company (Ticker: MSEX) News Scraper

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

# Windows console encoding fix
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class MSEXScraper:
    SITE_NAME = "Middlesex Water Company"
    TICKER = "MSEX"
    BASE_URL = "https://www.middlesexwater.com"

    # Multi-link targets: Add one or multiple links
    TARGET_URLS = [
        "https://www.middlesexwater.com/news-room/",
    ]

    # RSS Fallback URL (used strictly if direct HTML scraping yields 0)
    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22Middlesex+Water%22+OR+%22MSEX%22&hl=en-US&gl=US&ceid=US:en",
    ]

    def __init__(self, hours_limit: int = 2160, max_articles: int = 50):
        # 2160 hours = ~90 days window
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
                "ET": -18000, "EDT": -14400, "EST": -18000,
                "CT": -21600, "CDT": -18000, "CST": -21600,
                "PT": -28800, "PDT": -25200, "PST": -28800,
            }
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
    # METHOD 1: DIRECT WEBSITE HTML (PRIORITY 1)
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes multiple pages directly via HTML and skips/nullifies PDFs."""
        articles = []
        seen_titles = set()

        for page_url in self.TARGET_URLS:
            try:
                logger.info(f"Scraping HTML from page: {page_url}")
                resp = self.session.get(page_url, timeout=12)
                if resp.status_code != 200:
                    logger.warning(f"Failed to fetch {page_url} (HTTP {resp.status_code})")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Target news item containers on WordPress/standard newsrooms
                containers = soup.select(
                    "article, .news-item, .post, .press-release, "
                    ".card, .media, .entry, .fl-post-grid-post, .news-article"
                )

                # Fallback if specific article tags are not present
                if not containers:
                    containers = soup.select(".row, .col, li, div")

                for item in containers:
                    link_el = item.find("a", href=True)
                    if not link_el:
                        continue

                    href = link_el.get("href", "").strip()

                    # Rule 3: Skip / nullify PDF files immediately to save time
                    clean_check = href.lower().split("?")[0].split("#")[0]
                    if clean_check.endswith(".pdf") or "/pdf/" in clean_check:
                        continue

                    # Title identification
                    title = self.clean_text(link_el.get_text(strip=True))
                    if not title or len(title) < 15:
                        heading = item.find(["h1", "h2", "h3", "h4", "h5", "strong"])
                        if heading:
                            title = self.clean_text(heading.get_text(strip=True))

                    if not title or len(title) < 15:
                        continue

                    # Filter menu and non-news UI text
                    title_lower = title.lower()
                    if href.startswith("#") or any(skip in title_lower for skip in [
                        "read more", "privacy policy", "terms of use", "contact us",
                        "subscribe", "menu", "skip to content", "view all"
                    ]):
                        continue

                    if title_lower in seen_titles:
                        continue
                    seen_titles.add(title_lower)

                    full_url = urljoin(self.BASE_URL, href)

                    # Extract publication date
                    date_el = item.find("time") or item.find(
                        class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "posted", "meta"])
                    )
                    date_str = date_el.get_text(strip=True) if date_el else ""

                    if not date_str:
                        date_match = re.search(
                            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b",
                            item.get_text()
                        )
                        if date_match:
                            date_str = date_match.group(0)

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Summary handling
                    desc_el = item.find("p") or item.find(class_=lambda c: c and "excerpt" in str(c).lower())
                    summary_text = self.clean_text(desc_el.get_text(strip=True)) if desc_el else f"{self.SITE_NAME}: {title}"

                    articles.append({
                        "url": full_url,
                        "title": title,
                        "summary": summary_text,
                        "image_url": "",
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })

            except Exception as e:
                logger.error(f"Error scraping HTML from {page_url}: {e}")

        logger.info(f"Total HTML entries collected across pages: {len(articles)}")
        return articles

    # ========================================================
    # METHOD 2: RSS FEED (FALLBACK PRIORITY 2)
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Fallback to RSS feeds only when HTML extraction yields no results."""
        if not feedparser:
            logger.warning("feedparser module not installed. Skipping RSS.")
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

                    # Skip PDF links in RSS
                    if link.lower().split("?")[0].endswith(".pdf"):
                        continue

                    dt = self.parse_date(getattr(entry, "published", None) or getattr(entry, "updated", None))
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    articles.append({
                        "url": link,
                        "title": title,
                        "summary": self.clean_text(getattr(entry, "summary", title)),
                        "image_url": "",
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.error(f"RSS fetch failure on {feed_url}: {e}")

        return articles

    # ========================================================
    # HEADLINES ORCHESTRATOR
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Executes multi-step scraping pipeline:
        1. Priority 1: Direct HTML page scraping across target links
        2. Priority 2: Fallback to RSS if HTML gives 0 records
        3. Deduplicates and enforces final 8-field schema
        """
        raw_candidates = []

        logger.info("Executing Priority 1: Scraping target page HTML...")
        try:
            raw_candidates = self.scrape_html()
        except Exception as e:
            logger.error(f"HTML scraping execution failed: {e}")

        # Fallback to RSS strictly if 0 articles were found
        if not raw_candidates:
            logger.warning("Priority 1 yielded 0 results. Triggering RSS fallback...")
            try:
                raw_candidates = self.scrape_rss()
            except Exception as e:
                logger.error(f"RSS fallback execution failed: {e}")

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
        unique_articles.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Build final 8 standard fields schema
        output = []
        for a in unique_articles[: self.max_articles]:
            output.append({
                "url": a["url"],
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": a.get("image_url", ""),
                "date": a.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": a.get("language") or "en",
                "scraped_at": a.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            })

        return output


if __name__ == "__main__":
    scraper = MSEXScraper(max_articles=25)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 55)
    print(f"Total Items Scraped for {scraper.TICKER}: {len(results)}")
    print("=" * 55)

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