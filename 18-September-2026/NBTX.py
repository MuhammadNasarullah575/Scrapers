# NBTX.py - Nanobiotix S.A. (Ticker: NBTX) Press Releases Scraper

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

# Windows console UTF-8 support
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class NBTXScraper:
    SITE_NAME = "Nanobiotix S.A."
    TICKER = "NBTX"
    BASE_URL = "https://ir.nanobiotix.com"
    NEWS_URL = "https://ir.nanobiotix.com/news-events/press-releases"
    DEFAULT_IMAGE = ""

    RSS_URLS = [
        "https://news.google.com/rss/search?q=Nanobiotix+OR+NBTX&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=NBTX",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 15):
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
                "ET": -18000,
                "EDT": -14400,
                "EST": -18000,
                "CET": 3600,
                "CEST": 7200,
                "UTC": 0,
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
    # METHOD 1: OFFICIAL WEBSITE HTML SCRAPING
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes news directly from Nanobiotix IR press releases page."""
        articles = []
        try:
            resp = self.session.get(self.NEWS_URL, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"Failed to fetch IR page. HTTP {resp.status_code}")
                return articles

            soup = BeautifulSoup(resp.text, "html.parser")
            seen = set()

            # Druapl / IR page structure selectors
            rows = soup.select(
                ".view-press-releases .views-row, "
                "article.node--type-press-release, "
                ".node--type-news, "
                "div.news-item, "
                "tr.views-row"
            )

            # Fallback if standard classes vary
            if not rows:
                rows = soup.find_all(["article", "li"], class_=lambda c: c and ("news" in c.lower() or "press" in c.lower()))

            for item in rows:
                # Title & URL
                link_el = item.select_one("a[hreflang], .field--name-node-title a, h2 a, h3 a, a.views-field-title")
                if not link_el:
                    links = item.find_all("a", href=True)
                    for l in links:
                        text = self.clean_text(l.get_text())
                        if len(text) > 15:
                            link_el = l
                            break

                if not link_el:
                    continue

                title = self.clean_text(link_el.get_text())
                href = link_el.get("href", "").strip()

                if not href or not title or len(title) < 10 or title.lower() in seen:
                    continue

                # Shart 2: Agar URL direct PDF load karta hai toh usay Null kar dena hai
                is_pdf = href.lower().split("?")[0].endswith(".pdf")
                final_url = None if is_pdf else urljoin(self.BASE_URL, href)

                seen.add(title.lower())

                # Date parsing
                date_el = item.select_one("time, .datetime, .views-field-created, .field--name-field-date, .date")
                date_str = date_el.get_text(strip=True) if date_el else ""
                dt = self.parse_date(date_str)
                pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                # Summary extraction
                summary_el = item.select_one(".field--name-field-teaser, .field--name-body, p")
                summary = self.clean_text(summary_el.get_text()) if summary_el else title

                articles.append({
                    "url": final_url,
                    "title": title,
                    "summary": summary,
                    "image_url": self.DEFAULT_IMAGE,
                    "date": pub_date_iso,
                    "source": self.TICKER,
                    "language": "en",
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                    "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                })

        except Exception as e:
            logger.error(f"HTML scraping failed: {e}")

        logger.info(f"Official website extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 2: RSS FEEDS FALLBACK
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Fallback via financial and news RSS channels."""
        if not feedparser:
            return []

        articles = []
        for feed_url in self.RSS_URLS:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    title = self.clean_text(getattr(entry, "title", ""))
                    link = getattr(entry, "link", "").strip()

                    if not title or not link or "nanobiotix" not in title.lower():
                        continue

                    # Agar RSS link directly PDF ho toh null karein
                    if link.lower().split("?")[0].endswith(".pdf"):
                        link = None

                    title_clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip() or title
                    pub_date = (
                        getattr(entry, "published", None)
                        or getattr(entry, "pubDate", None)
                        or getattr(entry, "updated", None)
                    )
                    dt = self.parse_date(pub_date)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    raw_desc = getattr(entry, "summary", "") or title_clean
                    clean_summary = self.clean_text(raw_desc)

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": clean_summary,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.debug(f"RSS fetch issue on {feed_url}: {e}")

        return articles

    # ========================================================
    # MAIN HEADLINE SCRAPER ORCHESTRATOR
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Scrapes headlines with deduplication, date priority, and formatting."""
        candidates = []

        logger.info("Attempting Technique 1: Official HTML Extraction...")
        html_results = self.scrape_html()
        candidates.extend(html_results)

        # Agar HTML scraping se data na mile toh RSS par fallback karein
        if not candidates:
            logger.info("HTML returned no rows, falling back to RSS feeds...")
            candidates.extend(self.scrape_rss())

        # Deduplicate
        seen_keys = set()
        deduped = []
        for item in candidates:
            key = re.sub(r"[^a-zA-Z0-9]", "", item["title"].lower())
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(item)

        # Sort newest first
        deduped.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Recent filter (with fallback to fill max_articles)
        filtered = [a for a in deduped if self.is_recent(a.get("_dt"))]
        if len(filtered) < self.max_articles:
            already_in = {a["title"] for a in filtered}
            for a in deduped:
                if a["title"] not in already_in:
                    filtered.append(a)
                    if len(filtered) >= self.max_articles:
                        break

        # Output format matching
        output = []
        for a in filtered[: self.max_articles]:
            output.append({
                "url": a["url"],  # Will be None/Null if it is a PDF
                "title": a["title"],
                "summary": a.get("summary") or a["title"],
                "image_url": a.get("image_url", ""),
                "date": a.get("date"),
                "source": self.TICKER,
                "language": a.get("language", "en"),
                "scraped_at": a.get("scraped_at"),
            })

        return output


if __name__ == "__main__":
    # Terminal-only execution without CSV saving
    scraper = NBTXScraper(hours_limit=720, max_articles=10)
    headlines = scraper.scrape_headlines()

    print("\n" + "=" * 60)
    print(f"NANOBIOTIX (NBTX) SCRAPED HEADLINES - TOTAL: {len(headlines)}")
    print("=" * 60)

    for i, article in enumerate(headlines, 1):
        print(f"\n[{i}]")
        print("URL        :", article.get("url"))
        print("TITLE      :", article.get("title"))
        print("SUMMARY    :", article.get("summary"))
        print("IMAGE_URL  :", article.get("image_url"))
        print("DATE       :", article.get("date"))
        print("SOURCE     :", article.get("source"))
        print("LANGUAGE   :", article.get("language"))
        print("SCRAPED_AT :", article.get("scraped_at"))