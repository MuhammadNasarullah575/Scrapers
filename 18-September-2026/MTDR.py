# MTDR.py - Matador Resources Company (Ticker: MTDR) Events & Presentations Scraper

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

# Windows console encoding safeguard
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class MTDRScraper:
    SITE_NAME = "Matador Resources Company"
    TICKER = "MTDR"
    BASE_URL = "https://www.matadorresources.com"

    # Multi-link support: Add multiple links here whenever required
    TARGET_URLS = [
        "https://www.matadorresources.com/events-and-presentations",
    ]

    # RSS Fallback URL
    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22Matador+Resources%22+OR+%22MTDR%22&hl=en-US&gl=US&ceid=US:en",
    ]

    def __init__(self, hours_limit: int = 2160, max_articles: int = 50):
        # 2160 hours = ~90 days for corporate events and presentations
        self.hours_limit = hours_limit
        self.max_articles = max_articles
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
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
    # METHOD 1: OFFICIAL WEBSITE HTML (PRIORITY 1)
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes event items and presentations directly from website pages."""
        articles = []
        seen = set()

        for page_url in self.TARGET_URLS:
            try:
                logger.info(f"Scraping HTML from: {page_url}")
                resp = self.session.get(page_url, timeout=12)
                if resp.status_code != 200:
                    logger.warning(f"Page returned status {resp.status_code}: {page_url}")
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                # Detect containers commonly used for events/presentations
                containers = soup.select(
                    ".event, .presentation, .module-event, .views-row, "
                    "article, .card, .media, li, tr, .item"
                )

                for item in containers:
                    link_elem = item.find("a", href=True)
                    if not link_elem:
                        continue

                    href = link_elem.get("href", "").strip()
                    
                    # Requirement 3: Nullify / skip PDF loading to save execution time
                    clean_href_check = href.lower().split("?")[0].split("#")[0]
                    if clean_href_check.endswith(".pdf") or "/pdf/" in clean_href_check:
                        continue

                    title = self.clean_text(link_elem.get_text(strip=True))
                    if not title or len(title) < 10:
                        # Fallback to parent text if link tag only contains 'Read More' or icon
                        headings = item.find_all(["h2", "h3", "h4", "h5", "strong"])
                        for h in headings:
                            h_text = self.clean_text(h.get_text(strip=True))
                            if len(h_text) > 10:
                                title = h_text
                                break

                    if not title or len(title) < 10 or title.lower() in seen:
                        continue

                    # Filter irrelevant navigation links
                    if href.startswith("#") or any(nav in href.lower() for nav in ["terms", "privacy", "cookie", "javascript:"]):
                        continue

                    seen.add(title.lower())
                    full_url = urljoin(self.BASE_URL, href)

                    # Extract Date
                    date_el = item.find("time") or item.find(class_=lambda c: c and any(k in str(c).lower() for k in ["date", "time", "day", "month"]))
                    date_str = date_el.get_text(strip=True) if date_el else ""
                    
                    if not date_str:
                        # Regex match for common date patterns (e.g., Oct 25, 2025 or 10/25/2025)
                        date_match = re.search(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b", item.get_text())
                        if date_match:
                            date_str = date_match.group(0)

                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    # Extract brief summary or description
                    desc_elem = item.find("p") or item.find(class_=lambda c: c and "desc" in str(c).lower())
                    summary_text = self.clean_text(desc_elem.get_text(strip=True)) if desc_elem else f"{self.SITE_NAME}: {title}"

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
                logger.error(f"HTML scraping error on {page_url}: {e}")

        logger.info(f"Page HTML extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 2: RSS FEED FALLBACK (SECONDARY PRIORITY)
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Fallback to RSS feeds only if page scraping gives 0 results."""
        if not feedparser:
            logger.warning("feedparser not installed. Skipping RSS fallback.")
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

                    # Nullify / skip PDF links in RSS if any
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
                logger.error(f"RSS fetch error {feed_url}: {e}")

        return articles

    # ========================================================
    # HEADLINE CODE ORCHESTRATOR
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """
        Main pipeline:
        1. First priority: Direct HTML scraping from all configured URLs
        2. Fallback: RSS Feeds only if HTML scraping finds 0 results
        3. Filters out PDFs and enforces terminal output schema
        """
        raw_candidates = []

        logger.info("Executing Priority 1: Page HTML Scraping...")
        try:
            raw_candidates = self.scrape_html()
        except Exception as e:
            logger.error(f"Page scraping failed: {e}")

        # If page scraping produces zero items, fallback to RSS
        if not raw_candidates:
            logger.warning("Priority 1 yielded 0 results. Falling back to RSS Feeds...")
            try:
                raw_candidates = self.scrape_rss()
            except Exception as e:
                logger.error(f"RSS fallback failed: {e}")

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

        # Standard 8-field formatting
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
    scraper = MTDRScraper(max_articles=20)
    results = scraper.scrape_headlines()

    print(f"\n==========================================")
    print(f"Total Headlines Scraped: {len(results)}")
    print(f"==========================================")
    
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