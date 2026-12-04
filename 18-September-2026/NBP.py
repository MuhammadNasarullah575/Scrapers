# NBP.py - NovaBridge Biosciences (Ticker: NBP / formerly IMAB) News Releases Scraper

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

# Windows console par UTF-8 encoding ensure karne ke liye
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)


class NBPScraper:
    SITE_NAME = "NovaBridge Biosciences"
    TICKER = "NBP"
    BASE_URL = "https://www.novabridge.com"
    NEWS_URL = "https://www.novabridge.com/investors/news-events/news-releases"
    DEFAULT_IMAGE = ""

    RSS_URLS = [
        "https://news.google.com/rss/search?q=%22NovaBridge+Biosciences%22+OR+%22NovaBridge%22+NBP&hl=en-US&gl=US&ceid=US:en",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=NBP",
    ]

    def __init__(self, hours_limit: int = 720, max_articles: int = 15):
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

    def clean_image_url(self, url: Optional[str]) -> str:
        if not url or not isinstance(url, str):
            return ""
        u = url.strip()
        if not u.startswith("http"):
            return ""
        u_lower = u.lower().split("?")[0].split("#")[0]
        if u_lower.endswith(".ico") or "favicon" in u_lower:
            return ""
        return u

    def parse_date(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            val = self.clean_text(str(value))
            val = re.sub(r"(GlobeNewswire|PR Newswire|Business Wire).*$", "", val, flags=re.I).strip()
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

    def is_recent(self, dt: Optional[datetime]) -> bool:
        if not dt:
            return True
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.hours_limit)
        return dt >= cutoff

    # ========================================================
    # METHOD 1: OFFICIAL WEBSITE HTML SCRAPING
    # ========================================================
    def scrape_html(self) -> List[Dict[str, Any]]:
        """Scrapes news from NovaBridge official investor releases."""
        articles = []
        try:
            resp = self.session.get(self.NEWS_URL, timeout=12)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                seen = set()

                selectors = [
                    ".views-row",
                    "article",
                    ".news-item",
                    ".press-release",
                    "tr.press-release-row",
                    "li.news-card",
                    ".item-list li",
                ]

                items = soup.select(", ".join(selectors))
                if not items:
                    items = soup.find_all(["article", "tr", "div", "li"], class_=lambda c: c and any(k in c.lower() for k in ["news", "release", "press"]))

                for el in items:
                    link_el = el.select_one("a[href]")
                    if not link_el:
                        continue

                    title = self.clean_text(link_el.get_text())
                    if not title or len(title) < 15:
                        continue

                    href = link_el.get("href", "").strip()
                    if not href or href.startswith("#") or "javascript:" in href.lower():
                        continue

                    title_key = re.sub(r"[^a-zA-Z0-9]", "", title.lower())
                    if title_key in seen:
                        continue

                    # Shart: PDF link ko null/None mark karna taake download na ho aur fast rahe
                    is_pdf = href.lower().split("?")[0].endswith(".pdf")
                    final_url = None if is_pdf else urljoin(self.BASE_URL, href)

                    date_el = el.select_one("time, .date, .datetime, .views-field-field-nir-news-date, span[class*='date']")
                    date_str = date_el.get_text(strip=True) if date_el else ""
                    dt = self.parse_date(date_str)
                    pub_date_iso = dt.isoformat() if dt else datetime.now(timezone.utc).isoformat()

                    summary_el = el.select_one(".field-teaser, .teaser, p, .summary")
                    summary = self.clean_text(summary_el.get_text()) if summary_el else title

                    seen.add(title_key)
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
            logger.debug(f"Official website HTML scrape exception: {e}")

        logger.info(f"Official HTML extracted {len(articles)} items.")
        return articles

    # ========================================================
    # METHOD 2: RSS FEED FALLBACK
    # ========================================================
    def scrape_rss(self) -> List[Dict[str, Any]]:
        """Scrapes financial and news RSS channels."""
        if not feedparser:
            logger.warning("feedparser module missing, skipping RSS.")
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

                    lower_t = title.lower()
                    if not any(k in lower_t for k in ["novabridge", "nbp", "imab"]):
                        continue

                    # Direct PDF load ko null karein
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

                    raw_desc = getattr(entry, "summary", "") or getattr(entry, "description", "")
                    clean_sum = self.clean_text(BeautifulSoup(raw_desc, "html.parser").get_text()) if raw_desc else title_clean

                    articles.append({
                        "url": link,
                        "title": title_clean,
                        "summary": clean_sum,
                        "image_url": self.DEFAULT_IMAGE,
                        "date": pub_date_iso,
                        "source": self.TICKER,
                        "language": "en",
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                        "_dt": dt or datetime.min.replace(tzinfo=timezone.utc),
                    })
            except Exception as e:
                logger.debug(f"RSS extraction error on {feed_url}: {e}")

        logger.info(f"RSS feeds extracted {len(articles)} items.")
        return articles

    # ========================================================
    # MAIN PIPELINE: scrape_headlines
    # ========================================================
    def scrape_headlines(self) -> List[Dict[str, Any]]:
        """Headline execution pipeline with validation, sorting, and deduplication."""
        candidates = []

        logger.info("Attempting Technique 1: Official HTML...")
        html_articles = self.scrape_html()
        candidates.extend(html_articles)

        if not candidates:
            logger.info("Technique 1 yielded 0 rows. Falling back to Technique 2: RSS...")
            rss_articles = self.scrape_rss()
            candidates.extend(rss_articles)

        # Deduplicate
        seen_keys = set()
        deduped = []
        for art in candidates:
            title_clean = re.sub(r"[^a-zA-Z0-9]", "", art.get("title", "").lower())
            if not title_clean or title_clean in seen_keys:
                continue
            seen_keys.add(title_clean)
            deduped.append(art)

        # Sort newest first
        deduped.sort(key=lambda x: x.get("_dt", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

        # Apply recency cutoff with fallback to preserve count
        filtered = [a for a in deduped if self.is_recent(a.get("_dt"))]
        if len(filtered) < self.max_articles:
            already_tracked = {a["title"] for a in filtered}
            for a in deduped:
                if a["title"] not in already_tracked:
                    filtered.append(a)
                    if len(filtered) >= self.max_articles:
                        break

        # Standard 8-field schema output formatting
        final_output = []
        for item in filtered[: self.max_articles]:
            final_output.append({
                "url": item["url"],  # PDF hone par None (null) rahega
                "title": item["title"],
                "summary": item.get("summary") or item["title"],
                "image_url": self.clean_image_url(item.get("image_url")),
                "date": item.get("date") or datetime.now(timezone.utc).isoformat(),
                "source": self.TICKER,
                "language": item.get("language", "en"),
                "scraped_at": item.get("scraped_at") or datetime.now(timezone.utc).isoformat(),
            })

        logger.info(f"Total headlines parsed for {self.TICKER}: {len(final_output)}")
        return final_output


if __name__ == "__main__":
    scraper = NBPScraper(hours_limit=720, max_articles=10)
    results = scraper.scrape_headlines()

    print("\n" + "=" * 65)
    print(f"NOVABRIDGE BIOSCIENCES (NBP) TERMINAL OUTPUT - COUNT: {len(results)}")
    print("=" * 65)

    for idx, row in enumerate(results, 1):
        print(f"\n[{idx}]")
        print("URL        :", row.get("url"))
        print("TITLE      :", row.get("title"))
        print("SUMMARY    :", row.get("summary"))
        print("IMAGE_URL  :", row.get("image_url"))
        print("DATE       :", row.get("date"))
        print("SOURCE     :", row.get("source"))
        print("LANGUAGE   :", row.get("language"))
        print("SCRAPED_AT :", row.get("scraped_at"))